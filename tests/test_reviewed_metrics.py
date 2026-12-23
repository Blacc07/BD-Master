import json
from datetime import datetime, timedelta, timezone

from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company, Evidence
from bd_master import __main__ as cli


def add_evidence(repo, company_id, claim, url):
    repo.add_evidence(
        company_id, "market_making_hft",
        Evidence(
            "Reviewed source", url, claim,
            f"Reviewed excerpt for {claim}",
            observed_at=datetime.now(timezone.utc),
            confidence=0.95,
        ),
        actor="reviewer",
    )


def add_hft_metric(repo, company_id, name, value, url):
    return repo.save_reviewed_commercial_metric(
        company_id, "market_making_hft", name, value, url,
        datetime.now(timezone.utc).isoformat(),
        "Reviewed metric rubric v1", "analyst",
    )


def test_reviewed_metric_storage_is_audited_and_latest_observation_wins(tmp_path):
    repo = SQLiteRepository(tmp_path / "reviewed-metrics.sqlite3")
    company = Company("Metric Maker Ltd", "https://maker.example")
    repo.save_company(company)
    add_evidence(repo, company.company_id, "market_making_or_hft_activity",
                 "https://maker.example/markets")

    now = datetime.now(timezone.utc)
    first = repo.save_reviewed_commercial_metric(
        company.company_id, "market_making_hft", "liquidity_and_trading_activity",
        65, "https://maker.example/markets", (now - timedelta(minutes=2)).isoformat(),
        "Reviewed metric rubric v1", "analyst",
    )
    observed = (now - timedelta(minutes=1)).isoformat()
    second = repo.save_reviewed_commercial_metric(
        company.company_id, "market_making_hft", "liquidity_and_trading_activity",
        82, "https://maker.example/markets", observed,
        "Reviewed metric rubric v1", "analyst",
    )
    duplicate = repo.save_reviewed_commercial_metric(
        company.company_id, "market_making_hft", "liquidity_and_trading_activity",
        82, "https://maker.example/markets", observed,
        "Reviewed metric rubric v1", "analyst",
    )

    metrics = repo.list_reviewed_commercial_metrics(
        company.company_id, "market_making_hft",
    )
    assert first != second
    assert second == duplicate
    assert metrics["liquidity_and_trading_activity"]["value"] == 82
    assert metrics["liquidity_and_trading_activity"]["metric_id"] == second
    actions = [
        event["action"] for event in repo.list_audit_events(company.company_id)
    ]
    assert actions.count("reviewed_commercial_metric_saved") == 2


def test_metric_storage_requires_evidence_for_the_metric_specific_claim(tmp_path):
    import pytest

    repo = SQLiteRepository(tmp_path / "reviewed-metric-provenance.sqlite3")
    company = Company("Metric Maker Ltd", "https://maker.example")
    repo.save_company(company)
    add_evidence(repo, company.company_id, "company_identity_and_first_party_presence",
                 "https://maker.example/about")
    with pytest.raises(ValueError, match="reviewed evidence for claim"):
        add_hft_metric(
            repo, company.company_id, "ability_to_pay", 80,
            "https://maker.example/about",
        )


def test_metric_storage_rejects_naive_time_and_nonstandard_https_port(tmp_path):
    import pytest

    repo = SQLiteRepository(tmp_path / "reviewed-metric-validation.sqlite3")
    company = Company("Metric Maker Ltd", "https://maker.example")
    repo.save_company(company)
    add_evidence(repo, company.company_id, "market_making_or_hft_activity",
                 "https://maker.example/markets")
    with pytest.raises(ValueError, match="include a timezone"):
        repo.save_reviewed_commercial_metric(
            company.company_id, "market_making_hft", "liquidity_and_trading_activity",
            70, "https://maker.example/markets", "2026-12-23T10:00:00",
            "Rubric v1", "analyst",
        )
    with pytest.raises(ValueError, match="standard-port HTTPS"):
        repo.save_reviewed_commercial_metric(
            company.company_id, "market_making_hft", "liquidity_and_trading_activity",
            70, "https://maker.example:8443/markets",
            "2026-12-23T10:00:00+00:00", "Rubric v1", "analyst",
        )


def test_evaluate_ready_creates_internal_submission_from_reviewed_inputs_and_is_idempotent(tmp_path, capsys):
    database = tmp_path / "evaluate-ready.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Qualified Market Maker", "https://maker.example")
    repo.save_company(company)
    evidence_urls = {
        "company_identity_and_first_party_presence": "https://maker.example/about",
        "market_making_or_hft_activity": "https://maker.example/markets",
        "institutional_or_professional_presence": "https://registry.example/entity",
        "commercial_capacity": "https://registry.example/capacity",
        "buying_signals": "https://maker.example/buying",
    }
    for claim, url in evidence_urls.items():
        add_evidence(repo, company.company_id, claim, url)

    metric_sources = {
        "liquidity_and_trading_activity": evidence_urls["market_making_or_hft_activity"],
        "market_quality_need": evidence_urls["market_making_or_hft_activity"],
        "professional_maturity": evidence_urls["institutional_or_professional_presence"],
        "buying_signals": evidence_urls["buying_signals"],
        "ability_to_pay": evidence_urls["commercial_capacity"],
    }
    for metric_name, source_url in metric_sources.items():
        add_hft_metric(repo, company.company_id, metric_name, 82, source_url)

    cli.main(["evaluate-ready", "--db", str(database), "--actor", "test-scheduler"])
    first = json.loads(capsys.readouterr().out)
    assert first["evaluated_count"] == 1
    assert first["error_count"] == 0
    assert first["results"][0]["status"] == "QUALIFIED_HIGH"
    assert first["results"][0]["submission_eligible"] is True
    assert first["current_submission_count"] == 1
    first_id = first["results"][0]["decision_id"]

    cli.main(["evaluate-ready", "--db", str(database), "--actor", "test-scheduler"])
    second = json.loads(capsys.readouterr().out)
    assert second["evaluated_count"] == 1
    assert second["results"][0]["decision_id"] == first_id
    assert len(repo.list_submissions()) == 1
    assert [
        event["action"] for event in repo.list_audit_events(company.company_id)
    ].count("automated_qualification_decision") == 1

    import sqlite3
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE evidence SET observed_at=? WHERE company_id=?",
            ("2026-01-01T10:00:00+00:00", company.company_id),
        )
        connection.execute(
            "UPDATE reviewed_commercial_metrics SET observed_at=? WHERE company_id=?",
            ("2026-01-01T10:00:00+00:00", company.company_id),
        )

    cli.main(["evaluate-ready", "--db", str(database), "--actor", "test-scheduler"])
    stale = json.loads(capsys.readouterr().out)
    assert stale["evaluated_count"] == 1
    assert stale["results"][0]["status"] == "EXCLUDE"
    assert stale["current_submission_count"] == 0
    assert repo.list_submissions() == []


def test_metric_cli_add_and_list_use_reviewed_repository_records(tmp_path, capsys):
    database = tmp_path / "metric-cli.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Metric Maker Ltd", "https://maker.example")
    repo.save_company(company)
    add_evidence(repo, company.company_id, "market_making_or_hft_activity",
                 "https://maker.example/markets")
    observed = datetime.now(timezone.utc).isoformat()

    cli.main([
        "metric", "add", company.company_id,
        "--pipeline", "market_making_hft",
        "--name", "liquidity_and_trading_activity",
        "--value", "76",
        "--source-url", "https://maker.example/markets",
        "--observed-at", observed,
        "--method", "Reviewed liquidity rubric v1",
        "--reviewer", "analyst",
        "--db", str(database),
    ])
    added = json.loads(capsys.readouterr().out)
    assert added["saved"] is True
    assert added["metric_name"] == "liquidity_and_trading_activity"

    cli.main([
        "metric", "list", company.company_id,
        "--pipeline", "market_making_hft",
        "--db", str(database),
    ])
    listed = json.loads(capsys.readouterr().out)
    assert listed["metrics"]["liquidity_and_trading_activity"]["value"] == 76
