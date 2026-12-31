from email.message import Message
from io import BytesIO
from unittest.mock import patch

import pytest

from bd_master.research.first_party import discover_first_party_research_links, fetch_discovered_research_pages


class FakeResponse:
    def __init__(self, body, url="https://issuer.example/"):
        self.body = body
        self.url = url
        self.headers = Message()
        self.headers["Content-Type"] = "text/html; charset=utf-8"

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def geturl(self):
        return self.url

    def read(self, limit):
        return self.body[:limit]


class FakeOpener:
    def __init__(self, response):
        self.response = response

    def open(self, request, timeout):
        return self.response


def discover(html, max_candidates=30):
    response = FakeResponse(html.encode())
    with patch("bd_master.research.first_party.socket.getaddrinfo", return_value=[
        (2, 1, 6, "", ("93.184.216.34", 443))
    ]), patch("bd_master.research.first_party.build_opener", return_value=FakeOpener(response)):
        return discover_first_party_research_links("https://issuer.example/", max_candidates=max_candidates)


def test_discovery_returns_only_relevant_same_site_html_candidates():
    result = discover("""
      <a href="/assets">Supported assets and token contract addresses</a>
      <a href="/transparency/reserves">Monthly reserve attestation report</a>
      <a href="/legal/redemption">Redemption terms</a>
      <a href="https://other.example/assets">External supported assets</a>
      <a href="/docs/reserves.pdf">Reserve report</a>
      <a href="javascript:alert(1)">token assets</a>
      <a href="/about">About our company</a>
    """)
    assert result["pages_crawled"] == 1
    assert result["candidate_count"] == 3
    assert result["candidate_urls"]["issuer_asset_registry"][0]["url"] == "https://issuer.example/assets"
    assert result["candidate_urls"]["reserve_transparency"][0]["url"] == "https://issuer.example/transparency/reserves"
    assert result["candidate_urls"]["redemption"][0]["url"] == "https://issuer.example/legal/redemption"
    assert result["qualification_effect"] == "NONE"


def test_duplicate_links_are_deduplicated_and_fragment_removed():
    result = discover('<a href="/assets#tokens">Token asset registry</a><a href="/assets">Token assets</a>')
    assert result["candidate_count"] == 1
    assert result["candidate_urls"]["issuer_asset_registry"][0]["url"] == "https://issuer.example/assets"


def test_discovery_limits_candidates_and_rejects_bad_limit():
    html = "".join(f'<a href="/assets/{i}">Token assets</a>' for i in range(10))
    result = discover(html, max_candidates=2)
    assert len(result["candidate_urls"]["issuer_asset_registry"]) == 2
    with pytest.raises(ValueError, match="max_candidates"):
        discover("<html></html>", max_candidates=0)


def test_discovery_rejects_nonstandard_port_and_private_host():
    with pytest.raises(ValueError, match="standard HTTPS port"):
        discover_first_party_research_links("https://issuer.example:8443/")
    with patch("bd_master.research.first_party.socket.getaddrinfo", return_value=[
        (2, 1, 6, "", ("10.0.0.1", 443))
    ]):
        with pytest.raises(ValueError, match="non-public"):
            discover_first_party_research_links("https://issuer.example/")



def test_discovery_finds_same_site_decision_maker_pages_without_fetching_them():
    result = discover("""
      <a href="/about/leadership">Executive leadership</a>
      <a href="/company/team">Meet our team</a>
      <a href="https://profiles.example/team">External team directory</a>
    """)

    candidates = result["candidate_urls"]["decision_makers"]
    assert len(candidates) == 2
    assert {item["url"] for item in candidates} == {
        "https://issuer.example/about/leadership",
        "https://issuer.example/company/team",
    }
    assert all(item["status"] == "UNFETCHED_CANDIDATE" for item in candidates)
    assert result["pages_crawled"] == 1
    assert result["qualification_effect"] == "NONE"



def test_discovery_finds_hft_and_payment_product_pages_as_distinct_categories():
    result = discover("""
      <a href="/markets/liquidity">Market making and liquidity services</a>
      <a href="/products/payment-api">Merchant payment API infrastructure</a>
      <a href="/team">Executive team</a>
    """)

    assert result["candidate_urls"]["market_activity"][0]["url"] == "https://issuer.example/markets/liquidity"
    assert result["candidate_urls"]["payment_infrastructure"][0]["url"] == "https://issuer.example/products/payment-api"
    assert result["candidate_urls"]["decision_makers"][0]["url"] == "https://issuer.example/team"
    assert all(
        item["status"] == "UNFETCHED_CANDIDATE"
        for category in ("market_activity", "payment_infrastructure", "decision_makers")
        for item in result["candidate_urls"][category]
    )



def test_fetcher_allows_three_decision_maker_pages_without_expanding_other_budgets(monkeypatch):
    from bd_master.research import first_party

    candidate_urls = {
        "decision_makers": [
            {"url": f"https://issuer.example/team/{i}", "link_text": "Leadership team",
             "match_score": 2, "status": "UNFETCHED_CANDIDATE"}
            for i in range(3)
        ],
        "market_activity": [
            {"url": f"https://issuer.example/markets/{i}", "link_text": "Market making",
             "match_score": 2, "status": "UNFETCHED_CANDIDATE"}
            for i in range(3)
        ],
    }
    monkeypatch.setattr(
        first_party, "discover_first_party_research_links",
        lambda *args, **kwargs: {"candidate_urls": candidate_urls},
    )
    fetched = []

    def fake_inspect(website, url, purpose):
        fetched.append((url, purpose))
        return {
            "source_url": url, "page_title": purpose, "text": "",
            "structured_data": [], "retrieved_at": "2026-12-25T10:00:00+00:00",
        }

    monkeypatch.setattr(first_party, "inspect_first_party_page", fake_inspect)
    result = fetch_discovered_research_pages(
        "https://issuer.example",
        max_per_category=1,
        include_categories=["decision_makers", "market_activity"],
        category_limits={"decision_makers": 3},
    )

    assert len(result["pages"]["decision_makers"]) == 3
    assert len(result["pages"]["market_activity"]) == 1
    assert len(fetched) == 4
    assert result["qualification_effect"] == "NONE"


def test_fetcher_rejects_invalid_category_limits(monkeypatch):
    from bd_master.research import first_party

    monkeypatch.setattr(
        first_party, "discover_first_party_research_links",
        lambda *args, **kwargs: {"candidate_urls": {"decision_makers": []}},
    )
    with pytest.raises(ValueError, match="category_limits"):
        fetch_discovered_research_pages(
            "https://issuer.example", category_limits={"decision_makers": 4}
        )


def test_discovery_finds_procurement_and_external_provider_pages():
    result = discover("""
      <a href="/procurement/rfp">Request for Proposal and vendor selection</a>
      <a href="/partnerships/liquidity">External market-making and liquidity partners</a>
      <a href="/integrations/stablecoin">Stablecoin payment integration partners</a>
    """)
    candidates = result["candidate_urls"]["buying_mandates"]
    assert len(candidates) == 3
    assert {item["url"] for item in candidates} == {
        "https://issuer.example/procurement/rfp",
        "https://issuer.example/partnerships/liquidity",
        "https://issuer.example/integrations/stablecoin",
    }


def test_fetcher_accepts_buyer_mandate_page_category(monkeypatch):
    from bd_master.research import first_party

    monkeypatch.setattr(
        first_party, "discover_first_party_research_links",
        lambda *args, **kwargs: {
            "candidate_urls": {
                "buying_mandates": [{
                    "url": "https://issuer.example/procurement/rfp",
                    "link_text": "Request for Proposal", "match_score": 2,
                    "status": "UNFETCHED_CANDIDATE",
                }],
            },
        },
    )
    observed = []
    monkeypatch.setattr(
        first_party, "inspect_first_party_page",
        lambda website, url, purpose: observed.append((url, purpose)) or {
            "source_url": url, "page_title": "RFP", "text": "External provider request",
            "structured_data": [], "retrieved_at": "2026-12-30T10:00:00+00:00",
        },
    )
    result = fetch_discovered_research_pages(
        "https://issuer.example", include_categories=["buying_mandates"],
    )
    assert observed == [("https://issuer.example/procurement/rfp", "buying_mandates")]
    assert result["candidate_pages_fetched"] == 1
