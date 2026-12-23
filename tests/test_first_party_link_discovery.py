from email.message import Message
from io import BytesIO
from unittest.mock import patch

import pytest

from bd_master.research.first_party import discover_first_party_research_links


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
