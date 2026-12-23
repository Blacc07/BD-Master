import sqlite3
from datetime import datetime, timezone

from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company, Evidence
from bd_master.qualification.portfolio import portfolio_readiness


def add_claim(repo, company_id, claim):
    repo.add_evidence(
        company_id,
        "market_making_hft",
        Evidence(
            "Reviewed source",
            "https://ready.example/evidence",
            claim,
            f"Explicit reviewed evidence for {claim}",
            observed_at=datetime.now(timezone.utc),
            confidence=0.95,
        ),
        actor="reviewer",
    )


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
