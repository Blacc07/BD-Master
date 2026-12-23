import pytest

from bd_master.research.identity_activity import assess_identity_activity_candidate


def record(status="IDENTITY_MATCH_CANDIDATE", pipeline="market_making_hft"):
    match = {
        "status": status, "review_status": "UNREVIEWED", "qualification_usable": False,
        "signal_id": "sig-1", "pipeline": pipeline,
        "source_url": "https://news.example.net/story",
        "company_domain": "examplemarkets.com",
        "match_method": "EXACT_COMPANY_NAME_MENTION",
        "matched_text": "Example Markets",
        "title": "Example Markets provides liquidity to digital asset venues",
        "summary": "The company offers market-making services.",
        "published_at": "2026-12-22T10:00:00Z",
        "observed_at": "2026-12-23T10:00:00Z",
    }
    return {"candidate_id": 9, "company_id": "co-1", "match": match}


def test_identity_and_activity_candidate_requires_both_candidate_layers():
    result = assess_identity_activity_candidate(record())
    assert result["record_type"] == "IDENTITY_AND_ACTIVITY_CONVERGENCE_CANDIDATE"
    assert result["status"] == "IDENTITY_AND_ACTIVITY_CANDIDATE"
    assert result["identity_candidate_id"] == 9
    assert result["qualification_usable"] is False
    assert result["review_status"] == "UNREVIEWED"


def test_no_activity_language_does_not_become_positive_candidate():
    item = record()
    item["match"]["title"] = "Example Markets appoints a new chief executive"
    item["match"]["summary"] = "The company announced leadership changes."
    result = assess_identity_activity_candidate(item)
    assert result["status"] == "NO_EXPLICIT_ACTIVITY_MATCH"


def test_ambiguous_identity_is_not_converged():
    with pytest.raises(ValueError, match="Ambiguous"):
        assess_identity_activity_candidate(record(status="AMBIGUOUS_IDENTITY_CANDIDATE"))


def test_crypto_payment_pipeline_uses_payment_activity_patterns():
    item = record(pipeline="crypto_payments")
    item["match"]["title"] = "Example Markets launches stablecoin payments for merchants"
    result = assess_identity_activity_candidate(item)
    assert result["pipeline"] == "crypto_payments"
    assert result["status"] == "IDENTITY_AND_ACTIVITY_CANDIDATE"


def test_tampered_review_or_qualification_state_is_rejected():
    item = record()
    item["match"]["qualification_usable"] = True
    with pytest.raises(ValueError, match="non-qualifying"):
        assess_identity_activity_candidate(item)
