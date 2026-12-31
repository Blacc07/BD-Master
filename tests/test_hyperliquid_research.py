import pytest

from bd_master.sources.hyperliquid_research import (
    HyperliquidPerpetualMarkets, HyperliquidSourceUnavailable,
)


def payload(coin="BTC"):
    return [
        {"universe": [{"name": coin, "szDecimals": 5, "maxLeverage": 50}]},
        [{"markPx": "65000", "oraclePx": "64990", "funding": "0.0001",
          "openInterest": "1200", "dayNtlVlm": "9876543"}],
    ]


def test_hyperliquid_native_adapter_returns_perpetual_market_observations():
    adapter = HyperliquidPerpetualMarkets(lambda request: payload())
    rows = adapter.fetch_observations("BTC")
    assert {row.metric_name for row in rows} == {
        "perp_mark_price", "perp_oracle_price", "perp_funding_rate",
        "perp_open_interest", "perp_notional_volume_24h",
    }
    assert all(row.network_id == "hyperliquid" for row in rows)
    assert all(row.provider_id == "hyperliquid" for row in rows)
    assert all(row.verification_status == "UNVERIFIED" for row in rows)
    assert next(row for row in rows if row.metric_name == "perp_funding_rate").value == 0.0001


def test_hyperliquid_exact_coin_match_does_not_use_substring_or_casefold():
    adapter = HyperliquidPerpetualMarkets(lambda request: payload("BTC"))
    assert adapter.fetch_observations("BTC-PERP") == []
    assert adapter.fetch_observations("btc") == []


def test_hyperliquid_rejects_metadata_context_length_mismatch():
    adapter = HyperliquidPerpetualMarkets(lambda request: [payload()[0], []])
    with pytest.raises(HyperliquidSourceUnavailable, match="shape mismatch"):
        adapter.fetch_observations("BTC")


def test_hyperliquid_rejects_non_finite_market_metrics():
    bad = [
        {"universe": [{"name": "BTC"}]},
        [{"markPx": "NaN"}],
    ]
    adapter = HyperliquidPerpetualMarkets(lambda request: bad)
    with pytest.raises(HyperliquidSourceUnavailable, match="markPx"):
        adapter.fetch_observations("BTC")


def test_hyperliquid_missing_metrics_are_not_fabricated_as_zero():
    adapter = HyperliquidPerpetualMarkets(
        lambda request: [{"universe": [{"name": "ETH"}]}, [{"markPx": "3000"}]]
    )
    rows = adapter.fetch_observations("ETH")
    assert len(rows) == 1
    assert rows[0].metric_name == "perp_mark_price"


def test_hyperliquid_negative_funding_rate_is_valid_market_data():
    data = payload()
    data[1][0]["funding"] = "-0.0002"
    rows = HyperliquidPerpetualMarkets(lambda request: data).fetch_observations("BTC")
    funding = next(row for row in rows if row.metric_name == "perp_funding_rate")
    assert funding.value == -0.0002


@pytest.mark.parametrize("value", [True, False])
def test_hyperliquid_rejects_boolean_values_for_numeric_market_metrics(value):
    data = payload()
    data[1][0]["markPx"] = value
    adapter = HyperliquidPerpetualMarkets(lambda request: data)
    with pytest.raises(HyperliquidSourceUnavailable, match="markPx"):
        adapter.fetch_observations("BTC")
