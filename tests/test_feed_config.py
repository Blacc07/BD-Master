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


def test_buyer_intent_feed_coverage_includes_hft_hiring_and_payment_integration():
    feeds = load_feeds(Path(__file__).parents[1] / "config" / "sources.toml")
    enabled = {feed.name: feed for feed in feeds if feed.enabled}
    hft = enabled["Google News — HFT and Quantitative Trading Hiring"]
    payments = enabled["Google News — Payment Integration and Stablecoin Hiring"]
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


def test_procurement_feeds_cover_external_hft_liquidity_and_payment_buyers():
    feeds = load_feeds(Path(__file__).parents[1] / "config" / "sources.toml")
    enabled = {feed.name: feed for feed in feeds if feed.enabled}

    market_making = enabled["Google News — External Market-Making Procurement"]
    cex_dex = enabled["Google News — CEX DEX External Liquidity Procurement"]
    hft = enabled["Google News — External HFT and Execution Procurement"]
    payments = enabled["Google News — Stablecoin Payment Vendor Procurement"]
    integration = enabled["Google News — External Crypto Payment Integration"]

    assert market_making.pipeline == Pipeline.MARKET_MAKING_HFT
    assert {"seeking external market maker", "market making RFP", "liquidity provider mandate"} <= set(market_making.terms)
    assert cex_dex.pipeline == Pipeline.MARKET_MAKING_HFT
    assert {"seeking market makers", "external liquidity manager"} <= set(cex_dex.terms)
    assert hft.pipeline == Pipeline.MARKET_MAKING_HFT
    assert {"outsourced HFT", "external HFT provider"} <= set(hft.terms)
    assert payments.pipeline == Pipeline.CRYPTO_PAYMENTS
    assert {"stablecoin payment processor", "crypto payment gateway RFP"} <= set(payments.terms)
    assert integration.pipeline == Pipeline.CRYPTO_PAYMENTS
    assert {"external crypto payment provider", "crypto payment infrastructure RFP"} <= set(integration.terms)
    assert all(feed.max_items == 50 for feed in (market_making, cex_dex, hft, payments, integration))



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

