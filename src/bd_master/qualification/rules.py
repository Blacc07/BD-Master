"""Hard gates. Missing evidence never silently becomes a pass."""
from dataclasses import dataclass
from types import MappingProxyType
from bd_master.models import DecisionStatus, Evidence, Opportunity, Pipeline


PIPELINE_EXCLUDED_EVIDENCE_CLAIMS = MappingProxyType({
    Pipeline.MARKET_MAKING_HFT.value: frozenset({"retail_only_signal", "unsupported_entity"}),
    Pipeline.CRYPTO_PAYMENTS.value: frozenset({"consumer_only_signal", "unsupported_entity", "crypto_payment_product_or_infrastructure"}),
})


@dataclass(frozen=True, slots=True)
class PipelineRules:
    required_claims: frozenset[str]
    excluded_claims: frozenset[str] = frozenset()


DEFAULT_RULES = MappingProxyType({
    Pipeline.MARKET_MAKING_HFT: PipelineRules(
        required_claims=frozenset({"market_making_or_hft_activity", "institutional_or_professional_presence"}),
        excluded_claims=PIPELINE_EXCLUDED_EVIDENCE_CLAIMS[Pipeline.MARKET_MAKING_HFT.value],
    ),
    Pipeline.CRYPTO_PAYMENTS: PipelineRules(
        required_claims=frozenset({"payment_platform_or_checkout_activity", "business_customer_or_merchant_focus", "operational_business"}),
        excluded_claims=PIPELINE_EXCLUDED_EVIDENCE_CLAIMS[Pipeline.CRYPTO_PAYMENTS.value],
    ),
})


def qualify(opportunity: Opportunity, rules: PipelineRules | None = None) -> Opportunity:
    """Apply deterministic gates using evidence claim labels, not keyword guesses."""
    rules = rules or DEFAULT_RULES[opportunity.pipeline]
    claims = {item.claim for item in opportunity.evidence}
    excluded = sorted(claims & rules.excluded_claims)
    missing = sorted(rules.required_claims - claims)
    if excluded:
        opportunity.status = DecisionStatus.REJECTED
        opportunity.reasons = [f"Hard exclusion evidenced: {claim}" for claim in excluded]
    elif missing:
        opportunity.status = DecisionStatus.REVIEW_REQUIRED
        opportunity.reasons = [f"Required evidence missing: {claim}" for claim in missing]
    else:
        opportunity.status = DecisionStatus.QUALIFIED
        opportunity.reasons = ["All configured hard gates supported by recorded evidence"]
    return opportunity
