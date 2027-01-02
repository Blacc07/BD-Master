from datetime import datetime, timezone

from bd_master.research.market_quality_profile import build_market_quality_profile

AS_OF = datetime(2027, 1, 2, 12, tzinfo=timezone.utc)
NETWORK = "eip155:1"
ASSET = "0x1111111111111111111111111111111111111111"


def row(metric, venue, value, day, unit="USD", **extra):
    return {
        "network_id": NETWORK,
        "asset_identifier": ASSET,
        "venue_id": venue,
        "provider_id": "provider-default",
        "metric_name": metric,
        "metric_value": str(value),
        "unit": unit,
        "retrieved_at": f"2026-12-{day:02d}T10:00:00+00:00",
        "source_url": f"https://data.example.org/{venue}/{metric}",
        "freshness_status": "FRESH",
        "verification_status": "UNVERIFIED",
        "period_start": None,
        "period_end": None,
        **extra,
    }


def test_30_day_volume_consistency_is_descriptive_and_venue_specific():
    profile = build_market_quality_profile([
        row("volume_24h_usd", "dexscreener", 100_000, 20),
        row("volume_24h_usd", "dexscreener", 110_000, 25),
        row("volume_24h_usd", "dexscreener", 90_000, 31),
        row("volume_24h_usd", "binance", 500_000, 20),
        row("volume_24h_usd", "binance", 510_000, 25),
        row("volume_24h_usd", "binance", 490_000, 31),
    ], network_id=NETWORK, asset_identifier=ASSET, as_of=AS_OF)

    assert profile["history_available"] is True
    assert profile["metric_group_count"] == 2
    dex = next(item for item in profile["metric_groups"] if item["venue_id"] == "dexscreener")
    assert dex["sample_count"] == 3
    assert dex["coefficient_of_variation_pct"] > 0
    assert dex["latest_value"] == "90000"
    assert len(dex["observations"]) == 3
    assert profile["venue_metrics_are_not_aggregated"] is True
    assert profile["venue_concentration"]["status"] == "UNKNOWN"
    assert profile["slippage_estimates"]["status"] == "UNKNOWN"


def test_dex_tvl_and_cex_orderbook_depth_are_never_combined():
    profile = build_market_quality_profile([
        row("dex_pool_tvl_usd", "uniswap-v3", 2_000_000, 31),
        row("cex_depth_100bps_quote_notional", "binance", 50_000, 31, unit="USDT"),
    ], network_id=NETWORK, asset_identifier=ASSET, as_of=AS_OF)
    assert profile["metric_group_count"] == 2
    assert {item["metric_name"] for item in profile["metric_groups"]} == {
        "dex_pool_tvl_usd", "cex_depth_100bps_quote_notional",
    }
    assert profile["dex_amm_tvl_is_separate_from_cex_orderbook_depth"] is True


def test_missing_history_and_missing_values_remain_unknown_not_zero():
    profile = build_market_quality_profile([
        row("volume_24h_usd", "dexscreener", None, 31),
        {**row("volume_24h_usd", "dexscreener", 0, 1), "retrieved_at": "not-a-date"},
        {**row("volume_24h_usd", "dexscreener", 1, 31), "asset_identifier": "0x222"},
    ], network_id=NETWORK, asset_identifier=ASSET, as_of=AS_OF)
    assert profile["history_available"] is False
    assert profile["metric_groups"] == []
    assert profile["excluded_observation_counts"]["missing_value"] == 1
    assert profile["excluded_observation_counts"]["invalid_timestamp"] == 1
    assert profile["excluded_observation_counts"]["wrong_identity"] == 1


def test_single_volume_snapshot_reports_observed_coverage_without_a_consistency_label():
    profile = build_market_quality_profile([
        row("volume_24h_usd", "dexscreener", 100_000, 31),
    ], network_id=NETWORK, asset_identifier=ASSET, as_of=AS_OF)
    assert profile["metric_groups"][0]["sample_count"] == 1
    assert profile["metric_groups"][0]["coverage_days"] == 0
    assert "volume_consistency_status" not in profile["metric_groups"][0]
    assert profile["metric_groups"][0]["change_pct_first_to_last"] is None


def test_historical_samples_remain_usable_even_when_not_currently_fresh():
    profile = build_market_quality_profile([
        row("volume_24h_usd", "dexscreener", 100_000, 10, freshness_status="STALE"),
    ], network_id=NETWORK, asset_identifier=ASSET, as_of=AS_OF)
    group = profile["metric_groups"][0]
    assert group["sample_count"] == 1
    assert group["freshness_statuses"] == ["STALE"]
    assert group["observations"][0]["freshness_status"] == "STALE"


def test_same_dex_venue_different_pool_sources_are_not_combined():
    first = row("dex_pool_tvl_usd", "uniswap-v3", 2_000_000, 31)
    second = {
        **row("dex_pool_tvl_usd", "uniswap-v3", 500_000, 31),
        "source_url": "https://data.example.org/uniswap-v3/another-pool",
    }
    profile = build_market_quality_profile(
        [first, second], network_id=NETWORK, asset_identifier=ASSET, as_of=AS_OF,
    )
    assert profile["metric_group_count"] == 2
    assert len({item["source_url"] for item in profile["metric_groups"]}) == 2



def test_market_profile_keeps_providers_separate_for_same_venue_metric_and_unit():
    first = row("volume_24h_usd", "shared-venue", 100_000, 31, provider_id="provider-a")
    second = row("volume_24h_usd", "shared-venue", 200_000, 31, provider_id="provider-b")
    profile = build_market_quality_profile(
        [first, second], network_id=NETWORK, asset_identifier=ASSET, as_of=AS_OF,
    )
    assert profile["metric_group_count"] == 2
    assert {group["provider_id"] for group in profile["metric_groups"]} == {
        "provider-a", "provider-b",
    }


def test_stale_freshness_is_preserved_for_in_window_historical_observations():
    stale = {
        **row("volume_24h_usd", "dexscreener", 100_000, 31),
        "freshness_status": "STALE",
        "verification_status": "UNVERIFIED",
    }
    profile = build_market_quality_profile(
        [stale], network_id=NETWORK, asset_identifier=ASSET, as_of=AS_OF,
    )
    assert profile["history_available"] is True
    assert profile["metric_groups"][0]["freshness_statuses"] == ["STALE"]
    assert profile["metric_groups"][0]["sample_count"] == 1


def test_liquidity_depth_and_spread_metrics_also_report_descriptive_variability():
    profile = build_market_quality_profile([
        row("cex_depth_100bps_quote_notional", "binance", 100_000, 20, unit="USDT"),
        row("cex_depth_100bps_quote_notional", "binance", 120_000, 25, unit="USDT"),
        row("cex_depth_100bps_quote_notional", "binance", 80_000, 31, unit="USDT"),
        row("cex_spread_bps", "binance", 12, 20, unit="bps"),
        row("cex_spread_bps", "binance", 18, 25, unit="bps"),
    ], network_id=NETWORK, asset_identifier=ASSET, as_of=AS_OF)
    depth = next(item for item in profile["metric_groups"] if item["metric_name"] == "cex_depth_100bps_quote_notional")
    spread = next(item for item in profile["metric_groups"] if item["metric_name"] == "cex_spread_bps")
    assert depth["coefficient_of_variation_pct"] > 0
    assert spread["coefficient_of_variation_pct"] > 0
