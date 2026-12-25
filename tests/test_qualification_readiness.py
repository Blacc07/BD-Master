import json

from datetime import datetime, timezone

from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company, Evidence
from bd_master.qualification.readiness import qualification_readiness


def _add(repo, company_id, pipeline, claim, source_url="https://example.com/evidence"):
    repo.add_evidence(
        company_id, pipeline,
        Evidence(
            "Reviewed source", source_url, claim,
            f"Explicit reviewed excerpt for {claim}",
            observed_at=datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc),
            confidence=0.95,
        ),
        actor="reviewer",
    )
    if claim in {"company_exchange_account_control", "verified_company_trading_activity"}:
        repo.review_hft_independent_evidence(
            company_id, pipeline, claim, source_url, "reviewer",
            company_attribution_confirmed=True, claim_attribution_confirmed=True,
            source_independence_confirmed=True,
            notes="Reviewed source identity, exact company attribution and underlying claim.",
        )


def _hft_metrics(value=80):
    return {
        name: {
            "value": value,
            "source_url": "https://example.com/evidence",
            "observed_at": "2026-12-23T10:00:00+00:00",
            "method": "Explicit analyst rubric",
        }
        for name in (
            "liquidity_and_trading_activity",
            "market_quality_need",
            "professional_maturity",
        )
    }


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
    assert len(result["stale_metrics_excluded"]) == 3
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
