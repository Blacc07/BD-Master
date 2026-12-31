import sqlite3
from datetime import datetime, timezone

from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company
from bd_master.qualification.portfolio import portfolio_readiness
from bd_master.qualification.reviewed_evidence import build_reviewed_evidence_payload
from bd_master.qualification.decision import evaluate_candidate
from bd_master.qualification.automated_analyst import ANALYST_PRINCIPAL, sign_automated_decision


def add_claim(repo, company_id, claim, source_url="https://ready.example/evidence"):
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        cursor = connection.execute(
            """INSERT INTO evidence(
                   company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
               ) VALUES(?,?,?,?,?,?,?,?)""",
            (company_id, "market_making_hft", "Reviewed source", source_url,
             claim, f"Explicit reviewed evidence for {claim}", now, 0.95),
        )
        evidence_id = int(cursor.lastrowid)
        if claim in {"company_exchange_account_control", "verified_company_trading_activity"}:
            connection.execute(
                """INSERT INTO hft_independent_evidence_reviews(
                       evidence_id,company_id,pipeline,claim,source_url,reviewer,reviewed_at,
                       company_attribution_confirmed,claim_attribution_confirmed,
                       source_independence_confirmed,notes
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (evidence_id, company_id, "market_making_hft", claim, source_url,
                 "fixture-reviewer", now, 1, 1, 1,
                 "Fixture confirms company, claim and source independence."),
            )
        event_type = (
            "first_party_verification.reviewed"
            if claim == "company_identity_and_first_party_presence" else
            "hft_independent_evidence.reviewed"
            if claim in {"company_exchange_account_control", "verified_company_trading_activity"}
            else "pipeline_evidence.created"
        )
        details = ({"decision":"APPROVE_AS_EVIDENCE","evidence_ids":[evidence_id]}
                   if claim == "company_identity_and_first_party_presence"
                   else {"evidence_id":evidence_id})
        repo._insert_audit_outbox_event(
            connection, event_id=f"fixture-{company_id}-{evidence_id}",
            event_type=event_type, actor_issuer="https://fixture-issuer",
            actor_subject="fixture-reviewer", entity_type="company",
            entity_id=company_id,
            payload={"operation":"test.fixture","details":details,
                     "maker_principal_id":["https://fixture-issuer","fixture-maker"]},
            occurred_at=now,
        )
    return evidence_id

def test_portfolio_report_counts_gate_gaps_and_metric_gaps_without_writes(tmp_path):
    database = tmp_path / "portfolio.sqlite3"
    repo = SQLiteRepository(database)
    ready = Company("Ready Evidence Ltd", "https://ready.example")
    incomplete = Company("Incomplete Evidence Ltd", "https://incomplete.example")
    repo.save_company(ready, actor="reviewer")
    repo.save_company(incomplete, actor="reviewer")

    for claim in (
        "company_identity_and_first_party_presence",
        "market_making_or_hft_activity",
        "market_quality_need",
        "institutional_or_professional_presence",
        "commercial_capacity",
    ):
        add_claim(repo, ready.company_id, claim)

    result = portfolio_readiness(repo, "market_making_hft")
    summary = result["pipeline_summaries"][0]
    rows = {item["company_id"]: item for item in result["company_pipeline_rows"]}

    assert result["report_type"] == "READ_ONLY_PORTFOLIO_QUALIFICATION_READINESS"
    assert result["company_count"] == 2
    assert summary["company_count"] == 2
    assert summary["hard_gate_complete_count"] == 1
    assert summary["companies_missing_hard_evidence"] == 1
    assert summary["companies_missing_metrics"] == 2
    assert rows[ready.company_id]["missing_hard_checks"] == []
    assert rows[ready.company_id]["missing_metric_names"]
    assert rows[incomplete.company_id]["missing_hard_checks"]
    assert result["decision_persisted"] is False
    assert result["submissions_created"] is False
    assert repo.list_submissions() == []

    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM qualification_decisions").fetchone()[0] == 0


def test_portfolio_report_covers_both_pipelines_by_default(tmp_path):
    repo = SQLiteRepository(tmp_path / "portfolio-both.sqlite3")
    company = Company("Dual Pipeline Ltd", "https://dual.example")
    repo.save_company(company, actor="reviewer")

    result = portfolio_readiness(repo)
    assert [item["pipeline"] for item in result["pipeline_summaries"]] == [
        "market_making_hft", "crypto_payments",
    ]
    assert len(result["company_pipeline_rows"]) == 2
    assert all(item["company_id"] == company.company_id for item in result["company_pipeline_rows"])



def test_portfolio_report_reuses_latest_submission_metrics_and_checks_freshness(tmp_path, monkeypatch):
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", "test-only-secret-material-that-is-at-least-32-bytes-long")
    repo = SQLiteRepository(tmp_path / "portfolio-submission.sqlite3")
    company = Company("Qualified Evidence Ltd", "https://ready.example")
    repo.save_company(company, actor="reviewer")
    for claim in (
        "company_identity_and_first_party_presence",
        "market_making_or_hft_activity",
        "market_quality_need",
        "institutional_or_professional_presence",
        "commercial_capacity",
        "market_expansion_activity",
    ):
        add_claim(repo, company.company_id, claim)
    add_claim(repo, company.company_id, "company_exchange_account_control", "https://exchange-registry.example/account")
    add_claim(repo, company.company_id, "verified_company_trading_activity", "https://regulator.example/trading")

    observed = datetime.now(timezone.utc).isoformat()
    metrics = {
        name: {
            "value": 82,
            "source_url": "https://ready.example/evidence",
            "observed_at": observed,
            "method": "Reviewed internal metric rubric v1",
        }
        for name in (
            "liquidity_and_trading_activity",
            "market_quality_need",
            "professional_maturity",
            "market_expansion_activity",
            "ability_to_pay",
        )
    }
    payload = build_reviewed_evidence_payload(
        repo, company.company_id, "market_making_hft", metrics,
    )
    decision = sign_automated_decision(evaluate_candidate(payload).to_dict())
    assert decision["submission_eligible"] is True
    repo.save_automated_decision(company.company_id, decision, actor=ANALYST_PRINCIPAL)

    report = portfolio_readiness(repo, "market_making_hft")
    row = report["company_pipeline_rows"][0]
    summary = report["pipeline_summaries"][0]
    assert row["latest_submission"] is not None
    assert row["missing_metric_names"] == []
    assert summary["submission_eligible_count"] == 1
    assert summary["companies_missing_metrics"] == 0
