from bd_master.models import Pipeline
from bd_master import orchestration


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
        }]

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

    def list_submissions(self, pipeline=None):
        return []


def _fake_homepage(official_website, page_url, purpose):
    return {
        "purpose": purpose,
        "source_url": official_website,
        "page_title": "Company",
        "text": "Example Market Makers provides market making and liquidity provision services.",
        "retrieved_at": "2026-12-23T10:00:00+00:00",
    }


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
    assert result["safety"]["new_company_records_created"] == 0
    assert result["stages"]["qualification"].startswith("NOT_RUN")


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
    assert repo.saved_hft[0][1]["qualification_usable"] is False
    assert result["totals"]["companies_researched"] == 1
    assert result["safety"]["signals_linked_or_promoted"] == 0
    assert result["stages"]["qualification"].startswith("NOT_RUN")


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
