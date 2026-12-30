from unittest.mock import Mock

from bd_master.research.procurement_discovery import discover_procurement_candidates


class SearchProvider:
    def __init__(self, results):
        self.results = results
        self.queries = []

    def search(self, query, limit=10):
        self.queries.append(query)
        return self.results


def test_procurement_search_inspects_only_allowlisted_https_source(monkeypatch):
    provider = SearchProvider([
        {"title": "Market maker RFP", "url": "https://untrusted.example/rfp",
         "snippet": "Seeking external market makers."},
        {"title": "Market maker RFP", "url": "https://forum.example.org/t/42",
         "snippet": "Seeking external market makers."},
    ])
    fetched = []

    def inspect(official_website, page_url, purpose):
        fetched.append((official_website, page_url, purpose))
        return {
            "source_url": page_url,
            "page_title": "Call for market-making proposals",
            "text": "The DAO invites external market makers to submit proposals for its token markets.",
            "retrieved_at": "2026-12-30T12:00:00+00:00",
            "published_at": "2026-12-28T10:00:00+00:00",
        }

    monkeypatch.setattr(
        "bd_master.research.procurement_discovery.inspect_first_party_page", inspect
    )
    report = discover_procurement_candidates(
        company_id="company-1",
        company_name="Example DAO",
        official_website="https://example.org",
        opportunity_type="market_making",
        trusted_source_domains=("forum.example.org",),
        provider=provider,
    )
    assert report["pages_inspected"] == 1
    assert report["skipped_untrusted_results"] == 1
    assert fetched == [("https://forum.example.org", "https://forum.example.org/t/42", "company")]
    candidate = report["candidates"][0]
    assert candidate["procurement_status"] == "EXPLICIT_EXTERNAL_PARTNER_SEARCH"
    assert candidate["buying_intent_class"] == "EXPLICIT_NEED"
    assert candidate["source_attribution_verified"] is True
    assert candidate["buyer_entity"] == "Example DAO"
    assert candidate["review_status"] == "UNREVIEWED"
    assert candidate["qualification_effect"] == "NONE"
    assert candidate["hard_gate_satisfied"] is False


def test_search_snippet_alone_never_creates_procurement_candidate(monkeypatch):
    provider = SearchProvider([
        {"title": "Market making services", "url": "https://forum.example.org/t/42",
         "snippet": "The project is seeking external market makers."},
    ])
    monkeypatch.setattr(
        "bd_master.research.procurement_discovery.inspect_first_party_page",
        lambda *args: {
            "source_url": "https://forum.example.org/t/42",
            "page_title": "Market making",
            "text": "A general overview of digital asset markets with no external provider request.",
            "retrieved_at": "2026-12-30T12:00:00+00:00",
            "published_at": None,
        },
    )
    report = discover_procurement_candidates(
        company_id="company-1",
        company_name="Example DAO",
        official_website="https://example.org",
        opportunity_type="market_making",
        trusted_source_domains=("forum.example.org",),
        provider=provider,
    )
    assert report["candidate_count"] == 0


def test_procurement_research_rejects_unknown_opportunity_and_unbounded_limits():
    import pytest

    common = dict(
        company_id="company-1", company_name="Example DAO",
        official_website="https://example.org",
    )
    with pytest.raises(ValueError, match="opportunity"):
        discover_procurement_candidates(**common, opportunity_type="not-a-service")
    with pytest.raises(ValueError, match="limits"):
        discover_procurement_candidates(**common, opportunity_type="hft", max_pages=50)
