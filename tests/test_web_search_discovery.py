from bd_master.discovery.web_search import (
    DuckDuckGoSearchProvider,
    LITE_ENDPOINT,
    HTML_ENDPOINT,
    WebSearchUnavailable,
    _parse_results,
    discover_web_signals,
)
from bd_master.models import Pipeline
import pytest
from urllib.error import HTTPError


def test_html_search_parser_extracts_title_snippet_and_unwraps_destination():
    payload = """
    <div class="result">
      <div class="result__body">
        <h2><a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fabout">
          Acme <b>Markets</b>
        </a></h2>
        <a class="result__snippet">Institutional market making services.</a>
      </div>
    </div>
    """
    rows = _parse_results(payload, HTML_ENDPOINT, "DuckDuckGo HTML")
    assert rows == [{
        "title": "Acme Markets",
        "url": "https://example.com/about",
        "snippet": "Institutional market making services.",
        "source": "DuckDuckGo HTML",
    }]


def test_lite_search_parser_supports_result_link_without_container():
    payload = '<a class="result-link" href="https://payments.example/">Payments Platform</a>'
    rows = _parse_results(payload, LITE_ENDPOINT, "DuckDuckGo Lite")
    assert rows[0]["url"] == "https://payments.example/"
    assert rows[0]["title"] == "Payments Platform"


def test_search_rejects_http_credentials_and_nonstandard_ports():
    payload = """
    <div class="result"><a class="result__a" href="http://plain.example">HTTP</a></div>
    <div class="result"><a class="result__a" href="https://user:pass@private.example/">Creds</a></div>
    <div class="result"><a class="result__a" href="https://example.com:8443/">Port</a></div>
    """
    assert _parse_results(payload, HTML_ENDPOINT, "DuckDuckGo HTML") == []


def test_provider_uses_lite_fallback_when_html_returns_no_results():
    calls = []

    def fetch(endpoint, query):
        calls.append((endpoint, query))
        if endpoint == HTML_ENDPOINT:
            return "<html><body>No results</body></html>"
        return '<a class="result-link" href="https://acme.example/">Acme</a>'

    provider = DuckDuckGoSearchProvider(fetch_html=fetch)
    rows = provider.search("crypto market maker", limit=5)
    assert [item[0] for item in calls] == [HTML_ENDPOINT, LITE_ENDPOINT]
    assert rows[0]["source"] == "DuckDuckGo Lite"


def test_provider_validates_query_and_limit():
    provider = DuckDuckGoSearchProvider(fetch_html=lambda *_: "<html/>")
    with pytest.raises(ValueError):
        provider.search(" ")
    with pytest.raises(ValueError):
        provider.search("query", limit=0)


def test_provider_reports_both_free_endpoints_unavailable():
    def fail(*_):
        raise OSError("network unavailable")

    with pytest.raises(WebSearchUnavailable):
        DuckDuckGoSearchProvider(fetch_html=fail).search("stablecoin payments")


def test_provider_rejects_challenge_or_unrecognized_html_instead_of_calling_it_empty():
    def challenge(*_):
        return "<html><body>Automated requests detected. Complete captcha.</body></html>"

    with pytest.raises(WebSearchUnavailable, match="anti-automation challenge"):
        DuckDuckGoSearchProvider(fetch_html=challenge).search("crypto market maker")


def test_provider_accepts_a_recognized_empty_results_page():
    def empty(*_):
        return "<html><body><div class='no-results'>No results found</div></body></html>"

    assert DuckDuckGoSearchProvider(fetch_html=empty).search("crypto market maker") == []


def test_discovery_deduplicates_results_and_assigns_service_pipeline():
    class Provider:
        def __init__(self):
            self.calls = []

        def search(self, query, limit):
            self.calls.append((query, limit))
            return [{
                "title": "Acme seeks market making partner",
                "url": "https://acme.example/",
                "snippet": "Crypto market making and liquidity provider partnership.",
                "source": "DuckDuckGo HTML",
            }]

    provider = Provider()
    report = discover_web_signals(
        pipeline=Pipeline.MARKET_MAKING_HFT,
        max_results_per_query=5,
        max_queries=2,
        provider=provider,
        sleeper=lambda _: None,
    )
    assert report.query_count == 2
    assert len(provider.calls) == 2
    assert len(report.signals) == 1
    signal = report.signals[0]
    assert signal.pipeline is Pipeline.MARKET_MAKING_HFT
    assert signal.publisher == "acme.example"
    assert signal.signal_id
    assert "market making" in signal.matched_terms
    assert report.source_status["market_making_hft:1"]["status"] == "OK"


def test_discovery_isolates_provider_failure_without_paid_fallback():
    class Provider:
        def search(self, query, limit):
            raise WebSearchUnavailable("blocked")

    report = discover_web_signals(
        pipeline=Pipeline.CRYPTO_PAYMENTS,
        max_queries=1,
        provider=Provider(),
        sleeper=lambda _: None,
    )
    assert report.signals == []
    assert report.source_status["crypto_payments:1"] == {
        "status": "UNAVAILABLE",
        "error": "WebSearchUnavailable",
        "error_code": "provider_unavailable",
    }


def test_discovery_marks_valid_empty_searches_separately_from_provider_errors():
    class EmptyProvider:
        def search(self, query, limit):
            return []

    report = discover_web_signals(
        pipeline=Pipeline.CRYPTO_PAYMENTS,
        max_queries=1,
        provider=EmptyProvider(),
        sleeper=lambda _: None,
    )
    assert report.signals == []
    assert report.source_status["crypto_payments:1"] == {
        "status": "EMPTY",
        "records": 0,
    }



def test_default_queries_cover_exchange_and_fintech_company_segments():
    from bd_master.discovery.web_search import DEFAULT_QUERIES

    market_making = " ".join(DEFAULT_QUERIES[Pipeline.MARKET_MAKING_HFT]).casefold()
    payments = " ".join(DEFAULT_QUERIES[Pipeline.CRYPTO_PAYMENTS]).casefold()

    assert "digital asset exchange" in market_making
    assert "perpetual futures" in market_making
    payment_queries = DEFAULT_QUERIES[Pipeline.CRYPTO_PAYMENTS]
    assert len(payment_queries) == 6
    assert all('"' not in query for query in payment_queries)
    assert "stablecoin payments api" in payments
    assert "crypto payment processing api" in payments
    assert "cross border payments" in payments
    assert "merchant acquiring" in payments
    assert "payment orchestration" in payments


def test_provider_exposes_safe_per_endpoint_failure_categories():
    def fail(endpoint, query):
        if endpoint == HTML_ENDPOINT:
            raise HTTPError(endpoint, 403, "Forbidden", {}, None)
        return "<html><body>Automated requests detected. Complete captcha.</body></html>"

    with pytest.raises(WebSearchUnavailable) as caught:
        DuckDuckGoSearchProvider(fetch_html=fail).search("crypto market maker")

    assert caught.value.code == "both_endpoints_failed"
    assert caught.value.endpoint_errors == {
        "html": {
            "status": "UNAVAILABLE",
            "error_code": "http_error",
            "http_status": 403,
        },
        "lite": {
            "status": "UNAVAILABLE",
            "error_code": "anti_automation_challenge",
        },
    }
    assert "duckduckgo.com" not in repr(caught.value.endpoint_errors)


def test_provider_preserves_shared_challenge_classification():
    def challenge(*_):
        return "<html><body>Automated requests detected. Complete captcha.</body></html>"

    with pytest.raises(WebSearchUnavailable) as caught:
        DuckDuckGoSearchProvider(fetch_html=challenge).search("crypto market maker")

    assert caught.value.code == "anti_automation_challenge"
    assert caught.value.endpoint_errors == {
        "html": {"status": "UNAVAILABLE", "error_code": "anti_automation_challenge"},
        "lite": {"status": "UNAVAILABLE", "error_code": "anti_automation_challenge"},
    }


def test_discovery_reports_safe_provider_error_code_and_endpoint_diagnostics():
    class Provider:
        def search(self, query, limit):
            raise WebSearchUnavailable(
                "sensitive URL and query must not be serialized",
                code="both_endpoints_failed",
                endpoint_errors={
                    "html": {"status": "UNAVAILABLE", "error_code": "http_error", "http_status": 403},
                    "lite": {"status": "UNAVAILABLE", "error_code": "network_error"},
                },
            )

    report = discover_web_signals(
        pipeline=Pipeline.CRYPTO_PAYMENTS,
        max_queries=1,
        provider=Provider(),
        sleeper=lambda _: None,
    )
    item = report.source_status["crypto_payments:1"]
    assert item["error_code"] == "both_endpoints_failed"
    assert item["endpoint_errors"]["html"]["http_status"] == 403
    assert item["endpoint_errors"]["lite"]["error_code"] == "network_error"
    assert "sensitive" not in repr(item)
