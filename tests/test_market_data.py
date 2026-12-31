from dataclasses import replace

import pytest

from bd_master.research.market_data import MarketObservation, compare_observations, compare_cross_venue_observations


def observation(provider, value):
    return MarketObservation(
        network_id="eip155:1", asset_identifier="0x" + "a" * 40,
        venue_id="uniswap-v3", metric_name="pool_liquidity",
        value=value, unit="USD", period_start=None, period_end=None,
        provider_id=provider, source_url=f"https://{provider}.example/data",
        retrieved_at="2026-12-29T00:00:00+00:00",
        verification_status="UNVERIFIED",
    )


def test_market_observation_requires_exact_identity_and_source_provenance():
    with pytest.raises(ValueError, match="network_id"):
        MarketObservation("", "asset", "venue", "metric", 1, "USD", None, None,
                          "provider", "https://provider.example", "2026-12-29T00:00:00Z",
                          "UNVERIFIED")


def test_missing_metric_is_none_not_zero_and_is_unavailable():
    item = replace(observation("provider-a", None), verification_status="UNAVAILABLE")
    result = compare_observations([item])
    assert result["groups"][0]["status"] == "UNAVAILABLE"
    assert result["groups"][0]["values"] == []


def test_provider_disagreement_is_preserved_and_flagged():
    a, b = observation("provider-a", 100_000), observation("provider-b", 140_000)
    result = compare_observations([a, b])
    assert result["conflict_count"] == 1
    group = result["groups"][0]
    assert group["status"] == "CONFLICTING"
    assert {row.provider_id for row in group["observations"]} == {"provider-a", "provider-b"}


def test_close_provider_values_are_not_flagged_as_material_conflict():
    result = compare_observations([observation("provider-a", 100), observation("provider-b", 100.5)])
    assert result["conflict_count"] == 0
    assert result["groups"][0]["status"] == "PARTIALLY_VERIFIED"


def test_different_venues_or_periods_are_not_compared():
    a = observation("provider-a", 100)
    b = replace(observation("provider-b", 500), venue_id="sushiswap")
    result = compare_observations([a, b])
    assert len(result["groups"]) == 2
    assert result["conflict_count"] == 0


def test_cross_venue_price_comparison_never_mixes_same_asset_id_across_chains():
    first = replace(
        observation("coinbase", 100),
        metric_name="cex_last_price", venue_id="cex:coinbase", unit="USD",
    )
    second = replace(
        observation("kraken", 200),
        network_id="eip155:8453", metric_name="cex_last_price",
        venue_id="cex:kraken", unit="USD",
    )
    result = compare_cross_venue_observations([first, second])
    assert len(result["groups"]) == 2
    assert result["divergent_price_count"] == 0
    assert {group["status"] for group in result["groups"]} == {"SINGLE_VENUE"}


def test_cross_venue_prices_with_different_quote_units_are_not_compared():
    usd = replace(
        observation("coinbase", 100), metric_name="cex_last_price",
        venue_id="cex:coinbase", unit="USD",
    )
    usdt = replace(
        observation("kraken", 101), metric_name="cex_last_price",
        venue_id="cex:kraken", unit="USDT",
    )
    result = compare_cross_venue_observations([usd, usdt])
    assert len(result["groups"]) == 2
    assert result["divergent_price_count"] == 0


def test_cross_venue_spot_prices_align_within_bounded_snapshot_window():
    a = replace(
        observation("coinbase", 100), metric_name="cex_last_price",
        venue_id="cex:coinbase", unit="USD",
        retrieved_at="2026-12-29T12:00:00+00:00",
    )
    b = replace(
        observation("kraken", 101), metric_name="cex_last_price",
        venue_id="cex:kraken", unit="USD",
        retrieved_at="2026-12-29T12:00:45+00:00",
    )
    result = compare_cross_venue_observations([a, b], max_snapshot_age_seconds=60)
    assert len(result["groups"]) == 1
    assert result["groups"][0]["status"] == "COMPARABLE"
    assert result["groups"][0]["price_dispersion_fraction"] > 0


def test_cross_venue_spot_prices_outside_snapshot_window_are_not_compared():
    a = replace(
        observation("coinbase", 100), metric_name="cex_last_price",
        venue_id="cex:coinbase", unit="USD",
        retrieved_at="2026-12-29T12:00:00+00:00",
    )
    b = replace(
        observation("kraken", 101), metric_name="cex_last_price",
        venue_id="cex:kraken", unit="USD",
        retrieved_at="2026-12-29T12:10:00+00:00",
    )
    result = compare_cross_venue_observations([a, b], max_snapshot_age_seconds=60)
    assert len(result["groups"]) == 1
    assert result["groups"][0]["status"] == "TIME_MISMATCH"
    assert result["groups"][0]["price_dispersion_fraction"] is None


@pytest.mark.parametrize(
    "first_timestamp,second_timestamp",
    [
        ("2026-12-29T12:00:00", "2026-12-29T12:00:30+00:00"),
        ("2026-12-29T12:00:00", "2026-12-29T12:00:30"),
    ],
)
def test_cross_venue_spot_prices_reject_timezone_naive_timestamps(
    first_timestamp, second_timestamp
):
    a = replace(
        observation("coinbase", 100), metric_name="cex_last_price",
        venue_id="cex:coinbase", unit="USD", retrieved_at=first_timestamp,
    )
    b = replace(
        observation("kraken", 101), metric_name="cex_last_price",
        venue_id="cex:kraken", unit="USD", retrieved_at=second_timestamp,
    )
    result = compare_cross_venue_observations([a, b])
    assert len(result["groups"]) == 1
    assert result["groups"][0]["status"] == "TIME_MISMATCH"
    assert result["groups"][0]["price_dispersion_fraction"] is None


def test_cross_venue_comparison_excludes_stale_observation_but_preserves_audit_row():
    fresh = replace(
        observation("coinbase", 100), metric_name="cex_last_price",
        venue_id="cex:coinbase", unit="USD",
        retrieved_at="2026-12-29T12:00:00+00:00",
    )
    stale = replace(
        observation("kraken", 150), metric_name="cex_last_price",
        venue_id="cex:kraken", unit="USD",
        retrieved_at="2026-12-29T12:00:30+00:00",
        verification_status="STALE",
    )
    result = compare_cross_venue_observations([fresh, stale])
    group = result["groups"][0]
    assert group["status"] == "INSUFFICIENT_FRESH_DATA"
    assert group["eligible_venues"] == ["cex:coinbase"]
    assert group["excluded_observation_count"] == 1
    assert len(group["observations"]) == 2
    assert group["eligible_observations"] == [fresh]
    assert group["price_dispersion_fraction"] is None


def test_cross_venue_comparison_excludes_unavailable_metrics_from_dispersion():
    first = replace(
        observation("coinbase", 100), metric_name="cex_last_price",
        venue_id="cex:coinbase", unit="USD",
    )
    second = replace(
        observation("kraken", None), metric_name="cex_last_price",
        venue_id="cex:kraken", unit="USD",
        verification_status="UNAVAILABLE",
    )
    result = compare_cross_venue_observations([first, second])
    group = result["groups"][0]
    assert group["status"] == "INSUFFICIENT_FRESH_DATA"
    assert group["price_dispersion_fraction"] is None
    assert group["excluded_observation_count"] == 1


def test_cross_venue_comparison_reports_stale_when_all_observations_are_stale():
    first = replace(
        observation("coinbase", 100), metric_name="cex_last_price",
        venue_id="cex:coinbase", unit="USD", verification_status="STALE",
    )
    second = replace(
        observation("kraken", 101), metric_name="cex_last_price",
        venue_id="cex:kraken", unit="USD", verification_status="STALE",
    )
    result = compare_cross_venue_observations([first, second])
    group = result["groups"][0]
    assert group["status"] == "STALE"
    assert group["excluded_statuses"] == ["STALE"]
    assert group["values"] == []


def test_market_observation_preserves_exact_decimal_values():
    from decimal import Decimal
    exact = Decimal(2**200) / (Decimal(10) ** 18)
    item = observation("evm-rpc", exact)
    assert item.value == exact
    assert str(item.value) == str(exact)


def test_market_observation_rejects_non_finite_decimal_values():
    from decimal import Decimal
    with pytest.raises(ValueError, match="finite"):
        observation("evm-rpc", Decimal("NaN"))


def test_provider_comparison_preserves_uint256_decimal_values_without_float_rounding():
    from decimal import Decimal
    large = Decimal(2**200)
    first = observation("provider-a", large)
    second = observation("provider-b", large + Decimal(1))
    result = compare_observations([first, second])
    group = result["groups"][0]
    assert group["values"] == [large, large + Decimal(1)]
    assert all(isinstance(value, Decimal) for value in group["values"])
    assert result["conflict_count"] == 0


def test_cross_venue_comparison_keeps_large_decimal_prices_exact():
    from decimal import Decimal
    base = Decimal(2**200)
    a = replace(
        observation("venue-a", base), metric_name="cex_last_price",
        venue_id="cex:a", unit="USD",
        retrieved_at="2026-12-30T12:00:00+00:00",
    )
    b = replace(
        observation("venue-b", base * Decimal("1.02")), metric_name="cex_last_price",
        venue_id="cex:b", unit="USD",
        retrieved_at="2026-12-30T12:00:30+00:00",
    )
    group = compare_cross_venue_observations([a, b])["groups"][0]
    assert all(isinstance(value, Decimal) for value in group["values"])
    assert group["values"] == [base, base * Decimal("1.02")]
    assert group["status"] == "DIVERGENT"
    assert group["price_dispersion_fraction"] > Decimal("0.01")
