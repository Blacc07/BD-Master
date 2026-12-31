from pathlib import Path

import pytest

from bd_master.discovery.config import load_feeds
from bd_master.models import Pipeline


def test_configured_feeds_are_separated_by_pipeline():
    feeds = load_feeds(Path(__file__).parents[1] / "config" / "sources.toml")
    enabled = [feed for feed in feeds if feed.enabled]
    market = [feed for feed in enabled if feed.pipeline == Pipeline.MARKET_MAKING_HFT]
    payments = [feed for feed in enabled if feed.pipeline == Pipeline.CRYPTO_PAYMENTS]
    assert len(market) >= 2
    assert len(payments) >= 2
    assert all(feed.pipeline == Pipeline.MARKET_MAKING_HFT for feed in market)
    assert all(feed.pipeline == Pipeline.CRYPTO_PAYMENTS for feed in payments)
    retired = [feed for feed in feeds if "Crypto Briefing" in feed.name]
    assert len(retired) == 1
    assert retired[0].enabled is False


def test_activity_feed_coverage_includes_hft_hiring_and_payment_platforms():
    feeds = load_feeds(Path(__file__).parents[1] / "config" / "sources.toml")
    enabled = {feed.name: feed for feed in feeds if feed.enabled}
    hft = enabled["Google News — HFT and Quantitative Trading Hiring"]
    payments = enabled["Google News — Payment Platform Product and Hiring Activity"]
    assert hft.pipeline == Pipeline.MARKET_MAKING_HFT
    assert {"low-latency engineer", "quantitative researcher", "execution trader"} <= set(hft.terms)
    assert payments.pipeline == Pipeline.CRYPTO_PAYMENTS
    assert {"payment integration", "stablecoin payments", "API integration"} <= set(payments.terms)


def _write_feed_config(tmp_path, extra: str = "", terms_line: str = 'terms = ["stablecoin", "payments"]\n'):
    path = tmp_path / "feeds.toml"
    path.write_text(
        '[[feeds]]\n'
        'name = "Example feed"\n'
        'url = "https://feeds.example.test/rss"\n'
        'pipeline = "crypto_payments"\n'
        + terms_line
        + extra,
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize(
    "extra,terms_line,expected",
    [
        ('enabled = "false"\n', 'terms = ["payments"]\n', "enabled must be a boolean"),
        ("", 'terms = "payments"\n', "terms must be an array of strings"),
        ("max_items = true\n", 'terms = ["payments"]\n', "max_items must be an integer"),
        ("max_items = 1.5\n", 'terms = ["payments"]\n', "max_items must be an integer"),
        ('unexpected = "typo"\n', 'terms = ["payments"]\n', "unknown keys"),
    ],
)
def test_feed_config_rejects_coerced_or_unknown_values(tmp_path, extra, terms_line, expected):
    path = _write_feed_config(tmp_path, extra, terms_line)
    with pytest.raises(ValueError, match=expected):
        load_feeds(path)


def test_feed_config_accepts_explicit_boolean_and_integer_types(tmp_path):
    path = _write_feed_config(tmp_path, "enabled = false\nmax_items = 25\n")
    loaded = load_feeds(path)

    assert len(loaded) == 1
    assert loaded[0].enabled is False
    assert loaded[0].max_items == 25


def test_procurement_and_buyer_intent_feeds_are_not_configured():
    feeds = load_feeds(Path(__file__).parents[1] / "config" / "sources.toml")
    names = {feed.name for feed in feeds}
    assert not any("procurement" in name.lower() for name in names)
    assert not any("external" in name.lower() and "provider" in name.lower() for name in names)
    assert "Google News — Liquidity Management Activity" in names
    assert "Google News — Crypto Payment Platform Activity" in names
    assert "Google News — Fintech Payment Infrastructure Activity" in names



def test_token_listing_platform_discovery_routes_are_configured_for_hft():
    feeds = load_feeds(Path(__file__).parents[1] / "config" / "sources.toml")
    platform_feeds = {
        feed.name: feed for feed in feeds
        if feed.enabled and any(name in feed.name for name in (
            "CoinGecko", "CoinMarketCap", "DEXTools", "DEX Screener", "GeckoTerminal",
        ))
    }
    assert {
        "Google News — CoinGecko New Listings",
        "Google News — CoinMarketCap New Listings",
        "Google News — DEXTools Token Listings",
        "Google News — DEX Screener New Tokens and Pairs",
        "Google News — GeckoTerminal New Pools",
    } <= set(platform_feeds)
    assert all(feed.pipeline == Pipeline.MARKET_MAKING_HFT for feed in platform_feeds.values())
    assert all("https://news.google.com/rss/search?" in feed.url for feed in platform_feeds.values())

