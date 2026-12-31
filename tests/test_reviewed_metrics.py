import json
import sqlite3
import pytest
from datetime import datetime, timedelta, timezone

from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company
from bd_master import __main__ as cli


def add_evidence(repo, company_id, claim, url, pipeline="market_making_hft"):
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        cursor = connection.execute(
            """INSERT INTO evidence(
                   company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
               ) VALUES(?,?,?,?,?,?,?,?)""",
            (company_id, pipeline, "Reviewed source", url,
             claim, f"Reviewed excerpt for {claim}", now, 0.95),
        )
        evidence_id = int(cursor.lastrowid)
        event_type = ("first_party_verification.reviewed"
                      if claim == "company_identity_and_first_party_presence"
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
                (evidence_id, company_id, pipeline, claim, url, "fixture-reviewer", now,
                 1, 1, 1, "Fixture confirms company, claim and source independence."),
            )
            event_type = "hft_independent_evidence.reviewed"
        repo._insert_audit_outbox_event(
            connection, event_id=f"fixture-evidence-{company_id}-{evidence_id}",
            event_type=event_type, actor_issuer="https://fixture-issuer",
            actor_subject="fixture-reviewer", entity_type="company", entity_id=company_id,
            payload={"operation":"test.fixture","details":details,
                     "maker_principal_id":["https://fixture-issuer","fixture-maker"]},
            occurred_at=now,
        )
    return evidence_id


def add_metric(repo, company_id, pipeline, name, value, url, observed, method):
    with repo._connect() as connection:
        existing = connection.execute(
            """SELECT metric_id FROM reviewed_commercial_metrics
               WHERE company_id=? AND pipeline=? AND metric_name=?
                 AND source_url=? AND observed_at=?""",
            (company_id, pipeline, name, url, observed),
        ).fetchone()
        if existing is not None:
            return int(existing["metric_id"])
        now = datetime.now(timezone.utc).isoformat()
        cursor = connection.execute(
            """INSERT INTO reviewed_commercial_metrics(
                   company_id,pipeline,metric_name,value,source_url,observed_at,
                   method,reviewed_by,reviewed_at,created_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (company_id, pipeline, name, value, url, observed, method,
             "fixture-reviewer", now, now),
        )
        metric_id = int(cursor.lastrowid)
        repo._insert_audit_outbox_event(
            connection, event_id=f"fixture-metric-{company_id}-{metric_id}",
            event_type="commercial_metric.reviewed",
            actor_issuer="https://fixture-issuer", actor_subject="fixture-reviewer",
            entity_type="company", entity_id=company_id,
            payload={"operation":"test.fixture","details":{"metric_id":metric_id},
                     "maker_principal_id":["https://fixture-issuer","fixture-maker"]},
            occurred_at=now,
        )
    return metric_id


def add_hft_metric(repo, company_id, name, value, url, observed=None):
    observed = observed or datetime.now(timezone.utc).isoformat()
    return add_metric(repo, company_id, "market_making_hft", name, value, url,
                      observed, "Reviewed metric rubric v1")


def test_reviewed_metric_storage_is_audited_and_latest_observation_wins(tmp_path):
    repo = SQLiteRepository(tmp_path / "reviewed-metrics.sqlite3")
    company = Company("Metric Maker Ltd", "https://maker.example")
    repo.save_company(company)
    add_evidence(repo, company.company_id, "market_making_or_hft_activity",
                 "https://maker.example/markets")

    now = datetime.now(timezone.utc)
    first = add_hft_metric(repo, company.company_id, "liquidity_and_trading_activity",
                     65, "https://maker.example/markets", (now - timedelta(minutes=2)).isoformat())
    observed = (now - timedelta(minutes=1)).isoformat()
    second = add_hft_metric(repo, company.company_id, "liquidity_and_trading_activity",
                      82, "https://maker.example/markets", observed)
    duplicate = add_hft_metric(repo, company.company_id, "liquidity_and_trading_activity",
                      82, "https://maker.example/markets", observed)

    metrics = repo.list_reviewed_commercial_metrics(
        company.company_id, "market_making_hft",
    )
    assert first != second
    assert second == duplicate
    assert metrics["liquidity_and_trading_activity"]["value"] == 82
    assert metrics["liquidity_and_trading_activity"]["metric_id"] == second
    with repo._connect() as connection:
        events = connection.execute(
            """SELECT event_type,payload_json FROM audit_outbox_events
               WHERE entity_type='company' AND entity_id=?""",
            (company.company_id,),
        ).fetchall()
    metric_events = [event for event in events
                     if event["event_type"] == "commercial_metric.reviewed"]
    assert len(metric_events) == 2


def test_legacy_metric_repository_write_fails_closed(tmp_path):
    from bd_master.database.repository import LegacyReviewerMutationDisabled

    repo = SQLiteRepository(tmp_path / "reviewed-metric-legacy.sqlite3")
    company = Company("Metric Maker Ltd", "https://maker.example")
    repo.save_company(company)
    with pytest.raises(LegacyReviewerMutationDisabled):
        repo.save_reviewed_commercial_metric(
            company.company_id, "market_making_hft", "liquidity_and_trading_activity",
            80, "https://maker.example/markets",
            datetime.now(timezone.utc).isoformat(), "Legacy actor-label write", "analyst",
        )


def test_legacy_metric_validation_entrypoint_fails_closed_before_database_mutation(tmp_path):
    from bd_master.database.repository import LegacyReviewerMutationDisabled

    repo = SQLiteRepository(tmp_path / "reviewed-metric-validation.sqlite3")
    company = Company("Metric Maker Ltd", "https://maker.example")
    repo.save_company(company)
    with pytest.raises(LegacyReviewerMutationDisabled):
        repo.save_reviewed_commercial_metric(
            company.company_id, "market_making_hft", "liquidity_and_trading_activity",
            70, "https://maker.example:8443/markets",
            "2026-12-23T10:00:00", "Legacy actor-label write", "analyst",
        )
    assert repo.list_reviewed_commercial_metrics(
        company.company_id, "market_making_hft",
    ) == {}



def test_evaluate_ready_creates_internal_submission_from_reviewed_inputs_and_is_idempotent(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", "test-only-secret-material-that-is-at-least-32-bytes-long")
    database = tmp_path / "evaluate-ready.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Qualified Market Maker", "https://maker.example")
    repo.save_company(company)
    evidence_urls = {
        "company_identity_and_first_party_presence": "https://maker.example/about",
        "market_making_or_hft_activity": "https://maker.example/markets",
        "market_quality_need": "https://maker.example/markets",
        "institutional_or_professional_presence": "https://registry.example/entity",
        "commercial_capacity": "https://registry.example/capacity",
        "market_expansion_activity": "https://maker.example/market-expansion",
    }
    for claim, url in evidence_urls.items():
        add_evidence(repo, company.company_id, claim, url)
    add_evidence(repo, company.company_id, "company_exchange_account_control", "https://exchange-registry.example/account")
    add_evidence(repo, company.company_id, "verified_company_trading_activity", "https://regulator.example/trading")

    metric_sources = {
        "liquidity_and_trading_activity": evidence_urls["market_making_or_hft_activity"],
        "market_quality_need": evidence_urls["market_quality_need"],
        "professional_maturity": evidence_urls["institutional_or_professional_presence"],
        "market_expansion_activity": evidence_urls["market_expansion_activity"],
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


def test_metric_cli_add_fails_closed_but_list_remains_read_only(tmp_path, capsys):
    database = tmp_path / "metric-cli.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Metric Maker Ltd", "https://maker.example")
    repo.save_company(company)
    with pytest.raises(ValueError, match="legacy CLI"):
        cli.main([
            "metric", "add", company.company_id,
            "--pipeline", "market_making_hft",
            "--name", "liquidity_and_trading_activity",
            "--value", "76",
            "--source-url", "https://maker.example/markets",
            "--observed-at", datetime.now(timezone.utc).isoformat(),
            "--method", "Reviewed liquidity rubric v1",
            "--reviewer", "analyst", "--db", str(database),
        ])
    cli.main(["metric", "list", company.company_id, "--pipeline",
              "market_making_hft", "--db", str(database)])
    listed = json.loads(capsys.readouterr().out)
    assert listed["metrics"] == {}


def test_evaluate_ready_excludes_unlinked_payment_activity_without_external_review(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", "test-only-secret-material-that-is-at-least-32-bytes-long")
    database = tmp_path / "evaluate-crypto-payments.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Pay Maker Services", "https://paymaker.example")
    repo.save_company(company)

    evidence_sources = {
        "company_identity_and_first_party_presence": "https://paymaker.example/about",
        "operational_business": "https://paymaker.example/about",
        "crypto_payment_product_or_infrastructure": "https://paymaker.example/payments",
        "payment_platform_or_checkout_activity": "https://paymaker.example/roadmap",
        "verified_payment_activity": "https://payments-registry.example/activity",
        "business_customer_or_merchant_focus": "https://registry.example/company",
        "commercial_capacity": "https://registry.example/financials",
        "external_buying_mandate": "https://paymaker.example/procurement",
    }
    for claim, url in evidence_sources.items():
        add_evidence(repo, company.company_id, claim, url, pipeline="crypto_payments")

    metric_sources = {
        "operational_maturity": evidence_sources["operational_business"],
        "payment_activity": evidence_sources["verified_payment_activity"],
        "expansion_and_adoption": evidence_sources["business_customer_or_merchant_focus"],
        "crypto_payment_fit": evidence_sources["crypto_payment_product_or_infrastructure"],
        "ability_to_pay": evidence_sources["commercial_capacity"],
    }
    for metric_name, source_url in metric_sources.items():
        add_metric(repo, company.company_id, "crypto_payments", metric_name, 84,
                   source_url, datetime.now(timezone.utc).isoformat(),
                   "Reviewed payments rubric v1")

    cli.main(["evaluate-ready", "--db", str(database), "--actor", "test-scheduler"])
    result = json.loads(capsys.readouterr().out)
    assert result["evaluated_count"] == 1
    assert result["error_count"] == 0
    assert result["results"][0]["pipeline"] == "crypto_payments"
    # The raw activity claim and its unlinked metric are excluded. The
    # independently reviewed integration intent and other metrics can still
    # support a buyer qualification; payment volume is not a mandatory gate.
    assert "payment_activity" not in result["results"][0]["fresh_metric_names"]
    assert any(
        item["reason"] == "MISSING_APPROVED_EXTERNAL_PAYMENT_CORROBORATION_REVIEW"
        for item in result["results"][0]["stale_metrics_excluded"]
    )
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
