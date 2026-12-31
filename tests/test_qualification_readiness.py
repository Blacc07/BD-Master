import json

from datetime import datetime, timezone

from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company
from bd_master.qualification.readiness import qualification_readiness


def _hft_metrics():
    names = (
        "liquidity_and_trading_activity", "market_quality_need",
        "professional_maturity", "buying_signals", "ability_to_pay",
    )
    return {
        name: {
            "value": 80,
            "source_url": "https://example.com/evidence",
            "observed_at": "2026-12-23T10:00:00+00:00",
            "method": "Explicitly supplied analyst rubric; no inferred values",
        }
        for name in names
    }


def _add(repo, company_id, pipeline, claim, source_url="https://example.com/evidence"):
    observed = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc).isoformat()
    with repo._connect() as connection:
        cursor = connection.execute(
            """INSERT INTO evidence(
                   company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
               ) VALUES(?,?,?,?,?,?,?,?)""",
            (company_id, pipeline, "Reviewed source", source_url, claim,
             f"Explicit reviewed excerpt for {claim}", observed, 0.95),
        )
        evidence_id = int(cursor.lastrowid)
        event_type = ("first_party_verification.reviewed"
                      if claim == "company_identity_and_first_party_presence"
                      else "hft_independent_evidence.reviewed"
                      if claim in {"company_exchange_account_control", "verified_company_trading_activity"}
                      else "pipeline_evidence.created")
        details = ({"decision":"APPROVE_AS_EVIDENCE","evidence_ids":[evidence_id]}
                   if claim == "company_identity_and_first_party_presence"
                   else {"evidence_id":evidence_id})
        if claim in {"company_exchange_account_control", "verified_company_trading_activity"}:
            connection.execute(
                """INSERT INTO hft_independent_evidence_reviews(
                       evidence_id,company_id,pipeline,claim,source_url,reviewer,reviewed_at,
                       company_attribution_confirmed,claim_attribution_confirmed,
                       source_independence_confirmed,notes
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (evidence_id, company_id, pipeline, claim, source_url,
                 "fixture-checker", observed, 1, 1, 1,
                 "Fixture confirms independent company and claim attribution."),
            )
        repo._insert_audit_outbox_event(
            connection, event_id=f"fixture-{company_id}-{evidence_id}",
            event_type=event_type, actor_issuer="https://fixture-issuer",
            actor_subject="fixture-reviewer", entity_type="company",
            entity_id=company_id,
            payload={"operation":"test.fixture","details":details,
                     "maker_principal_id":["https://fixture-issuer","fixture-maker"]},
            occurred_at=observed,
        )
    return evidence_id

def test_readiness_reports_missing_gates_and_metrics_without_writes(tmp_path):
    database = tmp_path / "readiness.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Example HFT", "https://example.com")
    repo.save_company(company, actor="reviewer")
    _add(repo, company.company_id, "market_making_hft", "market_making_or_hft_activity")

    result = qualification_readiness(repo, company.company_id, "market_making_hft")
    assert result["readiness_status"] == "NEEDS_EVIDENCE_OR_METRICS"
    assert "token_or_entity_identity_verified" in result["missing_hard_checks"]
    assert len(result["missing_metric_names"]) == 5
    assert result["decision_persisted"] is False
    assert result["submission_created"] is False
    assert repo.list_submissions() == []


def test_readiness_can_preview_eligible_decision_but_never_persist_it(tmp_path):
    repo = SQLiteRepository(tmp_path / "readiness-ready.sqlite3")
    company = Company("Example HFT", "https://example.com")
    repo.save_company(company, actor="reviewer")
    for claim in (
        "company_identity_and_first_party_presence",
        "market_making_or_hft_activity",
        "institutional_or_professional_presence",
        "commercial_capacity",
        "buying_signals",
        "external_buying_mandate",
    ):
        _add(repo, company.company_id, "market_making_hft", claim)
    _add(repo, company.company_id, "market_making_hft", "company_exchange_account_control",
         "https://exchange-registry.example/account")
    _add(repo, company.company_id, "market_making_hft", "verified_company_trading_activity",
         "https://regulator.example/trading")

    result = qualification_readiness(
        repo, company.company_id, "market_making_hft", _hft_metrics(),
        as_of=datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc),
    )
    assert result["readiness_status"] == "READY_FOR_SUBMISSION_REVIEW"
    assert result["decision_preview"]["submission_eligible"] is True
    assert result["buyer_mandate_present"] is True
    assert result["missing_buyer_mandate"] is False
    assert result["decision_persisted"] is False
    assert result["submission_created"] is False
    assert repo.list_submissions() == []


def test_readiness_reports_stale_metric_gaps(tmp_path):
    repo = SQLiteRepository(tmp_path / "readiness-stale.sqlite3")
    company = Company("Example HFT", "https://example.com")
    repo.save_company(company, actor="reviewer")
    for claim in (
        "company_identity_and_first_party_presence",
        "market_making_or_hft_activity",
        "institutional_or_professional_presence",
        "commercial_capacity",
    ):
        _add(repo, company.company_id, "market_making_hft", claim)
    metrics = _hft_metrics()
    for metric in metrics.values():
        metric["observed_at"] = "2026-08-01T10:00:00+00:00"

    result = qualification_readiness(
        repo, company.company_id, "market_making_hft", metrics,
        as_of=datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc),
    )
    assert result["readiness_status"] == "NEEDS_EVIDENCE_OR_METRICS"
    assert len(result["stale_metrics_excluded"]) == 5
    assert len(result["missing_metric_names"]) == 5



def test_readiness_cli_is_read_only(tmp_path, capsys):
    from bd_master import __main__ as cli

    database = tmp_path / "readiness-cli.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Example HFT", "https://example.com")
    repo.save_company(company, actor="reviewer")
    _add(repo, company.company_id, "market_making_hft", "market_making_or_hft_activity")

    cli.main([
        "qualification-readiness", company.company_id,
        "--pipeline", "market_making_hft", "--db", str(database),
    ])
    result = json.loads(capsys.readouterr().out)
    assert result["readiness_status"] == "NEEDS_EVIDENCE_OR_METRICS"
    assert result["decision_persisted"] is False
    assert result["submission_created"] is False
    assert repo.list_submissions() == []


def test_readiness_blocks_submission_preview_without_external_buyer_mandate(tmp_path):
    repo = SQLiteRepository(tmp_path / "readiness-no-buyer-mandate.sqlite3")
    company = Company("Example HFT", "https://example.com")
    repo.save_company(company, actor="reviewer")
    for claim in (
        "company_identity_and_first_party_presence",
        "market_making_or_hft_activity",
        "institutional_or_professional_presence",
        "commercial_capacity",
        "buying_signals",
    ):
        _add(repo, company.company_id, "market_making_hft", claim)
    _add(repo, company.company_id, "market_making_hft", "company_exchange_account_control",
         "https://exchange-registry.example/account")
    _add(repo, company.company_id, "market_making_hft", "verified_company_trading_activity",
         "https://regulator.example/trading")

    result = qualification_readiness(
        repo, company.company_id, "market_making_hft", _hft_metrics(),
        as_of=datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc),
    )
    assert result["buyer_mandate_present"] is False
    assert result["missing_buyer_mandate"] is True
    assert result["decision_preview"]["status"] == "MONITOR"
    assert result["decision_preview"]["submission_eligible"] is False
    assert result["readiness_status"] == "NEEDS_EVIDENCE_OR_METRICS"
