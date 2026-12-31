"""Deterministic commercial metric extraction from explicitly verified evidence.

Scores are rubric outputs, not financial facts or calibrated probabilities. A metric
is omitted unless its claim has already been admitted into pipeline-scoped evidence.
"""
from __future__ import annotations

import re
from typing import Any


_RULES = {
    "market_making_hft": {
        "liquidity_and_trading_activity": (("market_making_or_hft_activity", "cex_dex_liquidity_management"), 70, "explicit market-making/HFT or CEX/DEX liquidity-management activity"),
        "market_quality_need": ("market_quality_need", 70, "explicit market-quality or liquidity-need disclosure"),
        "professional_maturity": ("institutional_or_professional_presence", 65, "explicit professional/institutional presence"),
        "market_expansion_activity": ("market_expansion_activity", 80, "explicit new markets, trading pairs, listings, launches, or relevant team expansion"),
        "ability_to_pay": ("commercial_capacity", 65, "explicit commercial-capacity disclosure"),
    },
    "crypto_payments": {
        "operational_maturity": ("operational_business", 65, "explicit operating-business disclosure"),
        "payment_activity": ("verified_payment_activity", 70, "independently corroborated company payment activity"),
        "expansion_and_adoption": ("business_customer_or_merchant_focus", 65, "explicit merchant or business-customer focus"),
        "crypto_payment_fit": ("payment_platform_or_checkout_activity", 75, "explicit existing payment platform or checkout activity; crypto capability still requires separate review"),
        "ability_to_pay": ("commercial_capacity", 65, "explicit commercial-capacity disclosure"),
    },
}

_QUANTIFIED_CAPACITY = re.compile(
    r"(?:\$\s?\d|\b\d[\d,.]*\s?(?:million|billion|m|bn)\b|"
    r"\b(?:series [a-f]|revenue|funding|raised|assets under management|"
    r"payment volume|trading volume|processed)\b)",
    re.IGNORECASE,
)
_STRONG_PROFESSIONAL = re.compile(
    r"\b(?:regulated|licensed|registered|institutional|exchange|bank|broker)\b",
    re.IGNORECASE,
)
_STRONG_ADOPTION = re.compile(
    r"\b(?:\d[\d,.]*\s?(?:merchants|customers|clients|users)|"
    r"global merchants|enterprise customers|multi-country|multiple countries)\b",
    re.IGNORECASE,
)
_STRONG_LIQUIDITY = re.compile(
    r"\b(?:multiple exchanges|multiple venues|order book|deep liquidity|"
    r"24/7 liquidity|high-frequency|high frequency)\b",
    re.IGNORECASE,
)


def build_automated_commercial_metrics(
    pipeline: str, evidence: list[dict[str, Any]] | tuple[dict[str, Any], ...],
) -> dict[str, dict[str, Any]]:
    """Create only evidence-backed metric dimensions using the versioned fixed rubric."""
    rules = _RULES.get(pipeline)
    if rules is None:
        raise ValueError(f"Unsupported automated metric pipeline: {pipeline}")
    if not isinstance(evidence, (list, tuple)):
        raise ValueError("Evidence must be a list")
    usable = [item for item in evidence if isinstance(item, dict)]
    result: dict[str, dict[str, Any]] = {}
    for metric_name, (claim, base_score, rationale) in rules.items():
        accepted_claims = {claim} if isinstance(claim, str) else set(claim)
        supporting = [item for item in usable if item.get("claim") in accepted_claims]
        if metric_name == "market_quality_need" and not supporting:
            # Legacy HFT assessments used explicit market-making activity as the
            # source for this dimension; retain that path while preferring the
            # dedicated market-quality claim whenever it exists.
            supporting = [item for item in usable if item.get("claim") == "market_making_or_hft_activity"]
        if not supporting:
            continue
        supporting.sort(
            key=lambda item: (
                float(item.get("source_reliability", 0.0)),
                str(item.get("observed_at", "")),
            ),
            reverse=True,
        )
        source = supporting[0]
        excerpt = source.get("excerpt", "")
        if not isinstance(excerpt, str) or not excerpt.strip():
            continue
        score = base_score
        if metric_name == "ability_to_pay" and _QUANTIFIED_CAPACITY.search(excerpt):
            score += 15
        elif metric_name == "professional_maturity" and _STRONG_PROFESSIONAL.search(excerpt):
            score += 15
        elif metric_name == "expansion_and_adoption" and _STRONG_ADOPTION.search(excerpt):
            score += 15
        elif metric_name == "liquidity_and_trading_activity" and _STRONG_LIQUIDITY.search(excerpt):
            score += 10
        score = min(95, score)
        result[metric_name] = {
            "value": float(score),
            "source_url": source["source_url"],
            "observed_at": source["observed_at"],
            "method": f"AUTOMATED_EXPLICIT_CLAIM_RUBRIC_V1: {rationale}; score={score}",
        }
    return result
