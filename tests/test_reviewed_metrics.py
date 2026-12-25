import json
import sqlite3
import pytest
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
    if claim in {"company_exchange_account_control", "verified_company_trading_activity"}:
        repo.review_hft_independent_evidence(
            company_id, "market_making_hft", claim, url, "reviewer",
            company_attribution_confirmed=True, claim_attribution_confirmed=True,
            source_independence_confirmed=True,
            notes="Reviewed source identity, exact company attribution and underlying claim.",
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


def test_evaluate_ready_creates_internal_submission_from_reviewed_inputs_and_is_idempotent(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", "test-only-secret-material-that-is-at-least-32-bytes-long")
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
    add_evidence(repo, company.company_id, "company_exchange_account_control", "https://exchange-registry.example/account")
    add_evidence(repo, company.company_id, "verified_company_trading_activity", "https://regulator.example/trading")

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

    # Qualification evidence and reviewed metrics are append-only. A stale-data
    # simulation must insert a separately timestamped observation, not rewrite
    # the historical record in place.
    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="qualification evidence is immutable"):
            connection.execute(
                "UPDATE evidence SET observed_at=? WHERE company_id=?",
                ("2026-01-01T10:00:00+00:00", company.company_id),
            )
        with pytest.raises(sqlite3.IntegrityError, match="reviewed commercial metrics are immutable"):
            connection.execute(
                "UPDATE reviewed_commercial_metrics SET observed_at=? WHERE company_id=?",
                ("2026-01-01T10:00:00+00:00", company.company_id),
            )

    cli.main(["evaluate-ready", "--db", str(database), "--actor", "test-scheduler"])
    still_current = json.loads(capsys.readouterr().out)
    assert still_current["evaluated_count"] == 1
    assert still_current["results"][0]["submission_eligible"] is True
    assert still_current["current_submission_count"] == 1
    assert len(repo.list_submissions()) == 1


def test_metric_cli_add_and_list_use_reviewed_repository_records(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(cli, "_authenticated_reviewer", lambda requested=None: "analyst")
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


def test_evaluate_ready_qualifies_crypto_payments_from_pipeline_scoped_reviewed_inputs(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", "test-only-secret-material-that-is-at-least-32-bytes-long")
    database = tmp_path / "evaluate-crypto-payments.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Pay Maker Services", "https://paymaker.example")
    repo.save_company(company)

    evidence_sources = {
        "company_identity_and_first_party_presence": "https://paymaker.example/about",
        "operational_business": "https://paymaker.example/about",
        "crypto_payment_product_or_infrastructure": "https://paymaker.example/payments",
        "verified_payment_activity": "https://payments-registry.example/activity",
        "business_customer_or_merchant_focus": "https://registry.example/company",
        "commercial_capacity": "https://registry.example/financials",
    }
    for claim, url in evidence_sources.items():
        repo.add_evidence(
            company.company_id, "crypto_payments",
            Evidence(
                "Reviewed source", url, claim,
                f"Reviewed excerpt supporting {claim}",
                observed_at=datetime.now(timezone.utc),
                confidence=0.95,
            ),
            actor="reviewer",
        )

    metric_sources = {
        "operational_maturity": evidence_sources["operational_business"],
        "payment_activity": evidence_sources["verified_payment_activity"],
        "expansion_and_adoption": evidence_sources["business_customer_or_merchant_focus"],
        "crypto_payment_fit": evidence_sources["crypto_payment_product_or_infrastructure"],
        "ability_to_pay": evidence_sources["commercial_capacity"],
    }
    for metric_name, source_url in metric_sources.items():
        repo.save_reviewed_commercial_metric(
            company.company_id, "crypto_payments", metric_name, 84,
            source_url, datetime.now(timezone.utc).isoformat(),
            "Reviewed payments rubric v1", "analyst",
        )

    cli.main(["evaluate-ready", "--db", str(database), "--actor", "test-scheduler"])
    result = json.loads(capsys.readouterr().out)
    assert result["evaluated_count"] == 1
    assert result["error_count"] == 0
    assert result["results"][0]["pipeline"] == "crypto_payments"
    assert result["results"][0]["status"] == "QUALIFIED_HIGH"
    assert result["results"][0]["submission_eligible"] is True
    assert len(repo.list_submissions("crypto_payments")) == 1
    assert repo.list_submissions("market_making_hft") == []


def test_evaluate_ready_can_fail_the_job_when_one_company_evaluation_errors(tmp_path, monkeypatch, capsys):
    import pytest

    database = tmp_path / "evaluate-error.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Broken Evidence Ltd", "https://broken.example")
    repo.save_company(company)
    add_evidence(
        repo, company.company_id, "market_making_or_hft_activity",
        "https://broken.example/markets",
    )

    def fail_payload(*args, **kwargs):
        raise RuntimeError("synthetic evaluation failure")

    monkeypatch.setattr(cli, "build_reviewed_evidence_payload", fail_payload)
    with pytest.raises(SystemExit) as exit_info:
        cli.main([
            "evaluate-ready", "--db", str(database),
            "--actor", "test-scheduler", "--fail-on-error",
        ])
    result = json.loads(capsys.readouterr().out)
    assert exit_info.value.code == 2
    assert result["error_count"] == 1
    assert "synthetic evaluation failure" in result["errors"][0]["error"]
