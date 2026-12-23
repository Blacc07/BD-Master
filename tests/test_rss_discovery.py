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


def test_adapter_filters_by_pipeline_and_deduplicates():
    hft = RSSFeedConfig("HFT", "https://feed.example/hft", Pipeline.MARKET_MAKING_HFT, ("market making",))
    payments = RSSFeedConfig("Payments", "https://feed.example/pay", Pipeline.CRYPTO_PAYMENTS, ("market making",))
    adapter = RSSDiscoveryAdapter([hft, payments], fetcher=lambda _: RSS, requests_per_second=10000)
    signals = adapter.discover(Pipeline.MARKET_MAKING_HFT)
    assert len(signals) == 1
    assert signals[0].pipeline == Pipeline.MARKET_MAKING_HFT
