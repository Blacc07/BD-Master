from datetime import datetime, timedelta, timezone

import pytest

from bd_master import orchestration
from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company, Pipeline


def _seed_reviewed_evidence(repo, company_id, pipeline, source_url, claim, excerpt,
                            observed_at, confidence=0.99):
    timestamp = observed_at.isoformat() if hasattr(observed_at, "isoformat") else observed_at
    with repo._connect() as connection:
        cursor = connection.execute(
            """INSERT INTO evidence(
                   company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
               ) VALUES(?,?,?,?,?,?,?,?)""",
            (company_id, pipeline, "Reviewed acceptance source", source_url,
             claim, excerpt, timestamp, confidence),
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
                (evidence_id, company_id, pipeline, claim, source_url, "fixture-reviewer",
                 timestamp, 1, 1, 1,
                 "Fixture confirms company attribution, claim attribution and source independence."),
            )
            event_type = "hft_independent_evidence.reviewed"
        repo._insert_audit_outbox_event(
            connection, event_id=f"fixture-evidence-{company_id}-{evidence_id}",
            event_type=event_type, actor_issuer="https://fixture-issuer",
            actor_subject="fixture-reviewer", entity_type="company", entity_id=company_id,
            payload={"operation":"test.fixture","details":details,
                     "maker_principal_id":["https://fixture-issuer","fixture-maker"]},
            occurred_at=timestamp,
        )


def _seed_reviewed_metric(repo, company_id, pipeline, metric_name, value,
                          source_url, observed_at, method):
    timestamp = observed_at.isoformat() if hasattr(observed_at, "isoformat") else observed_at
    with repo._connect() as connection:
        now = datetime.now(timezone.utc).isoformat()
        cursor = connection.execute(
            """INSERT INTO reviewed_commercial_metrics(
                   company_id,pipeline,metric_name,value,source_url,observed_at,
                   method,reviewed_by,reviewed_at,created_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (company_id, pipeline, metric_name, value, source_url, timestamp,
             method, "fixture-reviewer", now, now),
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


@pytest.mark.parametrize(
    ("pipeline", "excluded_claim", "claims", "metrics"),
    [
        (
            Pipeline.MARKET_MAKING_HFT,
            "retail_only_signal",
            {
                "company_identity_and_first_party_presence": "https://example.com/about",
                "market_making_or_hft_activity": "https://example.com/markets",
                "institutional_or_professional_presence": "https://example.com/institutional",
                "commercial_capacity": "https://example.com/capacity",
                "company_exchange_account_control": "https://registry.example/account",
                "verified_company_trading_activity": "https://regulator.example/trading",
                "retail_only_signal": "https://example.com/retail",
                "unsupported_entity": "https://registry.example/unsupported",
            },
            {
                "liquidity_and_trading_activity": "https://example.com/markets",
                "market_quality_need": "https://example.com/markets",
                "professional_maturity": "https://example.com/institutional",
            },
        ),
        (
            Pipeline.CRYPTO_PAYMENTS,
            "consumer_only_signal",
            {
                "company_identity_and_first_party_presence": "https://example.com/about",
                "operational_business": "https://example.com/operations",
                "payment_platform_or_checkout_activity": "https://example.com/payment-platform",
                "business_customer_or_merchant_focus": "https://example.com/merchants",
                "commercial_capacity": "https://example.com/capacity",
                "verified_payment_activity": "https://processor.example/activity",
                "consumer_only_signal": "https://example.com/consumer",
                "unsupported_entity": "https://registry.example/unsupported",
            },
            {
                "operational_maturity": "https://example.com/operations",
                "payment_activity": "https://processor.example/activity",
                "expansion_and_adoption": "https://example.com/merchants",
            },
        ),
    ],
)
def test_sqlite_run_cycle_rejects_reviewed_exclusion_even_with_complete_positive_inputs(
    monkeypatch, tmp_path, pipeline, excluded_claim, claims, metrics,
):
    monkeypatch.setenv(
        "BD_MASTER_ANALYST_KEY",
        "test-only-secret-material-that-is-at-least-32-bytes-long",
    )
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(
        orchestration, "RSSDiscoveryAdapter",
        lambda feeds: type("EmptyAdapter", (), {"discover": lambda self, selected: []})(),
    )
    monkeypatch.setattr(
        orchestration, "inspect_first_party_page",
        lambda website, page, purpose: {
            "purpose": purpose, "source_url": page, "page_title": "Exclusion Test Firm",
            "text": "Exclusion Test Firm official website.",
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "structured_data": [],
        },
    )

    repo = SQLiteRepository(tmp_path / f"{pipeline.value}-exclusion.sqlite3")
    company = Company("Exclusion Test Firm", "https://example.com")
    repo.save_company(company, actor="acceptance-setup")
    observed_at = datetime.now(timezone.utc).isoformat()

    for claim, source_url in claims.items():
        _seed_reviewed_evidence(
            repo, company.company_id, pipeline.value, source_url, claim,
            f"Reviewed acceptance excerpt for {claim}.", observed_at, 0.99,
        )

    for metric_name, source_url in metrics.items():
        _seed_reviewed_metric(
            repo, company.company_id, pipeline.value, metric_name, 85,
            source_url, observed_at, "Explicit acceptance-test rubric.",
        )

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "empty-feeds.toml",
        pipeline=pipeline.value, persist=True, evaluate_reviewed=True,
        actor="gate1-acceptance",
    )

    decisions = result["reviewed_qualification_results"]
    assert len(decisions) == 1
    assert decisions[0]["status"] == "REJECTED"
    assert excluded_claim in " ".join(decisions[0]["reasons"])
    assert "unsupported_entity" in " ".join(decisions[0]["reasons"])
    assert decisions[0]["submission_eligible"] is False
    assert decisions[0]["decision_id"] is not None
    assert repo.list_submissions(pipeline.value) == []
    assert result["safety"]["qualification_decisions_persisted"] is True


def test_sqlite_run_cycle_keeps_incomplete_prospect_ineligible(monkeypatch, tmp_path):
    monkeypatch.setenv(
        "BD_MASTER_ANALYST_KEY",
        "test-only-secret-material-that-is-at-least-32-bytes-long",
    )
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(
        orchestration, "RSSDiscoveryAdapter",
        lambda feeds: type("EmptyAdapter", (), {"discover": lambda self, selected: []})(),
    )
    monkeypatch.setattr(
        orchestration, "inspect_first_party_page",
        lambda website, page, purpose: {
            "purpose": purpose, "source_url": page, "page_title": "Incomplete Test Firm",
            "text": "Incomplete Test Firm official website.",
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "structured_data": [],
        },
    )

    repo = SQLiteRepository(tmp_path / "incomplete-prospect.sqlite3")
    company = Company("Incomplete Test Firm", "https://example.com")
    repo.save_company(company, actor="acceptance-setup")
    now = datetime.now(timezone.utc)
    _seed_reviewed_evidence(
        repo, company.company_id, Pipeline.CRYPTO_PAYMENTS.value,
        "https://example.com/about", "company_identity_and_first_party_presence",
        "Official company identity statement.", now, 0.99,
    )

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "empty-feeds.toml",
        pipeline=Pipeline.CRYPTO_PAYMENTS.value, persist=True,
        evaluate_reviewed=True, actor="gate1-incomplete-acceptance",
    )

    decisions = result["reviewed_qualification_results"]
    assert len(decisions) == 1
    assert decisions[0]["status"] in {"EXCLUDE", "MONITOR"}
    assert decisions[0]["submission_eligible"] is False
    assert decisions[0]["reasons"]
    assert repo.list_submissions(Pipeline.CRYPTO_PAYMENTS.value) == []



@pytest.mark.parametrize(
    ("pipeline", "stale_claim"),
    [
        (Pipeline.MARKET_MAKING_HFT, "market_making_or_hft_activity"),
        (Pipeline.CRYPTO_PAYMENTS, "crypto_payment_product_or_infrastructure"),
    ],
)
def test_sqlite_run_cycle_reports_stale_evidence_and_keeps_candidate_ineligible(
    monkeypatch, tmp_path, pipeline, stale_claim,
):
    monkeypatch.setenv(
        "BD_MASTER_ANALYST_KEY",
        "test-only-secret-material-that-is-at-least-32-bytes-long",
    )
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(
        orchestration, "RSSDiscoveryAdapter",
        lambda feeds: type("EmptyAdapter", (), {"discover": lambda self, selected: []})(),
    )
    monkeypatch.setattr(
        orchestration, "inspect_first_party_page",
        lambda website, page, purpose: {
            "purpose": purpose, "source_url": page, "page_title": "Stale Evidence Firm",
            "text": "Stale Evidence Firm official website.",
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "structured_data": [],
        },
    )

    repo = SQLiteRepository(tmp_path / f"{pipeline.value}-stale-cycle.sqlite3")
    company = Company("Stale Evidence Firm", "https://example.com")
    repo.save_company(company, actor="acceptance-setup")
    now = datetime.now(timezone.utc)
    _seed_reviewed_evidence(
        repo, company.company_id, pipeline.value, "https://example.com/about",
        "company_identity_and_first_party_presence",
        "Current official company identity statement.", now, 0.99,
    )
    _seed_reviewed_evidence(
        repo, company.company_id, pipeline.value,
        "https://independent.example/activity", stale_claim,
        "Historical commercial activity statement.",
        now - timedelta(days=91), 0.99,
    )

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "empty-feeds.toml",
        pipeline=pipeline.value, persist=True,
        evaluate_reviewed=True, actor="gate1-stale-acceptance",
    )

    assert len(result["reviewed_qualification_results"]) == 1
    decision = result["reviewed_qualification_results"][0]
    assert decision["submission_eligible"] is False
    assert decision["status"] in {"EXCLUDE", "MONITOR"}
    assert any(
        item["claim"] == stale_claim
        and item["reason"] == "OBSERVATION_EXCEEDS_MAXIMUM_AGE"
        for item in decision["stale_evidence_excluded"]
    )
    assert repo.list_submissions(pipeline.value) == []



def test_sqlite_reviewed_cycle_never_qualifies_report_only_commercial_observations(
    monkeypatch, tmp_path,
):
    from bd_master.sources.commercial import CommercialObservation

    monkeypatch.setenv(
        "BD_MASTER_ANALYST_KEY",
        "test-only-secret-material-that-is-at-least-32-bytes-long",
    )
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(
        orchestration, "RSSDiscoveryAdapter",
        lambda feeds: type("EmptyAdapter", (), {"discover": lambda self, selected: []})(),
    )
    monkeypatch.setattr(
        orchestration, "inspect_first_party_page",
        lambda website, page, purpose: {
            "purpose": purpose, "source_url": page, "page_title": "Observation Isolation Firm",
            "text": "Observation Isolation Firm official website.",
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "structured_data": [],
        },
    )

    class ReportOnlyProvider:
        name = "acceptance-provider"

        def fetch_company_observations(self, company, pipeline):
            return [CommercialObservation(
                company_id=company["company_id"],
                pipeline=pipeline,
                dimension="payment_activity",
                value={"window_days": 30, "transaction_count": 1000},
                source_name="Authorized processor report",
                source_url="https://processor.example/report",
                excerpt="A report-only observation of payment activity.",
                observed_at=datetime.now(timezone.utc),
                source_group="processor.example",
            )]

    repo = SQLiteRepository(tmp_path / "commercial-observation-isolation.sqlite3")
    company = Company("Observation Isolation Firm", "https://example.com")
    repo.save_company(company, actor="acceptance-setup")

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "empty-feeds.toml",
        pipeline=Pipeline.CRYPTO_PAYMENTS.value,
        persist=True, evaluate_reviewed=True, actor="commercial-isolation-acceptance",
        commercial_adapters=(ReportOnlyProvider(),),
    )

    assert result["commercial_research"]["observation_count"] == 1
    assert result["commercial_research"]["persisted"] is False
    assert result["commercial_research"]["qualification_usable"] is False
    assert result["commercial_research"]["qualification_effect"] == "NONE"
    assert result["reviewed_qualification_results"] == []
    assert repo.list_submissions(Pipeline.CRYPTO_PAYMENTS.value) == []
    assert repo.list_pipeline_evidence(
        company.company_id, Pipeline.CRYPTO_PAYMENTS.value,
    ) == []
    assert repo.list_reviewed_commercial_metrics(
        company.company_id, Pipeline.CRYPTO_PAYMENTS.value,
    ) == {}
