import pytest

from bd_master.research.market_gap_signals import detect_market_gap_signals


def _candidate(**metrics):
    return {"market_observations": metrics}


def test_large_cap_low_volume_is_a_review_candidate_not_an_auto_qualified_lead():
    result = detect_market_gap_signals(_candidate(
        market_cap_usd=100_000_000, volume_24h_usd=500_000,
        liquidity_usd=2_000_000,
    ))
    codes = {row["code"] for row in result["signals"]}
    assert "LARGE_CAP_LOW_TRADING_TURNOVER" in codes
    assert result["review_status"] == "UNREVIEWED"
    assert result["qualification_usable"] is False
    assert result["qualification_effect"] == "NONE"
    decision = result["automated_prospect_decision"]
    assert decision["status"] == "MARKET_GAP_RESEARCH_CANDIDATE"
    assert decision["human_review_required"] is True
    assert decision["qualification_usable"] is False
    assert decision["qualification_effect"] == "NONE"
    assert decision["outreach_sent"] is False
    assert "verify persistence" in decision["qualification_basis"]


def test_low_pool_liquidity_relative_to_cap_is_flagged_for_review():
    result = detect_market_gap_signals(_candidate(
        market_cap_usd=50_000_000, volume_24h_usd=4_000_000,
        liquidity_usd=100_000,
    ))
    assert "LOW_LIQUIDITY_RELATIVE_TO_MARKET_CAP" in {
        row["code"] for row in result["signals"]
    }
    assert result["automated_prospect_decision"]["human_review_required"] is True


def test_high_turnover_to_liquidity_is_not_proof_of_weak_executable_liquidity():
    result = detect_market_gap_signals(_candidate(
        volume_24h_usd=2_000_000, liquidity_usd=100_000,
    ))
    signal = next(row for row in result["signals"] if row["code"] == "HIGH_VOLUME_TO_POOL_LIQUIDITY")
    assert signal["observed_value"] == 20
    assert "assess slippage" in signal["interpretation"]
    assert result["automated_prospect_decision"]["status"] == "MARKET_GAP_RESEARCH_CANDIDATE"
    assert result["automated_prospect_decision"]["human_review_required"] is True
    assert result["automated_prospect_decision"]["score_breakdown"]["service_fit"] == 0


def test_fdv_is_never_used_as_market_cap_substitute():
    result = detect_market_gap_signals(_candidate(
        fdv_usd=100_000_000, volume_24h_usd=10_000,
        liquidity_usd=100_000,
    ))
    assert result["signals"] == []
    assert result["automated_prospect_decision"]["status"] == "NO_REVIEWABLE_MARKET_GAP"
    assert result["automated_prospect_decision"]["human_review_required"] is False
    assert result["metrics_used"]["volume_to_market_cap_ratio"] is None
    assert any("Only FDV" in item for item in result["limitations"])


@pytest.mark.parametrize("bad", [True, -1, float("nan"), "not-a-number"])
def test_invalid_market_metrics_are_ignored(bad):
    result = detect_market_gap_signals(_candidate(
        market_cap_usd=bad, volume_24h_usd=100,
    ))
    assert result["signals"] == []
    assert result["metrics_used"]["market_cap_usd"] is None


def test_market_gap_priority_score_is_explainable_and_bounded_but_requires_review():
    result = detect_market_gap_signals(
        {
            "market_observations": {
                "market_cap_usd": 250_000_000,
                "volume_24h_usd": 500_000,
                "liquidity_usd": 1_000_000,
            },
            "source_reliability": 0.9,
            "public_contact_count": 2,
        },
        observed_at="2026-12-30T10:00:00+00:00",
    )
    decision = result["automated_prospect_decision"]
    assert decision["status"] == "MARKET_GAP_RESEARCH_CANDIDATE"
    assert decision["human_review_required"] is True
    assert decision["priority_score"] == 73.5
    assert decision["priority_band"] == "MEDIUM"
    assert decision["score_breakdown"] == {
        "signal_severity": 30,
        "service_fit": 0,
        "commercial_scale": 15,
        "evidence_quality": 13.5,
        "freshness": 10,
        "public_contact_availability": 5,
    }


def test_unknown_evidence_and_contacts_receive_no_score_credit():
    result = detect_market_gap_signals(
        {"market_observations": {"market_cap_usd": 20_000_000, "volume_24h_usd": 10_000}},
        observed_at="not-a-timestamp",
    )
    decision = result["automated_prospect_decision"]
    assert decision["priority_score"] == 40
    assert decision["priority_band"] == "LOW"
    assert decision["score_breakdown"]["evidence_quality"] == 0
    assert decision["score_breakdown"]["freshness"] == 0
    assert decision["score_breakdown"]["public_contact_availability"] == 0


def test_wide_cex_spread_or_thin_depth_creates_reviewable_market_making_signal():
    result = detect_market_gap_signals(
        {"market_observations": {
            "cex_spread_bps_max": 175,
            "cex_depth_1pct_usd_min": 18_000,
            "cex_asset_mapping_verified": True,
        }},
        observed_at="2026-12-30T12:00:00+00:00",
    )
    signal = next(item for item in result["signals"] if item["code"] == "CEX_WIDE_SPREAD_OR_THIN_DEPTH")
    assert signal["severity"] == "MEDIUM"
    assert signal["service_opportunity"] == "CEX_MARKET_MAKING_AND_LIQUIDITY"
    assert result["automated_prospect_decision"]["status"] == "MARKET_GAP_RESEARCH_CANDIDATE"
    assert result["automated_prospect_decision"]["human_review_required"] is True
    assert result["automated_prospect_decision"]["score_breakdown"]["service_fit"] == 25


def test_missing_cex_book_metrics_do_not_create_a_cex_signal():
    result = detect_market_gap_signals({"market_observations": {}}, observed_at="2026-12-30T12:00:00+00:00")
    assert not any(item["code"] == "CEX_WIDE_SPREAD_OR_THIN_DEPTH" for item in result["signals"])


def test_exact_dex_pool_metrics_keep_pool_scope_and_require_human_review():
    result = detect_market_gap_signals(_candidate(
        dex_pool_volume_24h_usd=750_000,
        dex_pool_liquidity_usd=100_000,
    ))
    signal = next(row for row in result["signals"] if row["code"] == "HIGH_VOLUME_TO_POOL_LIQUIDITY")
    assert signal["observed_value"] == 7.5
    assert result["metrics_used"]["volume_24h_usd"] is None
    assert result["metrics_used"]["volume_to_market_cap_ratio"] is None
    assert result["metrics_used"]["pool_volume_to_liquidity_ratio"] == 7.5
    assert result["automated_prospect_decision"]["status"] == "MARKET_GAP_RESEARCH_CANDIDATE"
    assert result["automated_prospect_decision"]["human_review_required"] is True


def test_exact_dex_pool_liquidity_uses_circulating_market_cap_but_fdv_is_not_substitute():
    result = detect_market_gap_signals(_candidate(
        market_cap_usd=40_000_000,
        fdv_usd=500_000_000,
        dex_pool_liquidity_usd=100_000,
        dex_pool_volume_24h_usd=20_000,
    ))
    liquidity_signal = next(row for row in result["signals"] if row["code"] == "LOW_LIQUIDITY_RELATIVE_TO_MARKET_CAP")
    assert liquidity_signal["evidence_scope"] == "INDIVIDUAL_DEX_POOL"
    assert result["metrics_used"]["liquidity_to_market_cap_ratio"] == 0.0025
    assert result["metrics_used"]["volume_to_market_cap_ratio"] is None


def test_cmc_dex_search_aggregate_is_not_mislabeled_as_project_wide_volume_or_single_pool():
    result = detect_market_gap_signals(_candidate(
        dex_market_volume_24h_usd=600_000,
        dex_market_liquidity_usd=100_000,
    ))
    signal = next(row for row in result["signals"] if row["code"] == "HIGH_DEX_VOLUME_TO_LIQUIDITY")
    assert signal["evidence_scope"] == "TOKEN_DEX_SEARCH_AGGREGATE"
    assert signal["observed_value"] == 6
    assert result["metrics_used"]["volume_24h_usd"] is None
    assert result["metrics_used"]["pool_volume_to_liquidity_ratio"] is None
    assert result["metrics_used"]["dex_market_volume_to_liquidity_ratio"] == 6


def test_cmc_dex_aggregate_liquidity_scope_is_reported_separately():
    result = detect_market_gap_signals(_candidate(
        market_cap_usd=40_000_000,
        dex_market_liquidity_usd=100_000,
        dex_market_volume_24h_usd=20_000,
    ))
    signal = next(row for row in result["signals"] if row["code"] == "LOW_LIQUIDITY_RELATIVE_TO_MARKET_CAP")
    assert signal["evidence_scope"] == "TOKEN_DEX_SEARCH_AGGREGATE"
    assert result["metrics_used"]["liquidity_to_market_cap_scope"] == "TOKEN_DEX_SEARCH_AGGREGATE"


def test_active_low_liquidity_pool_with_material_volume_is_a_review_signal():
    result = detect_market_gap_signals(_candidate(
        dex_pool_liquidity_usd=80_000,
        dex_pool_volume_24h_usd=500_000,
    ))
    signal = next(
        row for row in result["signals"]
        if row["code"] == "ACTIVE_LOW_LIQUIDITY_DEX_POOL"
    )
    assert signal["evidence_scope"] == "INDIVIDUAL_DEX_POOL"
    assert signal["observed_value"] == {
        "pool_liquidity_usd": 80_000,
        "volume_24h_usd": 500_000,
        "volume_to_liquidity_ratio": 6.25,
    }
    assert signal["service_opportunity"] == "DEX_LIQUIDITY_COVERAGE_REQUIRES_REVIEW"
    assert "not proof" in signal["interpretation"]
    assert result["qualification_usable"] is False
    assert result["qualification_effect"] == "NONE"


@pytest.mark.parametrize(
    "liquidity,volume",
    [(100_001, 1_000_000), (50_000, 99_999), (0, 500_000)],
)
def test_active_low_liquidity_pool_signal_requires_all_combined_thresholds(liquidity, volume):
    result = detect_market_gap_signals(_candidate(
        dex_pool_liquidity_usd=liquidity,
        dex_pool_volume_24h_usd=volume,
    ))
    assert "ACTIVE_LOW_LIQUIDITY_DEX_POOL" not in {
        row["code"] for row in result["signals"]
    }
