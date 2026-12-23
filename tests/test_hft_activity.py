import pytest

from bd_master.research.hft_activity import assess_hft_first_party_observation


def observation(text, **overrides):
    item = {
        "purpose": "institutional",
        "source_url": "https://www.example.com/about/markets",
        "page_title": "Markets",
        "extracted_text": text,
        "retrieved_at": "2026-12-23T10:00:00+00:00",
        "status": "UNREVIEWED",
        "qualification_effect": "NONE",
    }
    item.update(overrides)
    return item


def test_direct_market_making_language_is_candidate_not_qualification():
    result = assess_hft_first_party_observation(
        observation("Example provides market-making services across digital asset venues."),
        official_website="https://example.com",
    )
    assert result["assessment"] == "DIRECT_ACTIVITY_LANGUAGE_CANDIDATE"
    assert result["direct_market_making_language_found"] is True
    assert result["findings"][0]["activity_category"] == "MARKET_MAKING"
    assert result["findings"][0]["qualification_usable"] is False
    assert result["review_status"] == "UNREVIEWED"


def test_liquidity_provider_is_direct_activity_language():
    result = assess_hft_first_party_observation(
        observation("We are a liquidity provider for institutional clients."),
        official_website="https://example.com",
    )
    assert result["direct_market_making_language_found"] is True
    assert result["assessment"] == "DIRECT_ACTIVITY_LANGUAGE_CANDIDATE"


def test_prop_trading_alone_is_not_market_making():
    result = assess_hft_first_party_observation(
        observation("Our proprietary trading desk uses electronic trading systems."),
        official_website="https://example.com",
    )
    assert result["assessment"] == "RELATED_TRADING_LANGUAGE_ONLY"
    assert result["direct_market_making_language_found"] is False


def test_high_frequency_trading_is_related_but_not_direct_market_making():
    result = assess_hft_first_party_observation(
        observation("We specialise in high-frequency trading."),
        official_website="https://example.com",
    )
    assert result["assessment"] == "RELATED_TRADING_LANGUAGE_ONLY"


def test_negated_market_making_claim_is_not_returned():
    result = assess_hft_first_party_observation(
        observation("The company does not provide market-making services."),
        official_website="https://example.com",
    )
    assert result["finding_count"] == 0


def test_non_official_lookalike_domain_rejected():
    with pytest.raises(ValueError, match="recorded official website"):
        assess_hft_first_party_observation(
            observation("We provide market-making services.", source_url="https://example.com.attacker.test/about"),
            official_website="https://example.com",
        )


def test_unreviewed_status_is_required():
    with pytest.raises(ValueError, match="UNREVIEWED"):
        assess_hft_first_party_observation(
            observation("We provide market-making services.", status="APPROVED"),
            official_website="https://example.com",
        )


def test_research_page_purpose_is_bounded():
    with pytest.raises(ValueError, match="purpose"):
        assess_hft_first_party_observation(
            observation("We provide market-making services.", purpose="arbitrary"),
            official_website="https://example.com",
        )


def test_no_keyword_is_not_a_negative_company_decision():
    result = assess_hft_first_party_observation(
        observation("Our company was founded in 2018."),
        official_website="https://example.com",
    )
    assert result["assessment"] == "NO_EXPLICIT_ACTIVITY_LANGUAGE_FOUND"
    assert result["qualification_usable"] is False
