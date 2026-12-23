import pytest

from bd_master.research.identity_activity import assess_identity_activity_candidate


def candidate(**overrides):
    item = {
        "company_id": "co-1",
        "company_name": "Example Markets",
        "signal_id": "sig-1",
        "pipeline": "market_making_hft",
        "source_url": "https://news.example.net/story",
        "match_method": "EXACT_COMPANY_NAME_MENTION",
        "matched_text": "Example Markets",
        "title": "Example Markets expands institutional market-making",
        "summary": "The firm provides liquidity to digital asset venues.",
        "status": "IDENTITY_MATCH_CANDIDATE",
    }
    item.update(overrides)
    return item


def test_direct_market_making_phrase_is_candidate_only():
    result = assess_identity_activity_candidate(candidate())
    assert result["status"] == "IDENTITY_AND_ACTIVITY_CANDIDATE"
    assert result["activity_findings"][0]["activity_category"] == "DIRECT_MARKET_MAKING"
    assert result["review_status"] == "UNREVIEWED"
    assert result["qualification_usable"] is False


def test_related_hft_language_is_candidate_not_direct_market_making():
    result = assess_identity_activity_candidate(candidate(
        title="Example Markets expands proprietary trading",
        summary="The team uses algorithmic trading systems.",
    ))
    assert result["status"] == "IDENTITY_AND_ACTIVITY_CANDIDATE"
    assert all(x["activity_category"] == "RELATED_PROFESSIONAL_TRADING"
               for x in result["activity_findings"])


def test_crypto_payment_language_uses_business_pipeline_patterns():
    result = assess_identity_activity_candidate(candidate(
        pipeline="crypto_payments",
        title="Example Markets launches stablecoin payments for merchants",
        summary="The platform offers merchant settlement.",
    ))
    assert result["status"] == "IDENTITY_AND_ACTIVITY_CANDIDATE"
    assert {x["activity_category"] for x in result["activity_findings"]} == {
        "BUSINESS_CRYPTO_PAYMENT_ACTIVITY"
    }


def test_no_activity_language_is_non_positive():
    result = assess_identity_activity_candidate(candidate(
        title="Example Markets announces new office",
        summary="The company expanded its team.",
    ))
    assert result["status"] == "IDENTITY_MATCH_WITHOUT_ACTIVITY_CANDIDATE"
    assert result["activity_findings"] == []


def test_ambiguous_identity_is_rejected_from_convergence():
    with pytest.raises(ValueError, match="unambiguous"):
        assess_identity_activity_candidate(candidate(status="AMBIGUOUS_IDENTITY_CANDIDATE"))


def test_unknown_pipeline_is_rejected():
    with pytest.raises(ValueError, match="pipeline"):
        assess_identity_activity_candidate(candidate(pipeline="other"))


def test_non_https_source_is_rejected():
    with pytest.raises(ValueError, match="HTTPS"):
        assess_identity_activity_candidate(candidate(source_url="http://news.example.net/story"))


def test_nested_repository_record_is_supported():
    result = assess_identity_activity_candidate({
        "candidate_id": 7,
        "match": candidate(),
    })
    assert result["company_id"] == "co-1"
    assert result["signal_id"] == "sig-1"


def test_negated_activity_phrase_is_not_counted():
    result = assess_identity_activity_candidate(candidate(
        title="Example Markets",
        summary="The company does not provide liquidity to customers.",
    ))
    assert result["activity_findings"] == []
    assert result["status"] == "IDENTITY_MATCH_WITHOUT_ACTIVITY_CANDIDATE"
