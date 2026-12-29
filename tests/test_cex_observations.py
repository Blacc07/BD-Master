from datetime import datetime, timezone

import pytest

from bd_master.research.cex_observations import normalize_spot_snapshot
from bd_master.research.market_data import compare_observations, compare_cross_venue_observations


def _snapshot(provider="kraken-public-spot", price=100.0):
    return {
        "provider_id": provider,
        "observed_at": "2026-12-29T12:00:00+00:00",
        "ticker_24h": {"last_price": price, "base_volume": 50.0, "source_url": "https://example.test/ticker"},
        "order_book": {
            "best_bid": price - 1, "best_ask": price + 1, "midpoint": price,
            "spread_bps": 200.0, "best_bid_quote_notional": 200.0,
            "best_ask_quote_notional": 300.0, "source_url": "https://example.test/book",
        },
    }


def test_normalize_spot_snapshot_preserves_exchange_asset_units_and_provenance():
    rows = normalize_spot_snapshot(
        _snapshot(), network_id="ethereum", exchange_id="kraken", asset_identifier="BTC",
        quote_currency="USD",
    )
    assert len(rows) == 8
    price = next(row for row in rows if row.metric_name == "cex_last_price")
    volume = next(row for row in rows if row.metric_name == "cex_volume_24h")
    assert price.network_id == "ethereum"
    assert price.asset_identifier == "BTC"
    assert price.unit == "USD_per_base"
    assert volume.unit == "base_units"
    assert volume.period_start == "2026-12-28T12:00:00+00:00"
    assert price.provider_id == "kraken-public-spot"
    assert price.verification_status == "UNVERIFIED"
    assert price.source_url == "https://example.test/ticker"


def test_normalization_does_not_silently_fill_missing_metrics_with_zero():
    snapshot = _snapshot()
    del snapshot["ticker_24h"]["base_volume"]
    rows = normalize_spot_snapshot(snapshot, network_id="ethereum", exchange_id="coinbase",
                                    asset_identifier="ETH", quote_currency="USD")
    assert not any(row.metric_name == "cex_volume_24h" for row in rows)


def test_normalization_rejects_missing_source_provenance_and_bad_identity():
    snapshot = _snapshot()
    snapshot["order_book"]["source_url"] = ""
    with pytest.raises(ValueError, match="source URLs"):
        normalize_spot_snapshot(snapshot, network_id="ethereum", exchange_id="kraken",
                                asset_identifier="BTC", quote_currency="USD")
    with pytest.raises(ValueError, match="required"):
        normalize_spot_snapshot(_snapshot(), network_id="ethereum", exchange_id="", asset_identifier="BTC",
                                quote_currency="USD")


def test_exchange_observations_remain_separate_by_venue():
    a = normalize_spot_snapshot(_snapshot("kraken-public-spot", 100),
                                 network_id="ethereum", exchange_id="kraken", asset_identifier="BTC",
                                 quote_currency="USD")
    b = normalize_spot_snapshot(_snapshot("coinbase-exchange-public", 102),
                                 network_id="ethereum", exchange_id="coinbase", asset_identifier="BTC",
                                 quote_currency="USD")
    result = compare_observations(a + b)
    assert result["conflict_count"] == 0
    assert len(result["groups"]) == 16


def test_cross_venue_comparison_flags_price_disagreement_and_retains_sources():
    kraken = normalize_spot_snapshot(_snapshot("kraken-public-spot", 100),
        network_id="ethereum", exchange_id="kraken", asset_identifier="BTC", quote_currency="USD")
    coinbase = normalize_spot_snapshot(_snapshot("coinbase-exchange-public", 103),
        network_id="ethereum", exchange_id="coinbase", asset_identifier="BTC", quote_currency="USD")
    result = compare_cross_venue_observations(kraken + coinbase)
    price = next(group for group in result["groups"]
                 if group["identity"][1] == "cex_last_price")
    assert result["divergent_price_count"] >= 1
    assert price["status"] == "DIVERGENT"
    assert price["venues"] == ["coinbase", "kraken"]
    assert len(price["observations"]) == 2
    assert {row.provider_id for row in price["observations"]} == {
        "kraken-public-spot", "coinbase-exchange-public"
    }


def test_cross_venue_comparison_does_not_flag_within_tolerance():
    kraken = normalize_spot_snapshot(_snapshot("kraken-public-spot", 100),
        network_id="ethereum", exchange_id="kraken", asset_identifier="BTC", quote_currency="USD")
    coinbase = normalize_spot_snapshot(_snapshot("coinbase-exchange-public", 100.5),
        network_id="ethereum", exchange_id="coinbase", asset_identifier="BTC", quote_currency="USD")
    result = compare_cross_venue_observations(kraken + coinbase)
    price = next(group for group in result["groups"]
                 if group["identity"][1] == "cex_last_price")
    assert price["status"] == "COMPARABLE"


def test_cross_venue_comparison_rejects_invalid_tolerance():
    with pytest.raises(ValueError, match="between zero and one"):
        compare_cross_venue_observations([], tolerance_fraction=2)


def test_cross_venue_volume_is_not_mislabelled_as_a_data_conflict():
    kraken = normalize_spot_snapshot(_snapshot("kraken-public-spot", 100),
        network_id="ethereum", exchange_id="kraken", asset_identifier="BTC", quote_currency="USD")
    coinbase = normalize_spot_snapshot(_snapshot("coinbase-exchange-public", 100),
        network_id="ethereum", exchange_id="coinbase", asset_identifier="BTC", quote_currency="USD")
    result = compare_cross_venue_observations(kraken + coinbase)
    volume = next(group for group in result["groups"]
                  if group["identity"][1] == "cex_volume_24h")
    assert volume["status"] == "VENUE_SPECIFIC"
    assert volume["comparison_type"] == "venue_specific_metric"
    assert result["divergent_price_count"] == 0


def test_normalization_rejects_non_https_source_urls():
    snapshot = _snapshot()
    snapshot["ticker_24h"]["source_url"] = "http://example.test/ticker"
    with pytest.raises(ValueError, match="HTTPS"):
        normalize_spot_snapshot(snapshot, network_id="ethereum", exchange_id="kraken",
            asset_identifier="BTC", quote_currency="USD")
