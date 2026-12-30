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
            "text": "Example DAO invites external market makers to submit proposals for its token markets.",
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
    assert candidate["procurement_status"] == "OPEN_RFP"
    assert candidate["buying_intent_class"] == "ACTIVE_PROCUREMENT"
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


def test_closed_and_cancelled_procurement_are_not_reported_as_open(monkeypatch):
    provider = SearchProvider([
        {"title": "RFP closed", "url": "https://forum.example.org/t/closed", "snippet": "RFP closed."},
        {"title": "Tender cancelled", "url": "https://forum.example.org/t/cancelled", "snippet": "Tender cancelled."},
    ])
    def inspect(_official, url, _purpose):
        text = (
            "Example DAO market maker RFP closed and submissions are closed."
            if "closed" in url else
            "Example DAO market maker tender was cancelled."
        )
        return {
            "source_url": url, "page_title": "Procurement update", "text": text,
            "retrieved_at": "2026-12-30T12:00:00+00:00",
            "published_at": "2026-12-29T12:00:00+00:00",
        }
    monkeypatch.setattr(
        "bd_master.research.procurement_discovery.inspect_first_party_page", inspect
    )
    report = discover_procurement_candidates(
        company_id="company-1", company_name="Example DAO",
        official_website="https://example.org", opportunity_type="market_making",
        trusted_source_domains=("forum.example.org",), provider=provider,
    )
    statuses = {item["procurement_status"] for item in report["candidates"]}
    assert statuses == {"PROCUREMENT_CLOSED", "PROCUREMENT_CANCELLED"}
    assert all(item["buying_intent_class"] == "HISTORICAL_NEED"
               for item in report["candidates"])


def test_old_open_rfp_is_marked_historical(monkeypatch):
    provider = SearchProvider([
        {"title": "Market maker RFP", "url": "https://forum.example.org/t/old", "snippet": "RFP"},
    ])
    monkeypatch.setattr(
        "bd_master.research.procurement_discovery.inspect_first_party_page",
        lambda *_: {
            "source_url": "https://forum.example.org/t/old",
            "page_title": "Market maker RFP",
            "text": "Example DAO market maker RFP invites external providers to submit proposals.",
            "retrieved_at": "2026-12-30T12:00:00+00:00",
            "published_at": "2026-01-01T12:00:00+00:00",
        },
    )
    report = discover_procurement_candidates(
        company_id="company-1", company_name="Example DAO",
        official_website="https://example.org", opportunity_type="market_making",
        trusted_source_domains=("forum.example.org",), provider=provider,
    )
    assert report["candidates"][0]["procurement_status"] == "HISTORICAL"
    assert report["candidates"][0]["buying_intent_class"] == "HISTORICAL_NEED"


def test_allowlisted_forum_does_not_attribute_other_projects_procurement_to_company(monkeypatch):
    provider = SearchProvider([
        {"title": "Market maker RFP", "url": "https://forum.example.org/t/42",
         "snippet": "Example DAO market maker RFP"},
    ])
    monkeypatch.setattr(
        "bd_master.research.procurement_discovery.inspect_first_party_page",
        lambda *_: {
            "source_url": "https://forum.example.org/t/42",
            "page_title": "Market maker RFP",
            "text": "Another DAO invites external market makers to submit proposals for its token markets.",
            "retrieved_at": "2026-12-30T12:00:00+00:00",
            "published_at": "2026-12-28T10:00:00+00:00",
        },
    )
    report = discover_procurement_candidates(
        company_id="company-1", company_name="Example DAO",
        official_website="https://example.org", opportunity_type="market_making",
        trusted_source_domains=("forum.example.org",), provider=provider,
    )
    assert report["candidate_count"] == 1
    candidate = report["candidates"][0]
    assert candidate["source_attribution_verified"] is False
    assert candidate["buyer_entity"] is None
    assert candidate["buying_intent_class"] == "UNKNOWN"
    assert candidate["hard_gate_satisfied"] is False


def test_canonical_cex_dex_opportunity_maps_to_liquidity_service(monkeypatch):
    provider = SearchProvider([
        {"title": "Liquidity manager procurement", "url": "https://example.org/procurement",
         "snippet": "Example Fintech seeks an external liquidity manager."},
    ])
    monkeypatch.setattr(
        "bd_master.research.procurement_discovery.inspect_first_party_page",
        lambda _official, url, _purpose: {
            "source_url": url,
            "page_title": "Liquidity manager procurement",
            "text": "Example Fintech seeks an external liquidity manager for its new CEX trading pairs.",
            "retrieved_at": "2026-12-30T12:00:00+00:00",
            "published_at": "2026-12-29T12:00:00+00:00",
        },
    )
    report = discover_procurement_candidates(
        company_id="company-1", company_name="Example Fintech",
        official_website="https://example.org", opportunity_type="cex_dex_liquidity",
        provider=provider,
    )
    assert report["opportunity_type"] == "cex_dex_liquidity"
    assert report["service_id"] == "cex-dex-liquidity-management"
    assert report["candidate_count"] == 1


def test_canonical_crypto_payments_opportunity_maps_to_payment_service(monkeypatch):
    provider = SearchProvider([
        {"title": "Stablecoin payment provider RFP", "url": "https://example.org/payments-rfp",
         "snippet": "Example Fintech seeks an external payment processor."},
    ])
    monkeypatch.setattr(
        "bd_master.research.procurement_discovery.inspect_first_party_page",
        lambda _official, url, _purpose: {
            "source_url": url,
            "page_title": "Stablecoin payment provider RFP",
            "text": "Example Fintech seeks an external payment processor for stablecoin settlement.",
            "retrieved_at": "2026-12-30T12:00:00+00:00",
            "published_at": "2026-12-29T12:00:00+00:00",
        },
    )
    report = discover_procurement_candidates(
        company_id="company-1", company_name="Example Fintech",
        official_website="https://example.org",
        opportunity_type="crypto_payments_integration", provider=provider,
    )
    assert report["opportunity_type"] == "crypto_payments_integration"
    assert report["service_id"] == "crypto-payment-infrastructure"
    assert report["candidate_count"] == 1


def test_explicit_budget_and_deadline_are_extracted_from_fetched_evidence(monkeypatch):
    provider = SearchProvider([{"title": "Market maker RFP", "url": "https://example.org/rfp", "snippet": "ignored"}])
    monkeypatch.setattr(
        "bd_master.research.procurement_discovery.inspect_first_party_page",
        lambda *_: {
            "source_url": "https://example.org/rfp",
            "page_title": "Market maker RFP",
            "text": "Example DAO invites external market makers to submit proposals. The submission deadline is January 15, 2027. The approved budget is up to $1.5m and 480,000 USDC for expenses.",
            "retrieved_at": "2026-12-30T12:00:00+00:00",
            "published_at": "2026-12-28T10:00:00+00:00",
        },
    )
    report = discover_procurement_candidates(
        company_id="company-1", company_name="Example DAO",
        official_website="https://example.org", opportunity_type="market_making", provider=provider,
    )
    candidate = report["candidates"][0]
    assert candidate["submission_deadline"] == "2027-01-15"
    assert candidate["budget_amount"] == "1.5m"
    assert candidate["budget_currency"] == "$"
    assert candidate["budget_status"] == "EXPLICIT_AMOUNT"
    assert candidate["review_status"] == "UNREVIEWED"
    assert candidate["qualification_effect"] == "NONE"


def test_explicit_no_fixed_budget_is_not_misreported_as_zero(monkeypatch):
    from bd_master.research.procurement_discovery import _extract_budget, _extract_deadline
    budget = _extract_budget("There is no fixed budget for this proposal.")
    assert budget == {"budget_amount": None, "budget_currency": None, "budget_status": "NO_FIXED_BUDGET"}
    assert _extract_deadline("Applicants are encouraged to submit within two weeks.") is None
    assert _extract_deadline("Submission deadline: 2027-02-03.") == "2027-02-03"
