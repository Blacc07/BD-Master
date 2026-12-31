import pytest
from bd_master.research.liquidity_need import detect_liquidity_need_candidate


def _observe(text, source="https://project.example/token"):
    return detect_liquidity_need_candidate(
        {
            "source_url": source,
            "retrieved_at": "2026-12-31T09:00:00+00:00",
            "extracted_text": text,
            "status": "UNREVIEWED",
            "qualification_effect": "NONE",
        },
        official_website="https://project.example",
    )


def test_market_quality_concern_is_detected_for_corrobation():
    result = _observe("Our token markets have thin liquidity and wide bid-ask spreads.")
    assert result["market_quality_concern_observed"] is True
    assert result["status"] == "MARKET_QUALITY_CONCERN_REQUIRES_MARKET_DATA_CORROBORATION"
    assert result["qualification_usable"] is False


def test_token_launch_and_venue_expansion_are_activity_signals_only():
    result = _observe("Our token launch will include new trading pairs and additional trading venues.")
    assert result["finding_count"] >= 2
    assert result["market_quality_concern_observed"] is False
    assert result["status"] == "MARKET_ACTIVITY_OBSERVED_REQUIRES_REVIEW"


def test_negated_market_quality_concern_is_not_reported():
    result = _observe("Our token markets do not have thin liquidity.")
    assert result["finding_count"] == 0


def test_provider_seeking_language_is_not_detected_as_a_market_activity_signal():
    result = _observe("We are seeking a market maker and liquidity partner for our token.")
    assert result["finding_count"] == 0
    assert result["market_quality_concern_observed"] is False


def test_external_page_is_rejected():
    with pytest.raises(ValueError, match="official website"):
        _observe("Our token has thin liquidity.", source="https://other.example/team")
