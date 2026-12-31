from datetime import datetime, timezone
import json
from pathlib import Path

import pytest

from bd_master.models import Pipeline
from bd_master import orchestration


def _seed_reviewed_evidence(repo, company_id, pipeline, source_name, source_url,
                            claim, excerpt, observed_at, confidence=0.95):
    """Seed immutable, already-reviewed rows for orchestration integration tests only."""
    timestamp = observed_at.isoformat() if hasattr(observed_at, "isoformat") else observed_at
    with repo._connect() as connection:
        cursor = connection.execute(
            """INSERT INTO evidence(
                   company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
               ) VALUES(?,?,?,?,?,?,?,?)""",
            (company_id, pipeline, source_name, source_url, claim, excerpt, timestamp, confidence),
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
                 "Fixture confirms exact company attribution, claim attribution and source independence."),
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
    return evidence_id


def _seed_reviewed_metric(repo, company_id, pipeline, metric_name, value,
                          source_url, observed_at, method):
    timestamp = observed_at.isoformat() if hasattr(observed_at, "isoformat") else observed_at
    with repo._connect() as connection:
        existing = connection.execute(
            """SELECT metric_id FROM reviewed_commercial_metrics
               WHERE company_id=? AND pipeline=? AND metric_name=?
                 AND source_url=? AND observed_at=?""",
            (company_id, pipeline, metric_name, source_url, timestamp),
        ).fetchone()
        if existing is not None:
            return int(existing["metric_id"])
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
    return metric_id


class FakeAdapter:
    def __init__(self, feeds):
        self.feeds = feeds

    def discover(self, pipeline):
        if pipeline == Pipeline.CRYPTO_PAYMENTS:
            return []
        return [{
            "signal_id": "sig-1",
            "pipeline": "market_making_hft",
            "article_url": "https://news.example.org/story",
            "title": "Example Market Makers expands market making services",
            "summary": "Example Market Makers provides liquidity to venues.",
            "published_at": None,
            "observed_at": "2026-12-23T10:00:00+00:00",
        }]


class FakeRepository:
    def __init__(self):
        self.saved_signals = []
        self.saved_identity = []
        self.saved_activity = []
        self.saved_hft = []
        self.saved_payments = []
        self.saved_public_contacts = []
        self.saved_first_party_verifications = []
        self.extra_companies = []
        self.research_queue = []

    def save_signals(self, signals, actor):
        self.saved_signals.extend(signals)
        return len(signals)

    def list_unlinked_discovery_signals(self):
        return [{
            "signal_id": "sig-1",
            "pipeline": "market_making_hft",
            "article_url": "https://news.example.org/story",
            "title": "Example Market Makers expands market making services",
            "summary": "Example Market Makers provides liquidity to venues.",
            "published_at": None,
            "observed_at": "2026-12-23T10:00:00+00:00",
        }]

    def list_identity_match_companies(self):
        return [{
            "company_id": "co-1",
            "name": "Example Market Makers",
            "website": "https://examplemarketmakers.com",
        }, *self.extra_companies]

    def list_companies_requiring_first_party_research(self, pipelines=None):
        return [
            item for item in self.research_queue
            if pipelines is None or item["pipeline"] in pipelines
        ]

    def save_identity_match_candidate(self, match, actor):
        self.saved_identity.append(match)
        return 41

    def save_identity_activity_candidate(self, candidate_id, assessment, actor):
        self.saved_activity.append((candidate_id, assessment))
        return 51

    def get_company(self, company_id):
        return {"company_id": company_id, "name": "Example Market Makers",
                "website": "https://examplemarketmakers.com"}

    def save_hft_activity_assessment(self, company_id, assessment, actor):
        self.saved_hft.append((company_id, assessment))

    def save_crypto_payment_assessment(self, company_id, assessment, actor):
        self.saved_payments.append((company_id, assessment))

    def save_public_contact_candidates(self, company_id, result, actor):
        self.saved_public_contacts.append((company_id, result, actor))
        return len(result["candidates"])

    def save_first_party_verification(self, company_id, result, actor):
        self.saved_first_party_verifications.append((company_id, result, actor))
        return len(self.saved_first_party_verifications)

    def list_submissions(self, pipeline=None):
        return []


def _fake_homepage(official_website, page_url, purpose):
    return {
        "purpose": purpose,
        "source_url": official_website,
        "page_title": "Example Market Makers",
        "text": "Example Market Makers provides market making and liquidity provision services.",
        "retrieved_at": "2026-12-23T10:00:00+00:00",
    }


def test_cycle_reports_commercial_adapter_observations_without_qualification_effect(monkeypatch, tmp_path):
    from bd_master.sources.commercial import CommercialObservation

    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_homepage)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", FakeAdapter)

    class ReportOnlyAdapter:
        name = "acceptance-provider"

        def __init__(self):
            self.calls = []

        def fetch_company_observations(self, company, pipeline):
            self.calls.append((dict(company), pipeline))
            return [CommercialObservation(
                company_id=company["company_id"],
                pipeline=pipeline,
                dimension="liquidity_and_trading_activity",
                value={"window_days": 30, "trade_count": 42},
                source_name="Authorized research provider",
                source_url="https://provider.example/report",
                excerpt="A bounded report-only commercial activity observation.",
                observed_at=datetime.now(timezone.utc),
                source_group="provider.example",
            )]

    provider = ReportOnlyAdapter()
    repo = FakeRepository()
    repo.extra_companies = [
        {"company_id": "co-2", "name": "Second Firm", "website": "https://second.example"},
        {"company_id": "co-3", "name": "Third Firm", "website": "https://third.example"},
    ]
    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "feeds.toml",
        pipeline=Pipeline.MARKET_MAKING_HFT.value,
        commercial_adapters=(provider,),
        max_research_companies=1,
    )

    assert len(provider.calls) == 1
    assert provider.calls[0][0] == {
        "company_id": "co-1",
        "name": "Example Market Makers",
        "website": "https://examplemarketmakers.com",
    }
    assert provider.calls[0][1] is Pipeline.MARKET_MAKING_HFT
    assert result["commercial_research"]["status"] == "COMPLETED"
    assert result["commercial_research"]["observation_count"] == 1
    assert result["commercial_research"]["qualification_usable"] is False
    assert result["commercial_research"]["persisted"] is False
    assert result["commercial_research"]["qualification_effect"] == "NONE"
    assert result["reviewed_qualification_results"] == []
    assert result["safety"]["qualification_decisions_persisted"] is False


def test_commercial_provider_failure_is_reported_without_aborting_cycle(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_homepage)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", FakeAdapter)

    class UnavailableProvider:
        name = "unavailable-provider"

        def fetch_company_observations(self, company, pipeline):
            raise RuntimeError("Authorization: Bearer must-not-appear")

    repo = FakeRepository()
    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "feeds.toml",
        pipeline=Pipeline.MARKET_MAKING_HFT.value,
        commercial_adapters=(UnavailableProvider(),),
    )

    research = result["commercial_research"]
    assert research["status"] == "COMPLETED_WITH_ERRORS"
    assert research["attempted_provider_calls"] == 1
    assert research["observation_count"] == 0
    assert research["errors"][0]["status"] == "UNAVAILABLE"
    assert "must-not-appear" not in str(research)
    assert result["totals"]["discovered"] == 1
    assert result["totals"]["companies_researched"] == 1
    assert result["run_mode"] == "DRY_RUN"


def test_autonomous_cycle_adds_free_web_search_signals_to_the_qualification_discovery_queue(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from bd_master.discovery.signals import DiscoverySignal

    monkeypatch.setenv(
        "BD_MASTER_ANALYST_KEY",
        "test-only-secret-material-that-is-at-least-32-bytes-long",
    )
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_homepage)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", FakeAdapter)
    web_signal = DiscoverySignal(
        pipeline=Pipeline.MARKET_MAKING_HFT,
        source_name="DuckDuckGo HTML",
        feed_url="https://html.duckduckgo.com/html/?q=market+maker",
        article_url="https://new-market-maker.example/about",
        title="New Market Maker",
        summary="Digital asset market making and CEX liquidity services.",
        publisher="new-market-maker.example",
        published_at=None,
        matched_terms=("market making", "CEX liquidity"),
        observed_at=datetime.now(timezone.utc),
    )
    monkeypatch.setattr(
        orchestration,
        "discover_web_signals",
        lambda **kwargs: SimpleNamespace(
            signals=[web_signal],
            query_count=6,
            source_status={"market_making_hft:1": {"status": "OK", "records": 1}},
        ),
    )

    class AutonomousRepository(FakeRepository):
        def list_companies(self):
            return []

    repository = AutonomousRepository()
    result = orchestration.run_cycle(
        repository,
        config_path=tmp_path / "feeds.toml",
        pipeline=Pipeline.MARKET_MAKING_HFT.value,
        persist=True,
        evaluate_reviewed=True,
        autonomous=True,
    )

    assert web_signal in repository.saved_signals
    assert result["web_search_discovery"][0]["query_count"] == 6
    assert result["web_search_discovery"][0]["signal_count"] == 1
    assert result["totals"]["web_search_signals"] == 1
    assert result["stages"]["web_search_discovery"] == "COMPLETED"
    assert result["safety"]["automated_outreach"] is False


def test_cycle_defaults_to_dry_run_and_does_not_persist(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_homepage)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", FakeAdapter)
    repo = FakeRepository()

    result = orchestration.run_cycle(repo, config_path=tmp_path / "feeds.toml")

    assert result["run_mode"] == "DRY_RUN"
    assert result["totals"]["discovered"] == 1
    assert result["totals"]["identity_match_candidates"] == 1
    assert result["totals"]["identity_and_activity_candidates"] == 1
    assert repo.saved_signals == []
    assert repo.saved_identity == []
    assert repo.saved_activity == []
    assert repo.saved_hft == []
    assert result["totals"]["companies_researched"] == 1
    assert result["totals"]["hft_assessments"] == 1
    assert result["totals"]["first_party_source_verifications"] == 1
    assert result["totals"]["first_party_claims_attributed"] >= 2
    assert result["first_party_verifications"][0]["qualification_usable"] is False
    assert result["safety"]["new_company_records_created"] == 0
    assert result["stages"]["qualification"] == "SKIPPED_REQUIRES_EXPLICIT_EVALUATE_REVIEWED_FLAG"
    assert result["commercial_research"]["status"] == "NOT_CONFIGURED"
    assert result["commercial_research"]["attempted_provider_calls"] == 0
    assert result["commercial_research"]["qualification_effect"] == "NONE"


def test_persist_mode_saves_candidates_but_never_qualifies(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_homepage)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", FakeAdapter)
    repo = FakeRepository()

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "feeds.toml", persist=True, actor="test-runner",
    )

    assert result["run_mode"] == "PERSIST"
    assert result["totals"]["newly_persisted"] == 1
    assert len(repo.saved_signals) == 1
    assert len(repo.saved_identity) == 1
    assert len(repo.saved_activity) == 1
    assert repo.saved_activity[0][0] == 41
    assert repo.saved_activity[0][1]["qualification_usable"] is False
    assert len(repo.saved_hft) == 1
    assert result["totals"]["first_party_source_verifications"] == 1
    assert result["totals"]["first_party_source_verifications_persisted"] == 1
    assert len(repo.saved_first_party_verifications) == 1
    assert repo.saved_first_party_verifications[0][1]["qualification_usable"] is False
    assert result["safety"]["first_party_verification_assessments_are_qualification_evidence"] is False
    assert result["first_party_verifications"][0]["status"] == "SOURCE_AND_IDENTITY_VERIFIED"
    assert repo.saved_hft[0][1]["qualification_usable"] is False
    assert result["totals"]["companies_researched"] == 1
    assert result["safety"]["signals_linked_or_promoted"] == 0
    assert result["stages"]["qualification"] == "SKIPPED_REQUIRES_EXPLICIT_EVALUATE_REVIEWED_FLAG"


def test_invalid_actor_is_rejected_before_running(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_homepage)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", FakeAdapter)
    import pytest
    with pytest.raises(ValueError, match="actor"):
        orchestration.run_cycle(FakeRepository(), config_path=tmp_path / "feeds.toml", actor=" ")



def test_ambiguous_name_matches_are_saved_but_never_converged(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_homepage)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", FakeAdapter)

    class AmbiguousRepository(FakeRepository):
        def list_identity_match_companies(self):
            return [
                {"company_id": "co-1", "name": "Example Market Makers",
                 "website": "https://one.example.com"},
                {"company_id": "co-2", "name": "Example Market Makers",
                 "website": "https://two.example.com"},
            ]

    repo = AmbiguousRepository()
    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "feeds.toml", persist=True,
    )

    assert result["totals"]["identity_match_candidates"] == 2
    assert result["totals"]["identity_and_activity_candidates"] == 0
    assert len(repo.saved_identity) == 2
    assert all(item["status"] == "AMBIGUOUS_IDENTITY_CANDIDATE"
               for item in repo.saved_identity)
    assert repo.saved_activity == []



def test_dry_run_matches_fresh_signals_without_database_writes(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_homepage)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", FakeAdapter)

    class EmptyQueueRepository(FakeRepository):
        def list_unlinked_discovery_signals(self):
            return []

    repo = EmptyQueueRepository()
    result = orchestration.run_cycle(repo, config_path=tmp_path / "feeds.toml")

    assert result["totals"]["discovered"] == 1
    assert result["totals"]["identity_match_candidates"] == 1
    assert result["totals"]["identity_and_activity_candidates"] == 1
    assert result["totals"]["companies_researched"] == 1
    assert repo.saved_signals == []
    assert repo.saved_identity == []


def test_hft_candidate_queue_surfaces_unreviewed_first_party_activity_without_qualifying():
    queue = orchestration._commercial_candidate_queue(
        Pipeline.MARKET_MAKING_HFT.value,
        hft_assessments=[
            {
                "review_status": "UNREVIEWED",
                "assessment": {"direct_market_making_language_found": True},
            },
            {
                "review_status": "UNREVIEWED",
                "assessment": {"direct_market_making_language_found": False},
            },
        ],
    )
    assert queue["first_party_activity_assessments"] == 2
    assert queue["direct_activity_language_candidates"] == 1
    assert queue["unreviewed_activity_assessments"] == 2
    assert queue["unreviewed_numeric_metric_claims"] == 0


def test_payment_candidate_queue_separates_unreviewed_approved_and_rejected_claims():
    queue = orchestration._commercial_candidate_queue(
        Pipeline.CRYPTO_PAYMENTS.value,
        payment_assessments=[
            {
                "review_status": "UNREVIEWED",
                "assessment": {"business_payment_language_found": True},
            },
        ],
        payment_metric_claims=[
            {"review_status": "UNREVIEWED", "review_decision": None},
            {"review_status": "REVIEWED", "review_decision": "APPROVE_AS_METRIC"},
            {"review_status": "REVIEWED", "review_decision": "REJECT"},
        ],
    )
    assert queue["first_party_activity_assessments"] == 1
    assert queue["direct_activity_language_candidates"] == 1
    assert queue["unreviewed_activity_assessments"] == 1
    assert queue["unreviewed_numeric_metric_claims"] == 1
    assert queue["approved_numeric_metric_claims"] == 1
    assert queue["rejected_numeric_metric_claims"] == 1


def test_candidate_queue_rejects_unknown_pipeline():
    import pytest
    with pytest.raises(ValueError, match="Unsupported commercial candidate pipeline"):
        orchestration._commercial_candidate_queue("unknown")


def test_commercial_input_readiness_reports_missing_claims_and_metrics_without_qualifying():
    company = {"company_id": "co-readiness", "name": "Readiness Test Firm"}
    readiness = orchestration._commercial_input_readiness(
        company,
        Pipeline.CRYPTO_PAYMENTS.value,
        [{"claim": "operational_business"}],
        {"operational_maturity": {"value": 70}},
    )

    assert readiness["status"] == "INPUTS_INCOMPLETE"
    assert readiness["data_coverage_complete"] is False
    assert "payment_platform_or_checkout_activity" in readiness["missing_required_claims"]
    assert "payment_activity" in readiness["missing_metric_dimensions"]
    assert readiness["not_a_qualification_decision"] is True
    assert readiness["qualification_usable"] is False


def test_commercial_input_readiness_complete_only_when_all_required_inputs_exist():
    company = {"company_id": "co-ready", "name": "Ready Test Firm"}
    pipeline = Pipeline.MARKET_MAKING_HFT.value
    claims = list(orchestration.CHECK_EVIDENCE_CLAIMS[pipeline].values())
    metrics = {
        name: {"value": 80}
        for name in orchestration.PIPELINE_DIMENSIONS[pipeline]
    }
    readiness = orchestration._commercial_input_readiness(
        company, pipeline, [{"claim": claim} for claim in claims], metrics,
    )

    assert readiness["status"] == "INPUTS_COMPLETE"
    assert readiness["data_coverage_complete"] is True
    assert readiness["missing_required_claims"] == []
    assert readiness["missing_metric_dimensions"] == []
    assert readiness["qualification_usable"] is False


def test_registered_company_count_ignores_non_creation_identity_outcomes():
    assert orchestration._count_registered_companies([
        {"status": "COMPANY_REGISTERED_FOR_RESEARCH"},
        {"status": "ALREADY_DECIDED"},
        {"status": "IDENTITY_REJECTED"},
        {},
        None,
    ]) == 1


def test_cycle_discovers_new_domains_in_dry_run_without_creating_companies(monkeypatch, tmp_path):
    from bd_master.database.repository import SQLiteRepository
    from bd_master.discovery.signals import DiscoverySignal

    database = tmp_path / "new-domain-dry-run.sqlite3"
    repo = SQLiteRepository(database)
    signal = DiscoverySignal(
        pipeline=Pipeline.MARKET_MAKING_HFT,
        source_name="Test publisher",
        feed_url="https://news.example.org/rss",
        article_url="https://news.example.org/story",
        title="Example market maker expands",
        summary="The company is Example Market Makers at examplemarketmakers.io.",
        publisher="news.example.org",
        published_at=None,
        matched_terms=("market maker",),
        observed_at=datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc),
    )

    class OneSignalAdapter:
        def __init__(self, feeds):
            pass

        def discover(self, pipeline):
            return [signal] if pipeline == Pipeline.MARKET_MAKING_HFT else []

    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", OneSignalAdapter)
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_homepage)

    result = orchestration.run_cycle(repo, config_path=tmp_path / "feeds.toml")
    assert result["totals"]["new_company_domain_candidates"] == 1
    assert result["totals"]["new_company_domain_candidates_persisted"] == 0
    assert result["totals"]["new_company_identity_registrations"] == 0
    assert result["totals"]["new_company_records_created"] == 0
    assert result["safety"]["new_company_records_created"] == 0
    assert result["safety"]["signals_linked_or_promoted"] == 0
    assert result["new_company_identity_registrations"] == []
    assert repo.list_companies() == []
    assert result["run_mode"] == "DRY_RUN"


@pytest.mark.parametrize(
    ("pipeline", "company_name", "domain", "summary"),
    [
        (
            Pipeline.MARKET_MAKING_HFT,
            "Example HFT Markets",
            "examplehftmarkets.com",
            "Example HFT Markets provides liquidity at examplehftmarkets.com.",
        ),
        (
            Pipeline.CRYPTO_PAYMENTS,
            "Example Stablecoin Payments",
            "examplestablecoinpayments.com",
            "Example Stablecoin Payments operates at examplestablecoinpayments.com.",
        ),
    ],
)
def test_new_company_discovery_to_verified_identity_registration_end_to_end(
    monkeypatch, tmp_path, pipeline, company_name, domain, summary,
):
    from bd_master.database.repository import SQLiteRepository
    from bd_master.discovery.signals import DiscoverySignal
    import bd_master.new_company_research as new_company_research

    monkeypatch.setenv(
        "BD_MASTER_ANALYST_KEY",
        "test-only-secret-material-that-is-at-least-32-bytes-long",
    )
    database = tmp_path / f"{pipeline.value}-identity-cycle.sqlite3"
    repo = SQLiteRepository(database)
    signal = DiscoverySignal(
        pipeline=pipeline,
        source_name="Acceptance test publisher",
        feed_url="https://news.example.org/rss",
        article_url="https://news.example.org/story",
        title=f"{company_name} announces a new business milestone",
        summary=summary,
        publisher="news.example.org",
        published_at=None,
        matched_terms=("market making",) if pipeline == Pipeline.MARKET_MAKING_HFT
            else ("crypto payments",),
        observed_at=datetime.now(timezone.utc),
    )

    class OneSignalAdapter:
        def __init__(self, feeds):
            pass

        def discover(self, selected_pipeline):
            return [signal] if selected_pipeline == pipeline else []

    def official_homepage(official_website, page_url, purpose):
        return {
            "purpose": purpose,
            "source_url": official_website,
            "page_title": company_name,
            "text": f"{company_name} provides services relevant to {pipeline.value}.",
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "structured_data": [json.dumps({
                "@context": "https://schema.org",
                "@type": "Organization",
                "name": company_name,
                "url": official_website,
            })],
        }

    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", OneSignalAdapter)
    monkeypatch.setattr(orchestration, "inspect_first_party_page", official_homepage)
    monkeypatch.setattr(new_company_research, "inspect_first_party_page", official_homepage)

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "feeds.toml",
        pipeline=pipeline.value, persist=True, actor="acceptance-test",
    )

    companies = repo.list_companies()
    assert result["run_mode"] == "PERSIST"
    assert result["totals"]["discovered"] == 1
    assert result["totals"]["new_company_domain_candidates"] == 1
    assert result["totals"]["new_company_domain_candidates_persisted"] == 1
    assert result["totals"]["new_company_homepages_researched"] == 1
    assert result["totals"]["new_company_identity_registrations"] == 1
    assert result["totals"]["new_company_records_created"] == 1
    assert result["totals"]["new_company_signals_linked"] == 1
    assert result["safety"]["new_company_records_created"] == 1
    assert result["safety"]["signals_linked_or_promoted"] == 1
    assert len(result["new_company_identity_registrations"]) == 1
    assert result["new_company_identity_registrations"][0]["status"] == "COMPANY_REGISTERED_FOR_RESEARCH"
    assert len(companies) == 1
    assert companies[0]["name"] == company_name
    assert companies[0]["website"] == f"https://{domain}"
    stored_signals = repo.list_signals()
    assert len(stored_signals) == 1
    assert stored_signals[0]["company_id"] == companies[0]["company_id"]
    assert stored_signals[0]["review_state"] == "PROMOTED_TO_COMPANY"
    assert result["safety"]["automated_outreach"] is False
    assert result["safety"]["trading_or_payments"] is False


def test_cycle_persists_new_domain_candidate_and_unreviewed_homepage(monkeypatch, tmp_path):
    from bd_master.database.repository import SQLiteRepository
    from bd_master.discovery.signals import DiscoverySignal
    import bd_master.new_company_research as new_company_research

    database = tmp_path / "new-domain-persist.sqlite3"
    repo = SQLiteRepository(database)
    signal = DiscoverySignal(
        pipeline=Pipeline.CRYPTO_PAYMENTS,
        source_name="Test publisher",
        feed_url="https://news.example.org/rss",
        article_url="https://news.example.org/story",
        title="Merchant payments provider announces crypto settlement",
        summary="Example Pay Services operates at examplepayservices.com.",
        publisher="news.example.org",
        published_at=None,
        matched_terms=("crypto settlement",),
        observed_at=datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc),
    )

    class OneSignalAdapter:
        def __init__(self, feeds):
            pass

        def discover(self, pipeline):
            return [signal] if pipeline == Pipeline.CRYPTO_PAYMENTS else []

    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", OneSignalAdapter)
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_homepage)
    monkeypatch.setattr(new_company_research, "inspect_first_party_page", _fake_homepage)

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "feeds.toml", persist=True, actor="test-runner",
    )
    assert result["totals"]["new_company_domain_candidates"] == 1
    assert result["totals"]["new_company_domain_candidates_persisted"] == 1
    assert result["totals"]["new_company_homepages_researched"] == 1
    assert result["safety"]["new_company_records_created"] == 0
    assert repo.list_companies() == []
    import sqlite3
    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            "SELECT review_status,qualification_usable FROM new_company_domain_observations"
        ).fetchall()
    assert rows == [("UNREVIEWED", 0)]


class PaymentOnlyAdapter:
    def __init__(self, feeds):
        pass

    def discover(self, pipeline):
        if pipeline != Pipeline.CRYPTO_PAYMENTS:
            return []
        return [{
            "signal_id": "payment-signal-1",
            "pipeline": "crypto_payments",
            "article_url": "https://news.example.org/payment-story",
            "title": "Example Pay Services expands merchant settlement",
            "summary": "Example Pay Services offers crypto payment infrastructure.",
            "published_at": None,
            "observed_at": "2026-12-23T10:00:00+00:00",
        }]


class PaymentOnlyRepository(FakeRepository):
    def __init__(self):
        super().__init__()
        self.saved_metric_claims = []
        self.saved_external_corroboration = []

    def list_crypto_payment_metric_claims(self, company_id):
        return []

    def save_crypto_payment_external_corroboration(self, company_id, candidate, actor):
        self.saved_external_corroboration.append(candidate)
        return len(self.saved_external_corroboration)

    def list_unlinked_discovery_signals(self):
        return [{
            "signal_id": "payment-signal-1",
            "pipeline": "crypto_payments",
            "article_url": "https://news.example.org/payment-story",
            "title": "Example Pay Services expands merchant settlement",
            "summary": "Example Pay Services offers crypto payment infrastructure.",
            "published_at": None,
            "observed_at": "2026-12-23T10:00:00+00:00",
        }]

    def list_identity_match_companies(self):
        return [{
            "company_id": "payment-co-1",
            "name": "Example Pay Services",
            "website": "https://examplepayservices.com",
        }]

    def get_company(self, company_id):
        return {
            "company_id": company_id,
            "name": "Example Pay Services",
            "website": "https://examplepayservices.com",
        }

    def save_crypto_payment_metric_claims(self, company_id, result, actor):
        self.saved_metric_claims.extend(result["claims"])
        return list(range(1, len(result["claims"]) + 1))


def _fake_payment_homepage(official_website, page_url, purpose):
    return {
        "purpose": purpose,
        "source_url": official_website,
        "page_title": "Merchant payment platform",
        "text": (
            "Example Pay Services operates a crypto payment gateway and processed "
            "USD 2.5 million in merchant payments for 1,200 merchants."
        ),
        "retrieved_at": "2026-12-23T10:00:00+00:00",
    }


def test_payment_cycle_extracts_numeric_claims_without_persisting_in_dry_run(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_payment_homepage)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", PaymentOnlyAdapter)
    repo = PaymentOnlyRepository()

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "feeds.toml", pipeline="crypto_payments",
    )

    assert result["totals"]["crypto_payment_assessments"] == 1
    assert result["totals"]["crypto_payment_metric_claims"] == 2
    assert result["totals"]["crypto_payment_metric_claims_persisted"] == 0
    assert repo.saved_metric_claims == []
    assert result["stages"]["qualification"] == "SKIPPED_REQUIRES_EXPLICIT_EVALUATE_REVIEWED_FLAG"


def test_payment_cycle_persists_metric_claim_candidates_only_in_persist_mode(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_payment_homepage)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", PaymentOnlyAdapter)
    repo = PaymentOnlyRepository()

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "feeds.toml",
        pipeline="crypto_payments", persist=True, actor="test-runner",
    )

    assert result["totals"]["crypto_payment_metric_claims"] == 2
    assert result["totals"]["crypto_payment_metric_claims_persisted"] == 2
    assert len(repo.saved_metric_claims) == 2
    assert all(item["qualification_usable"] is False for item in repo.saved_metric_claims)
    assert result["stages"]["qualification"] == "SKIPPED_REQUIRES_EXPLICIT_EVALUATE_REVIEWED_FLAG"


def test_payment_cycle_collects_external_claim_candidates_in_dry_run(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_payment_homepage)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", PaymentOnlyAdapter)
    repo = PaymentOnlyRepository()

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "feeds.toml", pipeline="crypto_payments",
    )

    assert result["totals"]["crypto_payment_external_corroboration_candidates"] == 1
    assert result["totals"]["crypto_payment_external_corroboration_persisted"] == 0
    assert repo.saved_external_corroboration == []
    assert result["stages"]["qualification"] == "SKIPPED_REQUIRES_EXPLICIT_EVALUATE_REVIEWED_FLAG"


def test_payment_cycle_persists_external_claim_candidates_only_when_requested(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_payment_homepage)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", PaymentOnlyAdapter)
    repo = PaymentOnlyRepository()

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "feeds.toml",
        pipeline="crypto_payments", persist=True, actor="test-runner",
    )

    assert result["totals"]["crypto_payment_external_corroboration_candidates"] == 1
    assert result["totals"]["crypto_payment_external_corroboration_persisted"] == 1
    assert len(repo.saved_external_corroboration) == 1
    assert repo.saved_external_corroboration[0]["qualification_usable"] is False
    assert result["stages"]["qualification"] == "SKIPPED_REQUIRES_EXPLICIT_EVALUATE_REVIEWED_FLAG"



def test_reviewed_qualification_dry_run_previews_without_persisting(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_homepage)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", FakeAdapter)

    class ReviewedRepository(FakeRepository):
        def __init__(self):
            super().__init__()
            self.saved_decisions = []

        def list_companies(self):
            return [{"company_id": "co-1", "name": "Example Market Makers"}]

        def list_reviewed_commercial_metrics(self, company_id, pipeline):
            return {}

        def list_pipeline_evidence(self, company_id, pipeline):
            return [{"claim": "reviewed-evidence-placeholder"}]

        def save_automated_decision(self, company_id, decision, actor):
            self.saved_decisions.append((company_id, decision, actor))
            return 77

    repo = ReviewedRepository()
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", "test-only-secret-material-that-is-at-least-32-bytes-long")
    monkeypatch.setattr(
        orchestration,
        "build_reviewed_evidence_payload",
        lambda repository, company_id, pipeline, metrics: {
            "company_id": company_id,
            "pipeline": pipeline,
            "identity_status": "UNKNOWN",
            "identity_invalid_definitive": False,
            "hard_checks": {
                "token_or_entity_identity_verified": "UNKNOWN",
                "active_market_activity": "UNKNOWN",
                "professional_market_presence": "UNKNOWN",
                "commercial_capacity": "UNKNOWN",
            },
            "commercial_metrics": {},
            "evidence": [],
            "stale_evidence": [],
            "stale_metrics": [],
            "unavailable_sources": [],
            "retry_count": 0,
        },
    )

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "feeds.toml", pipeline=Pipeline.MARKET_MAKING_HFT.value, evaluate_reviewed=True,
    )

    assert result["reviewed_qualification_errors"] == []
    assert result["stages"]["qualification"] == "COMPLETED_REVIEWED_EVIDENCE_ONLY"
    assert len(result["reviewed_qualification_results"]) == 1
    assert result["reviewed_qualification_results"][0]["decision_id"] is None
    assert repo.saved_decisions == []


def test_reviewed_qualification_persists_only_reviewed_decisions_when_opted_in(monkeypatch, tmp_path):
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", "test-only-secret-material-that-is-at-least-32-bytes-long")
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_homepage)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", FakeAdapter)

    class ReviewedRepository(FakeRepository):
        def __init__(self):
            super().__init__()
            self.saved_decisions = []

        def list_companies(self):
            return [{"company_id": "co-1", "name": "Example Market Makers"}]

        def list_reviewed_commercial_metrics(self, company_id, pipeline):
            return {}

        def list_pipeline_evidence(self, company_id, pipeline):
            return [{"claim": "reviewed-evidence-placeholder"}]

        def save_automated_decision(self, company_id, decision, actor):
            self.saved_decisions.append((company_id, decision, actor))
            return 88

    repo = ReviewedRepository()
    monkeypatch.setattr(
        orchestration,
        "build_reviewed_evidence_payload",
        lambda repository, company_id, pipeline, metrics: {
            "company_id": company_id,
            "pipeline": pipeline,
            "identity_status": "UNKNOWN",
            "identity_invalid_definitive": False,
            "hard_checks": {
                "token_or_entity_identity_verified": "UNKNOWN",
                "active_market_activity": "UNKNOWN",
                "professional_market_presence": "UNKNOWN",
                "commercial_capacity": "UNKNOWN",
            },
            "commercial_metrics": {},
            "evidence": [],
            "stale_evidence": [],
            "stale_metrics": [],
            "unavailable_sources": [],
            "retry_count": 0,
        },
    )

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "feeds.toml", pipeline=Pipeline.MARKET_MAKING_HFT.value,
        persist=True, evaluate_reviewed=True, actor="scheduled-qualification",
    )

    assert result["reviewed_qualification_errors"] == []
    assert result["stages"]["qualification"] == "COMPLETED_REVIEWED_EVIDENCE_ONLY"
    assert result["stages"]["internal_submission"] == "DECISIONS_PERSISTED_FROM_REVIEWED_EVIDENCE"
    assert len(repo.saved_decisions) == 1
    assert repo.saved_decisions[0][2] == "bd-master-automated-analyst"
    assert repo.saved_decisions[0][1]["analyst_attribution"]["principal_type"] == "AUTOMATED_SERVICE"
    assert result["reviewed_qualification_results"][0]["decision_id"] == 88



def test_reviewed_qualification_flag_requires_boolean(monkeypatch, tmp_path):
    import pytest

    with pytest.raises(ValueError, match="evaluate_reviewed must be a boolean"):
        orchestration.run_cycle(
            FakeRepository(),
            config_path=tmp_path / "feeds.toml",
            evaluate_reviewed="yes",
        )



def test_cycle_researches_approved_review_required_company_without_new_rss_match(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_homepage)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", FakeAdapter)
    repo = FakeRepository()
    repo.extra_companies = [{
        "company_id": "co-new",
        "name": "New HFT Firm",
        "website": "https://newhft.example",
    }]
    repo.research_queue = [{
        "company_id": "co-new",
        "name": "New HFT Firm",
        "website": "https://newhft.example",
        "pipeline": Pipeline.MARKET_MAKING_HFT.value,
    }]

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "feeds.toml",
        pipeline=Pipeline.MARKET_MAKING_HFT.value,
    )

    assert result["totals"]["companies_queued_for_first_party_research"] == 1
    assert result["totals"]["companies_researched"] == 2
    assert any(
        item["company_id"] == "co-new"
        for item in result["first_party_verifications"]
    )
    assert result["safety"]["new_company_records_created"] == 0



def test_approved_company_cycle_fetches_pipeline_pages_and_persists_contact_candidates(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_homepage)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", FakeAdapter)
    monkeypatch.setattr(
        orchestration,
        "fetch_discovered_research_pages",
        lambda website, **kwargs: {
            "pages": {
                "market_activity": [{
                    "status": "FETCHED_UNREVIEWED",
                    "observation": {
                        "source_url": website + "/markets",
                        "page_title": "Market services",
                        "text": "New HFT Firm provides market making and liquidity services.",
                        "retrieved_at": "2026-12-23T10:00:00+00:00",
                        "structured_data": [],
                    },
                }],
                "decision_makers": [{
                    "status": "FETCHED_UNREVIEWED",
                    "observation": {
                        "source_url": website + "/team",
                        "page_title": "Leadership",
                        "text": "Leadership team",
                        "retrieved_at": "2026-12-23T10:00:00+00:00",
                        "structured_data": [
                            json.dumps({
                                "@context": "https://schema.org",
                                "@type": "Person",
                                "name": "Taylor Example",
                                "jobTitle": "Head of Markets",
                            })
                        ],
                    },
                }],
            }
        },
    )
    repo = FakeRepository()
    repo.extra_companies = [{
        "company_id": "co-new",
        "name": "New HFT Firm",
        "website": "https://newhft.example",
    }]
    repo.research_queue = [{
        "company_id": "co-new",
        "name": "New HFT Firm",
        "website": "https://newhft.example",
        "pipeline": Pipeline.MARKET_MAKING_HFT.value,
    }]

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "feeds.toml",
        pipeline=Pipeline.MARKET_MAKING_HFT.value, persist=True,
    )

    assert result["totals"]["specialized_first_party_pages_fetched"] == 2
    assert result["totals"]["public_decision_maker_candidates"] == 1
    assert result["totals"]["public_decision_maker_candidates_persisted"] == 1
    assert repo.saved_public_contacts[0][0] == "co-new"
    assert repo.saved_public_contacts[0][1]["candidates"][0]["full_name"] == "Taylor Example"



def test_specialized_page_error_does_not_block_later_decision_maker_page(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_homepage)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", FakeAdapter)
    original_hft_assessor = orchestration.assess_hft_first_party_observation

    def fail_only_market_activity_page(observation, **kwargs):
        if observation.get("purpose") == "market_activity":
            raise ValueError("invalid market page")
        return original_hft_assessor(observation, **kwargs)

    monkeypatch.setattr(
        orchestration, "assess_hft_first_party_observation",
        fail_only_market_activity_page,
    )
    monkeypatch.setattr(
        orchestration, "fetch_discovered_research_pages",
        lambda website, **kwargs: {
            "pages": {
                "market_activity": [{
                    "status": "FETCHED_UNREVIEWED",
                    "observation": {
                        "source_url": website + "/markets",
                        "page_title": "Market services",
                        "text": "Market making and liquidity provision.",
                        "retrieved_at": "2026-12-23T10:00:00+00:00",
                        "structured_data": [],
                    },
                }],
                "decision_makers": [{
                    "status": "FETCHED_UNREVIEWED",
                    "observation": {
                        "source_url": website + "/team",
                        "page_title": "Leadership",
                        "text": "Leadership team",
                        "retrieved_at": "2026-12-23T10:00:00+00:00",
                        "structured_data": [json.dumps({
                            "@type": "Person", "name": "Taylor Example",
                            "jobTitle": "Head of Markets",
                        })],
                    },
                }],
            },
        },
    )
    repo = FakeRepository()
    repo.extra_companies = [{
        "company_id": "co-new", "name": "New HFT Firm",
        "website": "https://newhft.example",
    }]
    repo.research_queue = [{
        "company_id": "co-new", "name": "New HFT Firm",
        "website": "https://newhft.example",
        "pipeline": Pipeline.MARKET_MAKING_HFT.value,
    }]

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "feeds.toml",
        pipeline=Pipeline.MARKET_MAKING_HFT.value, persist=True,
    )

    assert result["totals"]["specialized_first_party_pages_fetched"] == 2
    assert result["totals"]["public_decision_maker_candidates_persisted"] == 1
    assert any("invalid market page" in item for item in result["errors"])


def test_discovery_persistence_failure_isolated_between_pipelines(monkeypatch, tmp_path):
    class BothPipelineAdapter:
        def __init__(self, feeds):
            pass

        def discover(self, pipeline):
            return [{
                "signal_id": f"signal-{pipeline.value}",
                "pipeline": pipeline.value,
                "article_url": f"https://news.example.org/{pipeline.value}",
                "title": f"Signal for {pipeline.value}",
                "summary": "A source-attributed discovery signal.",
                "published_at": None,
                "observed_at": "2026-12-23T10:00:00+00:00",
            }]

    class PartiallyFailingRepository(FakeRepository):
        def __init__(self):
            super().__init__()
            self.persistence_attempts = []

        def list_unlinked_discovery_signals(self):
            return []

        def list_identity_match_companies(self):
            return []

        def save_signals(self, signals, actor):
            pipeline_name = signals[0]["pipeline"]
            self.persistence_attempts.append(pipeline_name)
            if pipeline_name == Pipeline.MARKET_MAKING_HFT.value:
                raise OSError("temporary database write failure")
            self.saved_signals.extend(signals)
            return len(signals)

    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", BothPipelineAdapter)
    repo = PartiallyFailingRepository()

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "feeds.toml", persist=True,
    )

    assert repo.persistence_attempts == [
        Pipeline.MARKET_MAKING_HFT.value,
        Pipeline.CRYPTO_PAYMENTS.value,
    ]
    assert result["totals"]["discovered"] == 2
    assert result["totals"]["newly_persisted"] == 1
    assert len(repo.saved_signals) == 1
    assert result["pipelines"][0]["errors"] == (
        "persistence: OSError: temporary database write failure",
    )
    assert result["pipelines"][1]["errors"] == ()
    assert result["stages"]["rss_discovery"] == "COMPLETED_WITH_ERRORS"
    assert any("temporary database write failure" in error for error in result["errors"])



def test_real_sqlite_cycle_evaluates_pipelines_independently_and_fails_closed(monkeypatch, tmp_path):
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", "test-only-secret-material-that-is-at-least-32-bytes-long")
    from bd_master.database.repository import SQLiteRepository
    from bd_master.models import Company

    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", lambda feeds: type(
        "EmptyAdapter", (), {"discover": lambda self, pipeline: []}
    )())

    database = tmp_path / "cycle-end-to-end.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Cross-pipeline Test Firm", "https://cross-pipeline.example")
    repo.save_company(company, actor="test-setup")
    _seed_reviewed_evidence(
        repo, company.company_id, Pipeline.MARKET_MAKING_HFT.value,
        "Reviewed source", "https://cross-pipeline.example/markets",
        "market_making_or_hft_activity", "Explicit market-making disclosure",
        datetime.now(timezone.utc), 0.95,
    )
    _seed_reviewed_evidence(
        repo, company.company_id, Pipeline.CRYPTO_PAYMENTS.value,
        "Reviewed source", "https://cross-pipeline.example/business",
        "operational_business", "Explicit operating business disclosure",
        datetime.now(timezone.utc), 0.95,
    )

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "empty-feeds.toml",
        persist=True, evaluate_reviewed=True, actor="acceptance-test",
    )

    decisions = result["reviewed_qualification_results"]
    by_pipeline = {item["pipeline"]: item for item in decisions}
    assert set(by_pipeline) == {
        Pipeline.MARKET_MAKING_HFT.value,
        Pipeline.CRYPTO_PAYMENTS.value,
    }
    assert by_pipeline[Pipeline.MARKET_MAKING_HFT.value]["status"] == "EXCLUDE"
    assert by_pipeline[Pipeline.CRYPTO_PAYMENTS.value]["status"] == "EXCLUDE"
    assert all(item["submission_eligible"] is False for item in decisions)
    assert by_pipeline[Pipeline.MARKET_MAKING_HFT.value]["reviewed_evidence_count"] == 1
    assert by_pipeline[Pipeline.CRYPTO_PAYMENTS.value]["reviewed_evidence_count"] == 1
    assert repo.list_submissions() == []
    assert result["safety"]["qualification_decisions_persisted"] is True
    with repo._connect() as connection:
        stored_count = connection.execute(
            "SELECT COUNT(*) FROM qualification_decisions WHERE company_id=?",
            (company.company_id,),
        ).fetchone()[0]
    assert stored_count == 2



def test_real_sqlite_cycle_submits_only_complete_reviewed_opportunities(monkeypatch, tmp_path):
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", "test-only-secret-material-that-is-at-least-32-bytes-long")
    from datetime import datetime, timezone
    from bd_master.database.repository import SQLiteRepository
    from bd_master.discovery.signals import DiscoverySignal
    from bd_master.models import Company

    observed_at = datetime.now(timezone.utc)
    discovery_signals = {
        Pipeline.MARKET_MAKING_HFT: DiscoverySignal(
            pipeline=Pipeline.MARKET_MAKING_HFT,
            source_name="Acceptance test HFT publisher",
            feed_url="https://news.example.org/hft-rss",
            article_url="https://news.example.org/hft-story",
            title="Dual Pipeline Acceptance Firm announces market-making expansion",
            summary="Dual Pipeline Acceptance Firm expands professional liquidity services.",
            publisher="news.example.org", published_at=None,
            matched_terms=("market making",), observed_at=observed_at,
        ),
        Pipeline.CRYPTO_PAYMENTS: DiscoverySignal(
            pipeline=Pipeline.CRYPTO_PAYMENTS,
            source_name="Acceptance test payments publisher",
            feed_url="https://news.example.org/payments-rss",
            article_url="https://news.example.org/payments-story",
            title="Dual Pipeline Acceptance Firm expands stablecoin payments",
            summary="Dual Pipeline Acceptance Firm expands merchant payment infrastructure.",
            publisher="news.example.org", published_at=None,
            matched_terms=("stablecoin payments",), observed_at=observed_at,
        ),
    }

    class AcceptanceAdapter:
        def __init__(self, feeds):
            pass

        def discover(self, selected_pipeline):
            return [discovery_signals[selected_pipeline]]

    def first_party_page(official_website, page_url, purpose):
        return {
            "purpose": purpose,
            "source_url": page_url,
            "page_title": "Dual Pipeline Acceptance Firm",
            "text": (
                "Dual Pipeline Acceptance Firm operates professional market making, "
                "institutional liquidity and stablecoin merchant payment infrastructure."
            ),
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "published_at": None,
            "structured_data": [],
        }

    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", AcceptanceAdapter)
    monkeypatch.setattr(orchestration, "inspect_first_party_page", first_party_page)
    monkeypatch.setattr(
        orchestration, "fetch_discovered_research_pages",
        lambda *args, **kwargs: {"pages": {}, "errors": []},
    )

    repo = SQLiteRepository(tmp_path / "qualified-cycle.sqlite3")
    company = Company("Dual Pipeline Acceptance Firm", "https://dual-pipeline.example")
    repo.save_company(company, actor="test-setup")
    evidence_by_pipeline = {
        Pipeline.MARKET_MAKING_HFT.value: {
            "company_identity_and_first_party_presence": "identity",
            "market_making_or_hft_activity": "markets",
            "institutional_or_professional_presence": "professional",
            "commercial_capacity": "capacity",
            "external_buying_mandate": "procurement",
            "company_exchange_account_control": "https://exchange-registry.test/account",
            "verified_company_trading_activity": "https://regulator.test/trading",
        },
        Pipeline.CRYPTO_PAYMENTS.value: {
            "company_identity_and_first_party_presence": "identity",
            "operational_business": "operations",
            "payment_platform_or_checkout_activity": "payment-intent",
            "business_customer_or_merchant_focus": "merchants",
            "verified_payment_activity": "https://payments-registry.test/activity",
            "commercial_capacity": "capacity",
            "external_buying_mandate": "procurement",
        },
    }
    for pipeline_name, claims in evidence_by_pipeline.items():
        for claim, path_part in claims.items():
            source_url = (path_part if path_part.startswith("https://")
                          else f"https://dual-pipeline.example/{path_part}/{pipeline_name}")
            _seed_reviewed_evidence(
                repo, company.company_id, pipeline_name, "Reviewed acceptance source",
                source_url, claim, f"Reviewed first-party evidence for {claim}.",
                observed_at, 0.95,
            )

    metric_sources = {
        Pipeline.MARKET_MAKING_HFT.value: {
            "liquidity_and_trading_activity": ("market_making_or_hft_activity", "markets"),
            "market_quality_need": ("market_making_or_hft_activity", "markets"),
            "professional_maturity": ("institutional_or_professional_presence", "professional"),
        },
        Pipeline.CRYPTO_PAYMENTS.value: {
            "operational_maturity": ("operational_business", "operations"),
            "payment_activity": ("verified_payment_activity", "https://payments-registry.test/activity"),
            "expansion_and_adoption": ("business_customer_or_merchant_focus", "merchants"),
        },
    }
    for pipeline_name, metrics in metric_sources.items():
        for metric_name, (_, path_part) in metrics.items():
            _seed_reviewed_metric(
                repo, company.company_id, pipeline_name, metric_name, 80,
                (path_part if path_part.startswith("https://")
                 else f"https://dual-pipeline.example/{path_part}/{pipeline_name}"),
                observed_at, "Explicit reviewed 0-100 acceptance-test rubric.",
            )

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "empty-feeds.toml",
        persist=True, evaluate_reviewed=True, actor="acceptance-test",
    )

    decisions = {
        item["pipeline"]: item for item in result["reviewed_qualification_results"]
    }
    assert set(decisions) == {
        Pipeline.MARKET_MAKING_HFT.value,
        Pipeline.CRYPTO_PAYMENTS.value,
    }
    assert all(item["status"] == "QUALIFIED_HIGH" for item in decisions.values())
    assert all(item["submission_eligible"] is True for item in decisions.values())
    assert all(item["analyst_attribution"]["principal"] == "bd-master-automated-analyst" for item in decisions.values())
    assert all(item["missing_hard_checks"] == [] for item in decisions.values())
    assert all(len(item["fresh_metric_names"]) >= 3 for item in decisions.values())
    assert all(item["automated_metric_names"] for item in decisions.values())
    submissions = repo.list_submissions()
    assert len(submissions) == 2
    assert {item["pipeline"] for item in submissions} == set(decisions)
    assert all(item["company_id"] == company.company_id for item in submissions)
    assert result["totals"]["discovered"] == 2
    assert result["totals"]["identity_match_candidates"] == 2
    assert result["totals"]["companies_researched"] == 1
    assert len(repo.list_identity_match_candidates()) == 2
    assert {item["pipeline"] for item in repo.list_identity_match_candidates()} == {
        Pipeline.MARKET_MAKING_HFT.value, Pipeline.CRYPTO_PAYMENTS.value,
    }

    # Replaying the same discovery/evaluation cycle must not duplicate accepted work.
    second_result = orchestration.run_cycle(
        repo, config_path=tmp_path / "empty-feeds.toml",
        persist=True, evaluate_reviewed=True, actor="acceptance-test",
    )
    assert len(repo.list_submissions()) == 2
    assert len(repo.list_identity_match_candidates()) == 2
    assert {
        item["pipeline"] for item in second_result["reviewed_qualification_results"]
    } == {Pipeline.MARKET_MAKING_HFT.value, Pipeline.CRYPTO_PAYMENTS.value}


class HFTExternalRepository(FakeRepository):
    def __init__(self):
        super().__init__()
        self.saved_hft_external = []

    def list_unlinked_discovery_signals(self):
        signals = super().list_unlinked_discovery_signals()
        for item in signals:
            item["published_at"] = "2026-12-23T09:00:00+00:00"
        return signals

    def list_hft_external_corroboration(self, company_id):
        return []

    def save_hft_external_corroboration(self, company_id, candidate, actor):
        self.saved_hft_external.append((company_id, candidate, actor))
        return len(self.saved_hft_external)


def _fake_hft_external_article(official_website, page_url, purpose):
    if page_url == "https://news.example.org/story":
        return {
            "purpose": purpose,
            "source_url": page_url,
            "page_title": "Example Market Makers expands market making",
            "text": "Example Market Makers provides liquidity and market making to venues.",
            "retrieved_at": "2026-12-23T10:00:00+00:00",
            "published_at": "2026-12-23T09:00:00+00:00",
        }
    return _fake_homepage(official_website, page_url, purpose)


def test_hft_external_article_candidates_are_generated_in_dry_run(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_hft_external_article)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", FakeAdapter)
    repo = HFTExternalRepository()

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "feeds.toml", pipeline="market_making_hft",
    )

    assert result["totals"]["hft_external_corroboration_candidates"] == 1
    assert result["totals"]["hft_external_corroboration_persisted"] == 0
    assert result["stages"]["hft_external_article_corroboration"] == "COMPLETED"
    assert repo.saved_hft_external == []
    assert result["safety"]["external_corroboration_candidates_are_qualification_evidence"] is False
    assert result["stages"]["qualification"] == "SKIPPED_REQUIRES_EXPLICIT_EVALUATE_REVIEWED_FLAG"


def test_hft_external_article_candidates_persist_only_with_explicit_opt_in(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_hft_external_article)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", FakeAdapter)
    repo = HFTExternalRepository()

    result = orchestration.run_cycle(
        repo, config_path=tmp_path / "feeds.toml",
        pipeline="market_making_hft", persist=True, actor="test-runner",
    )

    assert result["totals"]["hft_external_corroboration_candidates"] == 1
    assert result["totals"]["hft_external_corroboration_persisted"] == 1
    assert result["stages"]["hft_external_article_corroboration"] == "COMPLETED"
    assert len(repo.saved_hft_external) == 1
    assert repo.saved_hft_external[0][1]["qualification_usable"] is False
    assert repo.saved_hft_external[0][2] == "test-runner"
    assert result["safety"]["external_corroboration_candidates_are_qualification_evidence"] is False
    assert result["stages"]["qualification"] == "SKIPPED_REQUIRES_EXPLICIT_EVALUATE_REVIEWED_FLAG"


class RecordingCommercialAdapter:
    name = "recording-test-provider"

    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def fetch_company_observations(self, company, pipeline):
        self.calls.append((company["company_id"], pipeline.value))
        if self.fail:
            raise RuntimeError("provider temporarily unavailable")
        return []


def test_cycle_invokes_commercial_adapters_with_bounded_company_scope(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_homepage)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", FakeAdapter)

    class BoundedRepository(FakeRepository):
        def list_identity_match_companies(self):
            return [
                {"company_id": "co-1", "name": "One", "website": "https://one.example"},
                {"company_id": "co-2", "name": "Two", "website": "https://two.example"},
                {"company_id": "co-3", "name": "Three", "website": "https://three.example"},
            ]

    adapter = RecordingCommercialAdapter()
    result = orchestration.run_cycle(
        BoundedRepository(), config_path=tmp_path / "feeds.toml",
        pipeline=Pipeline.MARKET_MAKING_HFT.value,
        commercial_adapters=(adapter,), max_research_companies=2,
    )

    assert adapter.calls == [("co-1", Pipeline.MARKET_MAKING_HFT.value),
                             ("co-2", Pipeline.MARKET_MAKING_HFT.value)]
    assert result["commercial_research"]["attempted_provider_calls"] == 2
    assert result["commercial_research"]["qualification_usable"] is False
    assert result["commercial_research"]["persisted"] is False
    assert result["safety"]["commercial_research_observations_qualification_usable"] is False
    assert result["safety"]["commercial_research_persisted"] is False


def test_cycle_reports_commercial_provider_failure_without_qualifying(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "inspect_first_party_page", _fake_homepage)
    monkeypatch.setattr(orchestration, "load_feeds", lambda path: ())
    monkeypatch.setattr(orchestration, "RSSDiscoveryAdapter", FakeAdapter)

    class OneCompanyRepository(FakeRepository):
        def list_identity_match_companies(self):
            return [{"company_id": "co-1", "name": "One",
                     "website": "https://one.example"}]

    adapter = RecordingCommercialAdapter(fail=True)
    result = orchestration.run_cycle(
        OneCompanyRepository(), config_path=tmp_path / "feeds.toml",
        pipeline=Pipeline.MARKET_MAKING_HFT.value,
        commercial_adapters=(adapter,), max_research_companies=1,
    )

    assert result["commercial_research"]["status"] == "COMPLETED_WITH_ERRORS"
    assert result["commercial_research"]["errors"][0]["status"] == "UNAVAILABLE"
    assert result["stages"]["company_specific_commercial_research"] == "COMPLETED_WITH_ERRORS"
    assert result["commercial_research"]["observation_count"] == 0
    assert result["safety"]["commercial_research_observations_qualification_usable"] is False
