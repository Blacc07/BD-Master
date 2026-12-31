from datetime import datetime, timezone
import pytest
from bd_master.discovery.rss import RSSDiscoveryAdapter, RSSFeedConfig, parse_feed
from bd_master.models import Pipeline


RSS = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><item>
<title>Example firm expands market making desk</title>
<link>https://publisher.example/story/1</link>
<description>Firm expands its high-frequency trading operation.</description>
<source>Publisher Daily</source><pubDate>Mon, 21 Dec 2026 10:00:00 GMT</pubDate>
</item><item><title>Retail investing app launches</title>
<link>https://publisher.example/story/2</link><description>Consumer investing.</description>
</item></channel></rss>"""


ATOM = b"""<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom"><entry>
<title>Stablecoin payments for merchants</title>
<link href="https://publisher.example/atom/1"/>
<summary>Infrastructure supports merchant checkout.</summary>
<published>2026-12-21T10:00:00Z</published>
</entry></feed>"""


def test_rss_parser_emits_only_matching_signals_and_keeps_source_urls():
    config = RSSFeedConfig("HFT feed", "https://feed.example/rss", Pipeline.MARKET_MAKING_HFT,
                           ("market making", "high-frequency trading"))
    signals = parse_feed(RSS, config, datetime(2026, 12, 22, tzinfo=timezone.utc))
    assert len(signals) == 1
    assert signals[0].article_url == "https://publisher.example/story/1"
    assert signals[0].publisher == "Publisher Daily"
    assert signals[0].matched_terms == ("market making", "high-frequency trading")


def test_atom_parser_supports_namespaces_and_link_href():
    config = RSSFeedConfig("Payments feed", "https://feed.example/atom", Pipeline.CRYPTO_PAYMENTS,
                           ("stablecoin payments",))
    signals = parse_feed(ATOM, config)
    assert len(signals) == 1
    assert signals[0].article_url == "https://publisher.example/atom/1"


def test_invalid_feed_url_is_rejected():
    with pytest.raises(ValueError):
        RSSFeedConfig("bad", "file:///etc/passwd", Pipeline.CRYPTO_PAYMENTS, ("payment",))


def test_feed_url_requires_credential_free_https_standard_port():
    for url in (
        "http://feed.example/rss",
        "https://user:pass@feed.example/rss",
        "https://feed.example:8443/rss",
    ):
        with pytest.raises(ValueError, match="HTTPS"):
            RSSFeedConfig("unsafe", url, Pipeline.CRYPTO_PAYMENTS, ("payment",))


def test_rss_redirect_handler_allows_same_host_https_only():
    from urllib.request import Request
    from bd_master.discovery.rss import _SameHostHTTPSRedirectHandler

    handler = _SameHostHTTPSRedirectHandler()
    request = Request("https://feed.example/rss")
    result = handler.redirect_request(
        request, None, 301, "Moved", {}, "https://feed.example/v2/rss",
    )
    assert result.full_url == "https://feed.example/v2/rss"


@pytest.mark.parametrize("target", [
    "https://attacker.example/collect",
    "http://feed.example/rss",
    "https://feed.example:8443/rss",
    "https://user:pass@feed.example/rss",
])
def test_rss_redirect_handler_rejects_unsafe_targets(target):
    from urllib.request import Request
    from bd_master.discovery.rss import _SameHostHTTPSRedirectHandler

    handler = _SameHostHTTPSRedirectHandler()
    request = Request("https://feed.example/rss")
    with pytest.raises(ValueError, match="unsafe"):
        handler.redirect_request(request, None, 302, "Found", {}, target)


def test_rss_fetch_requires_xml_content_type(monkeypatch):
    from types import SimpleNamespace
    import bd_master.discovery.rss as rss_module

    class Response:
        def __init__(self, content_type):
            self.headers = SimpleNamespace(get_content_type=lambda: content_type)
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, limit):
            return RSS

    class Opener:
        def __init__(self, content_type):
            self.content_type = content_type
        def open(self, request, timeout):
            assert timeout == 15
            return Response(self.content_type)

    monkeypatch.setattr(
        rss_module, "build_opener",
        lambda *handlers: Opener("application/rss+xml"),
    )
    assert rss_module.RSSDiscoveryAdapter._fetch("https://feed.example/rss") == RSS

    monkeypatch.setattr(
        rss_module, "build_opener",
        lambda *handlers: Opener("text/html"),
    )
    with pytest.raises(ValueError, match="content type"):
        rss_module.RSSDiscoveryAdapter._fetch("https://feed.example/rss")


def test_rss_retries_transient_failures_with_bounded_backoff():
    import urllib.error

    feed = RSSFeedConfig(
        "HFT", "https://feed.example/rss", Pipeline.MARKET_MAKING_HFT,
        ("market making",),
    )
    attempts = []
    delays = []

    def fetch(url):
        attempts.append(url)
        if len(attempts) == 1:
            raise urllib.error.URLError("temporary network failure")
        if len(attempts) == 2:
            raise urllib.error.HTTPError(url, 429, "rate limited", {}, None)
        return RSS

    adapter = RSSDiscoveryAdapter(
        [feed], fetcher=fetch, max_attempts=3,
        backoff_seconds=0.25, sleeper=delays.append,
    )
    assert len(adapter.discover()) == 1
    assert len(attempts) == 3
    assert delays == [0.25, 0.5]


def test_rss_does_not_retry_permanent_or_validation_failures():
    feed = RSSFeedConfig(
        "HFT", "https://feed.example/rss", Pipeline.MARKET_MAKING_HFT,
        ("market making",),
    )
    attempts = []
    delays = []

    def fetch(url):
        attempts.append(url)
        raise ValueError("invalid XML payload")

    adapter = RSSDiscoveryAdapter(
        [feed], fetcher=fetch, max_attempts=4, sleeper=delays.append,
    )
    with pytest.raises(ValueError, match="invalid XML"):
        adapter.discover()
    assert len(attempts) == 1
    assert delays == []


def test_rss_retry_configuration_is_bounded():
    feed = RSSFeedConfig(
        "HFT", "https://feed.example/rss", Pipeline.MARKET_MAKING_HFT,
        ("market making",),
    )
    with pytest.raises(ValueError, match="max_attempts"):
        RSSDiscoveryAdapter([feed], max_attempts=6)
    with pytest.raises(ValueError, match="backoff_seconds"):
        RSSDiscoveryAdapter([feed], backoff_seconds=6)


def test_adapter_filters_by_pipeline_and_deduplicates():
    hft = RSSFeedConfig("HFT", "https://feed.example/hft", Pipeline.MARKET_MAKING_HFT, ("market making",))
    payments = RSSFeedConfig("Payments", "https://feed.example/pay", Pipeline.CRYPTO_PAYMENTS, ("market making",))
    adapter = RSSDiscoveryAdapter([hft, payments], fetcher=lambda _: RSS, requests_per_second=10000)
    signals = adapter.discover(Pipeline.MARKET_MAKING_HFT)
    assert len(signals) == 1
    assert signals[0].pipeline == Pipeline.MARKET_MAKING_HFT


def test_discover_with_report_keeps_healthy_feeds_when_another_feed_fails():
    import urllib.error

    healthy = RSSFeedConfig(
        "Healthy HFT", "https://healthy.example/rss", Pipeline.MARKET_MAKING_HFT,
        ("market making",),
    )
    unavailable = RSSFeedConfig(
        "Unavailable payments", "https://offline.example/rss", Pipeline.CRYPTO_PAYMENTS,
        ("stablecoin payments",),
    )

    def fetch(url):
        if "offline" in url:
            raise urllib.error.URLError("private provider detail must not leak")
        return RSS

    adapter = RSSDiscoveryAdapter(
        [healthy, unavailable], fetcher=fetch, requests_per_second=10000,
        max_attempts=1, sleeper=lambda _: None,
    )
    report = adapter.discover_with_report()

    assert report["status"] == "PARTIAL"
    assert report["selected_feed_count"] == 2
    assert report["completed_feed_count"] == 1
    assert report["unavailable_feed_count"] == 1
    assert report["discovered_signal_count"] == 1
    assert report["feeds"][0]["status"] == "COMPLETED"
    assert report["feeds"][0]["signal_count"] == 1
    assert report["feeds"][1]["status"] == "UNAVAILABLE"
    assert report["feeds"][1]["signal_count"] is None
    assert report["feeds"][1]["error_type"] == "URLError"
    assert "private provider detail" not in str(report)


def test_discover_with_report_distinguishes_empty_success_from_outage():
    empty = RSSFeedConfig(
        "Healthy but no matches", "https://empty.example/rss",
        Pipeline.CRYPTO_PAYMENTS, ("stablecoin payments",),
    )
    unavailable = RSSFeedConfig(
        "Unavailable", "https://offline.example/rss",
        Pipeline.CRYPTO_PAYMENTS, ("stablecoin payments",),
    )

    def fetch(url):
        if "offline" in url:
            raise OSError("offline")
        return RSS

    adapter = RSSDiscoveryAdapter(
        [empty, unavailable], fetcher=fetch, max_attempts=1,
        requests_per_second=10000, sleeper=lambda _: None,
    )
    report = adapter.discover_with_report(Pipeline.CRYPTO_PAYMENTS)

    assert report["status"] == "PARTIAL"
    assert report["feeds"][0]["status"] == "COMPLETED"
    assert report["feeds"][0]["signal_count"] == 0
    assert report["feeds"][1]["status"] == "UNAVAILABLE"
    assert report["feeds"][1]["signal_count"] is None


def test_discover_with_report_reports_all_sources_unavailable():
    feed = RSSFeedConfig(
        "Offline", "https://offline.example/rss",
        Pipeline.MARKET_MAKING_HFT, ("market making",),
    )
    adapter = RSSDiscoveryAdapter(
        [feed], fetcher=lambda _: (_ for _ in ()).throw(OSError("offline")),
        max_attempts=1, sleeper=lambda _: None,
    )
    report = adapter.discover_with_report()

    assert report["status"] == "UNAVAILABLE"
    assert report["completed_feed_count"] == 0
    assert report["unavailable_feed_count"] == 1
    assert report["discovered_signal_count"] == 0



def test_rss_parser_preserves_explicit_publisher_linked_project_domains_for_review_only_discovery():
    payload = b"""<?xml version="1.0"?>
    <rss version="2.0"><channel><item>
    <title>New liquidity partnership announced</title>
    <link>https://publisher.example/story/3</link>
    <description>A project expands trading support.</description>
    <source url="https://project-example.xyz/">Publisher News</source>
    <link rel="related" href="https://project-example.xyz/about"/>
    <link rel="related" href="http://unsafe.example/path"/>
    <link rel="related" href="https://user:pass@private.example/"/>
    </item></channel></rss>"""
    config = RSSFeedConfig(
        "Liquidity news", "https://feed.example/rss",
        Pipeline.MARKET_MAKING_HFT, ("liquidity partnership",),
    )
    signals = parse_feed(payload, config)
    assert len(signals) == 1
    assert "https://project-example.xyz/" in signals[0].summary
    assert "https://project-example.xyz/about" in signals[0].summary
    assert "http://unsafe.example/path" not in signals[0].summary
    assert "https://user:pass@private.example/" not in signals[0].summary


def test_rss_linked_domains_are_still_review_only_candidates_not_qualification_evidence():
    from bd_master.new_company_discovery import extract_domain_candidates

    payload = b"""<?xml version="1.0"?>
    <rss version="2.0"><channel><item>
    <title>New liquidity partnership announced</title>
    <link>https://publisher.example/story/4</link>
    <description>A project expands trading support.</description>
    <link rel="related" href="https://project-example.xyz/"/>
    </item></channel></rss>"""
    config = RSSFeedConfig(
        "Liquidity news", "https://feed.example/rss",
        Pipeline.MARKET_MAKING_HFT, ("liquidity partnership",),
    )
    signal = parse_feed(payload, config)[0]
    candidates = extract_domain_candidates(
        signal.summary, excluded_domains={"publisher.example"},
    )
    assert [item["candidate_domain"] for item in candidates] == ["project-example.xyz"]
    assert candidates[0]["match_method"] == "EXPLICIT_DOMAIN_TEXT_MENTION"
    assert candidates[0]["qualification_usable"] is False


def test_rss_parser_extracts_https_project_href_from_description_cdata():
    payload = b"""<?xml version="1.0"?>
    <rss version="2.0"><channel><item>
    <title>Stablecoin payment launch</title>
    <link>https://publisher.example/story/5</link>
    <description><![CDATA[New merchant product: <a href="https://merchant-project.example/product">product page</a>.]]></description>
    </item></channel></rss>"""
    config = RSSFeedConfig(
        "Payment news", "https://feed.example/rss",
        Pipeline.CRYPTO_PAYMENTS, ("stablecoin payment",),
    )
    signals = parse_feed(payload, config)
    assert len(signals) == 1
    assert "https://merchant-project.example/product" in signals[0].summary

