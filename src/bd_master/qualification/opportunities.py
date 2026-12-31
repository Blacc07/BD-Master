"""Evidence-linked business opportunity themes for qualified leads.

Opportunity labels are pipeline-specific hypotheses grounded in persisted decision
evidence. They are not claims that a service has already been sold or delivered.
"""
from __future__ import annotations

OPPORTUNITY_RULES = {
    "market_making_hft": {
        "market_making_or_hft_activity": (
            "Market-making and liquidity partnership",
            "The company explicitly describes market-making, HFT, or liquidity provision.",
        ),
        "market_making_activity": (
            "Market-making service opportunity",
            "The company explicitly describes market-making or liquidity provision as an activity.",
        ),
        "hft_activity": (
            "High-frequency trading and execution opportunity",
            "The company explicitly describes high-frequency or low-latency trading activity.",
        ),
        "cex_dex_liquidity_management": (
            "CEX/DEX liquidity management opportunity",
            "The company explicitly describes liquidity management for centralized or decentralized exchanges.",
        ),
        "institutional_or_professional_presence": (
            "Institutional market-access partnership",
            "The evidence indicates professional or institutional market activity.",
        ),
        "market_expansion_activity": (
            "Market expansion and new-venue activity",
            "The source records new markets, trading pairs, expansion, or relevant trading-team hiring.",
        ),
        "commercial_capacity": (
            "Commercial-scale partnership",
            "Public evidence supports operating or commercial capacity.",
        ),
    },
    "crypto_payments": {
        "payment_platform_or_checkout_activity": (
            "Crypto payment integration fit for an existing payment platform",
            "The company operates payment or checkout infrastructure. Whether crypto payment support is absent must be checked separately against reviewed product documentation.",
        ),
        "crypto_payment_integration_intent": (
            "Announced crypto payment roadmap activity",
            "The company has publicly described a plan to add crypto or stablecoin payments; this is an optional activity signal, not a qualification requirement or buyer mandate.",
        ),
        "crypto_payment_product_or_infrastructure": (
            "Crypto and stablecoin payment infrastructure",
            "The company explicitly describes crypto-payment products or payment rails.",
        ),
        "business_customer_or_merchant_focus": (
            "Merchant settlement and payout partnership",
            "The evidence identifies business customers, merchants, or B2B payment use cases.",
        ),
        "operational_business": (
            "Payment operations and integration opportunity",
            "The evidence indicates an operating payment business rather than a concept alone.",
        ),
        "commercial_capacity": (
            "Commercial-scale payment partnership",
            "Public evidence supports operating or commercial capacity.",
        ),
    },
}


def build_business_opportunities(decision: dict) -> list[dict]:
    """Return only opportunity themes directly supported by a qualified decision's evidence."""
    if not isinstance(decision, dict):
        raise ValueError("Decision must be an object")
    pipeline = decision.get("pipeline")
    rules = OPPORTUNITY_RULES.get(pipeline)
    if rules is None:
        raise ValueError("Unsupported opportunity pipeline")
    evidence = decision.get("evidence", [])
    if not isinstance(evidence, (list, tuple)):
        raise ValueError("Decision evidence must be a list")
    opportunities = []
    seen = set()
    for item in evidence:
        if not isinstance(item, dict):
            continue
        claim = item.get("claim")
        rule = rules.get(claim)
        if rule is None or claim in seen:
            continue
        seen.add(claim)
        title, rationale = rule
        opportunities.append({
            "opportunity": title,
            "rationale": rationale,
            "evidence_source": item.get("source_url"),
            "evidence_excerpt": item.get("excerpt"),
            "claim": claim,
        })
    return opportunities
