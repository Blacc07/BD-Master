import pytest
from bd_master.research.liquidity_need import detect_liquidity_need_candidate


def _observe(text, source="https://project.example/token"):
    return detect_liquidity_need_candidate(
        {
            "source_url": source,
            "retrieved_at": "2026-12-27T10:00:00+00:00",
            "extracted_text": text,
            "status": "UNREVIEWED",
            "qualification_effect": "NONE",
        },
        official_website="https://project.example",
    )


def test_explicit_liquidity_partner_request_is_detected():
    result = _observe("We are seeking a market maker and liquidity partner for our token.")
    assert result["explicit_provider_request_found"] is True
    assert result["status"] == "EXPLICIT_BUYING_SIGNAL_CANDIDATE"
    assert result["qualification_usable"] is False


def test_token_launch_and_venue_expansion_are_candidate_signals_only():
    result = _observe("Our token launch will include new trading pairs and additional trading venues.")
    assert result["finding_count"] >= 2
    assert result["status"] == "POTENTIAL_LIQUIDITY_NEED_REQUIRES_REVIEW"


def test_negated_request_is_not_reported():
    result = _observe("We are not seeking a liquidity provider at this time.")
    assert result["finding_count"] == 0


def test_external_page_is_rejected():
    with pytest.raises(ValueError, match="official website"):
        _observe("Seeking a market maker.", source="https://other.example/team")



def test_explicit_hft_service_provider_request_is_detected():
    result = _observe("We are seeking an HFT infrastructure provider for our exchange.")
    assert result["explicit_provider_request_found"] is True
    assert result["status"] == "EXPLICIT_BUYING_SIGNAL_CANDIDATE"
    assert any(
        item["signal_category"] == "EXPLICIT_HFT_SERVICE_REQUEST"
        for item in result["findings"]
    )
    assert result["qualification_usable"] is False
