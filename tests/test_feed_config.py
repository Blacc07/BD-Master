from pathlib import Path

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
