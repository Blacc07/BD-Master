from datetime import datetime, timedelta, timezone

import pytest

from bd_master import orchestration
from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company, Evidence, Pipeline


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
                "crypto_payment_product_or_infrastructure": "https://example.com/payments",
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
        repo.add_evidence(
            company.company_id, pipeline.value,
            Evidence(
                "Reviewed acceptance source", source_url, claim,
                f"Reviewed acceptance excerpt for {claim}.",
                observed_at=datetime.fromisoformat(observed_at), confidence=0.99,
            ),
            actor="reviewer",
        )
        if claim in {
            "company_exchange_account_control",
            "verified_company_trading_activity",
        }:
            repo.review_hft_independent_evidence(
                company.company_id, pipeline.value, claim, source_url, "reviewer",
                company_attribution_confirmed=True,
                claim_attribution_confirmed=True,
                source_independence_confirmed=True,
                notes="Acceptance fixture explicitly attests attribution and independence.",
            )

    for metric_name, source_url in metrics.items():
        repo.save_reviewed_commercial_metric(
            company.company_id, pipeline.value, metric_name, 85,
            source_url, observed_at, "Explicit acceptance-test rubric.",
            reviewer="reviewer",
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
    repo.add_evidence(
        company.company_id, Pipeline.CRYPTO_PAYMENTS.value,
        Evidence(
            "Official company website", "https://example.com/about",
            "company_identity_and_first_party_presence",
            "Official company identity statement.", observed_at=now, confidence=0.99,
        ),
        actor="reviewer",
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
        (Pipeline.CRYPTO_PAYMENTS, "verified_payment_activity"),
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
    repo.add_evidence(
        company.company_id, pipeline.value,
        Evidence(
            "Official company website", "https://example.com/about",
            "company_identity_and_first_party_presence",
            "Current official company identity statement.",
            observed_at=now, confidence=0.99,
        ),
        actor="reviewer",
    )
    repo.add_evidence(
        company.company_id, pipeline.value,
        Evidence(
            "Old commercial activity report", "https://independent.example/activity",
            stale_claim,
            "Historical commercial activity statement.",
            observed_at=now - timedelta(days=91),
            confidence=0.99,
        ),
        actor="reviewer",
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
    ) == []
