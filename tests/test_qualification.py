from bd_master.models import DecisionStatus, Evidence, Opportunity, Pipeline
from bd_master.qualification.rules import qualify
from bd_master.scoring.score import score_opportunity


def evidence(claim: str, url: str = "https://example.com/about") -> Evidence:
    return Evidence("Company website", url, claim, f"Source supports {claim}", confidence=0.8)


def test_missing_required_claims_require_review():
    item = Opportunity(Pipeline.MARKET_MAKING_HFT, evidence=[evidence("market_making_or_hft_activity")])
    assert qualify(item).status == DecisionStatus.REVIEW_REQUIRED
    assert any("institutional_or_professional_presence" in reason for reason in item.reasons)


def test_all_required_claims_qualify():
    item = Opportunity(Pipeline.CRYPTO_PAYMENTS, evidence=[
        evidence("payment_platform_or_checkout_activity"),
        evidence("business_customer_or_merchant_focus", "https://example.org/customers"),
        evidence("operational_business", "https://example.net/about"),
    ])
    assert qualify(item).status == DecisionStatus.QUALIFIED


def test_exclusion_wins_over_positive_evidence():
    item = Opportunity(Pipeline.MARKET_MAKING_HFT, evidence=[
        evidence("market_making_or_hft_activity"),
        evidence("institutional_or_professional_presence"),
        evidence("unsupported_entity"),
    ])
    assert qualify(item).status == DecisionStatus.REJECTED


def test_score_does_not_promote_review_required():
    item = Opportunity(Pipeline.MARKET_MAKING_HFT, evidence=[evidence("some_signal")])
    qualify(item)
    score_opportunity(item)
    assert item.status == DecisionStatus.REVIEW_REQUIRED
