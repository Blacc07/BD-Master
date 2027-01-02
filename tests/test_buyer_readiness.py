from bd_master.research.buyer_readiness import assess_buyer_readiness, DIMENSIONS


def test_readiness_profile_keeps_seven_dimensions_separate_and_unknowns_explicit():
    profile = assess_buyer_readiness([{
        "source_url": "https://project.example/tokenomics",
        "text": "Our tokenomics include a total supply and vesting schedule.",
        "retrieved_at": "2027-01-02T10:00:00+00:00",
    }])
    assert tuple(profile["dimensions"]) == DIMENSIONS
    assert profile["dimensions"]["tokenomics"]["status"] == "OBSERVED_UNREVIEWED"
    assert profile["dimensions"]["budget"]["status"] == "UNKNOWN"
    assert profile["dimensions"]["budget"]["evidence"] == []
    assert profile["overall_score"] is None
    assert profile["weights"] is None
    assert profile["qualification_effect"] == "NONE"


def test_readiness_evidence_retains_source_excerpt_and_unknown_publication_date():
    profile = assess_buyer_readiness([{
        "source_url": "https://project.example/about",
        "text": "We have 120,000 monthly active users.",
        "retrieved_at": "2027-01-02T10:00:00+00:00",
    }])
    evidence = profile["dimensions"]["community_usage"]["evidence"][0]
    assert evidence["source_url"] == "https://project.example/about"
    assert evidence["published_at"] is None
    assert "monthly active users" in evidence["excerpt"]
    assert evidence["review_status"] == "UNREVIEWED"


def test_readiness_requires_list_input():
    import pytest
    with pytest.raises(ValueError, match="pages must be a list"):
        assess_buyer_readiness({})


def test_exchange_listing_alone_does_not_establish_market_maker_readiness():
    profile = assess_buyer_readiness([{
        "source_url": "https://project.example/announcements",
        "text": "We have secured an exchange listing and a listing partner.",
        "retrieved_at": "2027-01-02T10:00:00+00:00",
    }])
    assert profile["dimensions"]["market_maker_readiness"]["status"] == "UNKNOWN"


def test_exchange_listing_alone_is_not_market_maker_readiness():
    profile = assess_buyer_readiness([{
        "source_url": "https://project.example/roadmap",
        "text": "We plan to list on a major exchange.",
        "retrieved_at": "2027-01-02T10:00:00+00:00",
    }])
    assert profile["dimensions"]["market_maker_readiness"]["status"] == "UNKNOWN"
