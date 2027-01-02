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
        DuckDuckGoSearchProvider(
            fetch_html=fail,
            fetch_rss=lambda query: (_ for _ in ()).throw(OSError("RSS unavailable")),
        ).search("stablecoin payments")


def test_provider_rejects_challenge_or_unrecognized_html_instead_of_calling_it_empty():
    def challenge(*_):
        return "<html><body>Automated requests detected. Complete captcha.</body></html>"

    with pytest.raises(WebSearchUnavailable) as caught:
        DuckDuckGoSearchProvider(
            fetch_html=challenge,
            fetch_rss=lambda query: (_ for _ in ()).throw(OSError("RSS unavailable")),
        ).search("crypto market maker")
    assert caught.value.code == "anti_automation_challenge"
    assert caught.value.endpoint_errors["html"]["error_code"] == "anti_automation_challenge"


def test_provider_accepts_a_recognized_empty_results_page():
    def empty(*_):
        return "<html><body><div class='no-results'>No results found</div></body></html>"

    empty_rss = b"<rss version='2.0'><channel><title>Search</title></channel></rss>"
    provider = DuckDuckGoSearchProvider(
        fetch_html=empty,
        fetch_rss=lambda query: (empty_rss, "https://news.google.com/rss/search?q=x"),
    )
    assert provider.search("crypto market maker") == []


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



def test_bounded_default_search_covers_both_pipelines_and_both_public_social_sources():
    from bd_master.discovery.web_search import discover_web_signals

    class Provider:
        def __init__(self):
            self.queries = []

        def search(self, query, limit):
            self.queries.append(query)
            return []

    provider = Provider()
    report = discover_web_signals(
        max_queries=6, provider=provider, sleeper=lambda _: None,
    )
    assert report.query_count == 6
    assert len(provider.queries) == 6
    assert sum(key.startswith("market_making_hft:") for key in report.source_status) == 3
    assert sum(key.startswith("crypto_payments:") for key in report.source_status) == 3
    for host in ("site:x.com", "site:t.me"):
        assert any(host in query for query in provider.queries)
    assert any("site:x.com" in query and "market maker" in query for query in provider.queries)
    assert any("site:t.me" in query and "market maker" in query for query in provider.queries)
    assert any("site:x.com" in query and "stablecoin payments" in query for query in provider.queries)
    assert any("site:t.me" in query and "stablecoin payments" in query for query in provider.queries)

def test_default_queries_cover_exchange_and_fintech_company_segments():
    from bd_master.discovery.web_search import DEFAULT_QUERIES

    market_making = " ".join(DEFAULT_QUERIES[Pipeline.MARKET_MAKING_HFT]).casefold()
    payments = " ".join(DEFAULT_QUERIES[Pipeline.CRYPTO_PAYMENTS]).casefold()

    assert "digital asset exchange" in market_making
    assert "perpetual futures" in market_making
    assert any("site:x.com" in query for query in DEFAULT_QUERIES[Pipeline.MARKET_MAKING_HFT])
    assert any("site:t.me" in query for query in DEFAULT_QUERIES[Pipeline.MARKET_MAKING_HFT])
    payment_queries = DEFAULT_QUERIES[Pipeline.CRYPTO_PAYMENTS]
    assert len(payment_queries) == 8
    assert any("site:x.com" in query for query in payment_queries)
    assert any("site:t.me" in query for query in payment_queries)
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
        DuckDuckGoSearchProvider(
            fetch_html=fail,
            fetch_rss=lambda query: (_ for _ in ()).throw(OSError("RSS unavailable")),
        ).search("crypto market maker")

    assert caught.value.code == "anti_automation_challenge"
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
        "google_news_rss": {
            "status": "UNAVAILABLE",
            "error_code": "network_error",
        },
    }
    assert "duckduckgo.com" not in repr(caught.value.endpoint_errors)


def test_provider_preserves_shared_challenge_classification():
    def challenge(*_):
        return "<html><body>Automated requests detected. Complete captcha.</body></html>"

    with pytest.raises(WebSearchUnavailable) as caught:
        DuckDuckGoSearchProvider(
            fetch_html=challenge,
            fetch_rss=lambda query: (_ for _ in ()).throw(OSError("RSS unavailable")),
        ).search("crypto market maker")

    assert caught.value.code == "anti_automation_challenge"
    assert caught.value.endpoint_errors == {
        "html": {"status": "UNAVAILABLE", "error_code": "anti_automation_challenge"},
        "lite": {"status": "UNAVAILABLE", "error_code": "anti_automation_challenge"},
        "google_news_rss": {"status": "UNAVAILABLE", "error_code": "network_error"},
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


GOOGLE_NEWS_SAMPLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <item>
    <title>Acme Exchange expands spot markets and seeks liquidity partners</title>
    <link>https://news.google.com/rss/articles/example-id</link>
    <description><![CDATA[Acme announced expansion. <a href="https://acme.example/news/liquidity">Company announcement</a>]]></description>
  </item>
</channel></rss>"""


def test_google_news_rss_fallback_returns_source_linked_results_after_ddg_block():
    calls = []

    def fail_html(endpoint, query):
        calls.append(("ddg", endpoint))
        raise HTTPError(endpoint, 403, "Forbidden", {}, None)

    def rss(query):
        calls.append(("rss", query))
        return GOOGLE_NEWS_SAMPLE, "https://news.google.com/rss/search?q=market+making"

    rows = DuckDuckGoSearchProvider(fetch_html=fail_html, fetch_rss=rss).search(
        "crypto market maker", limit=5,
    )

    assert len(rows) == 1
    assert rows[0]["source"] == "Google News RSS"
    assert rows[0]["feed_url"].startswith("https://news.google.com/rss/search?")
    assert rows[0]["url"] == "https://news.google.com/rss/articles/example-id"
    assert "https://acme.example/news/liquidity" in rows[0]["snippet"]
    assert calls == [
        ("ddg", HTML_ENDPOINT),
        ("ddg", LITE_ENDPOINT),
        ("rss", "crypto market maker"),
    ]


def test_google_news_rss_fallback_is_bounded_and_rejects_unsafe_xml():
    from bd_master.discovery.web_search import _parse_google_news_rss

    with pytest.raises(WebSearchUnavailable) as caught:
        _parse_google_news_rss(
            b"<!DOCTYPE rss [<!ENTITY x SYSTEM 'file:///etc/passwd'>]><rss/>",
            "https://news.google.com/rss/search?q=x",
            5,
        )
    assert caught.value.code == "unsafe_xml"


def test_google_news_rss_valid_empty_result_is_not_provider_outage():
    def fail_html(*_):
        raise OSError("network blocked")

    empty_rss = b"<rss version='2.0'><channel><title>Search</title></channel></rss>"
    provider = DuckDuckGoSearchProvider(
        fetch_html=fail_html,
        fetch_rss=lambda query: (empty_rss, "https://news.google.com/rss/search?q=x"),
    )
    assert provider.search("crypto market maker") == []


def test_all_free_search_routes_report_safe_endpoint_diagnostics():
    def fail_html(endpoint, query):
        raise HTTPError(endpoint, 403, "Forbidden", {}, None)

    def fail_rss(query):
        raise OSError("network blocked with private query")

    with pytest.raises(WebSearchUnavailable) as caught:
        DuckDuckGoSearchProvider(fetch_html=fail_html, fetch_rss=fail_rss).search(
            "private search phrase",
        )
    assert caught.value.code == "all_free_search_routes_failed"
    assert caught.value.endpoint_errors["html"]["http_status"] == 403
    assert caught.value.endpoint_errors["lite"]["http_status"] == 403
    assert caught.value.endpoint_errors["google_news_rss"]["error_code"] == "network_error"
    assert "private" not in repr(caught.value.endpoint_errors)


def test_discovery_uses_actual_fallback_feed_url_as_signal_provenance():
    class Provider:
        def search(self, query, limit):
            return [{
                "title": "Acme exchange seeks liquidity partner",
                "url": "https://news.google.com/rss/articles/example-id",
                "snippet": "Company site https://acme.example/market-making",
                "source": "Google News RSS",
                "feed_url": "https://news.google.com/rss/search?q=actual-query",
            }]

    report = discover_web_signals(
        pipeline=Pipeline.MARKET_MAKING_HFT,
        max_queries=1,
        provider=Provider(),
        sleeper=lambda _: None,
    )
    assert len(report.signals) == 1
    assert report.signals[0].source_name == "Google News RSS"
    assert report.signals[0].feed_url == "https://news.google.com/rss/search?q=actual-query"



def test_discovery_report_surfaces_ddg_failure_when_rss_fallback_succeeds():
    def fail_html(endpoint, query):
        raise HTTPError(endpoint, 403, "Forbidden", {}, None)

    provider = DuckDuckGoSearchProvider(
        fetch_html=fail_html,
        fetch_rss=lambda query: (
            GOOGLE_NEWS_SAMPLE,
            "https://news.google.com/rss/search?q=market+making",
        ),
    )
    report = discover_web_signals(
        pipeline=Pipeline.MARKET_MAKING_HFT,
        max_queries=1,
        provider=provider,
        sleeper=lambda _: None,
    )

    assert len(report.signals) == 1
    diagnostics = report.source_status["market_making_hft:1"]["provider_diagnostics"]
    assert diagnostics["fallback_used"] == "google_news_rss"
    assert diagnostics["endpoint_errors"]["html"]["http_status"] == 403
    assert diagnostics["endpoint_errors"]["lite"]["http_status"] == 403
