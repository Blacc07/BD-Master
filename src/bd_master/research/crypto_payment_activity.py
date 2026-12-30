"""Extract explicit business crypto-payment language from official first-party pages.

This produces research candidates only; it is not a payment-use verification or
qualification adapter.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse


_PATTERNS = {
    "CRYPTO_PAYMENT_PROCESSING": (
        r"\bcrypto payment gateway\b", r"\bcryptocurrency payment processing\b",
        r"\bcrypto payment processing\b", r"\bpayment processor for (?:crypto|digital assets)\b",
        r"\bprocess(?:es|ing)? (?:crypto|cryptocurrency|stablecoin) payments?\b",
    ),
    "MERCHANT_CRYPTO_ACCEPTANCE": (
        r"\baccept(?:s|ing)? (?:crypto|cryptocurrency|stablecoin) payments?\b",
        r"\bmerchant(?:s)? accept crypto\b",
        r"\bcrypto payments? for merchants\b",
        r"\bmerchant payment checkout\b",
    ),
    "MERCHANT_SETTLEMENT": (
        r"\bmerchant settlement\b", r"\bsettle(?:s|ment|ing)? (?:payments? )?to merchants\b",
        r"\bstablecoin settlement for merchants\b",
        r"\bmerchant payouts?\b",
    ),
    "BUSINESS_PAYOUTS": (
        r"\bbusiness payouts?\b", r"\bcross[ -]border payouts?\b",
        r"\bpayroll payouts?\b", r"\bsupplier payouts?\b",
        r"\bdisbursements? to businesses\b",
    ),
    "PAYMENT_API_INFRASTRUCTURE": (
        r"\bpayment API\b", r"\bpayments? infrastructure\b",
        r"\bstablecoin payment rails?\b", r"\bcrypto payment orchestration\b",
        r"\bcrypto payment integration (?:for|to) (?:merchants|businesses|clients)\b",
    ),
    "CONSUMER_WALLET_OR_EXCHANGE_ONLY": (
        r"\bpersonal crypto wallet\b", r"\bretail crypto exchange\b",
        r"\btrade cryptocurrencies\b", r"\bconsumer wallet\b",
    ),
}
_BUSINESS = {
    "CRYPTO_PAYMENT_PROCESSING", "MERCHANT_CRYPTO_ACCEPTANCE",
    "MERCHANT_SETTLEMENT", "BUSINESS_PAYOUTS", "PAYMENT_API_INFRASTRUCTURE",
}
_NEGATION = re.compile(
    r"\b(?:not|never|does not|do not|doesn't|don't|no longer|no|ceased|stopped)\b"
    r"(?:\W+\w+){0,5}\W*$", re.IGNORECASE,
)


def _host(url: str) -> str:
    parsed = urlparse(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or parsed.port not in (None, 443)):
        raise ValueError("First-party payment source must be a credential-free standard-port HTTPS URL")
    return parsed.hostname.lower().removeprefix("www.").rstrip(".")


def assess_crypto_payment_first_party_observation(
    observation: dict, *, official_website: str, max_findings: int = 20,
) -> dict:
    """Extract exact business-payment language from one unreviewed official page."""
    if not isinstance(observation, dict):
        raise ValueError("Observation must be an object")
    official = _host(official_website)
    source_url = observation.get("source_url")
    source_host = _host(source_url) if isinstance(source_url, str) else ""
    if source_host != official and not source_host.endswith("." + official):
        raise ValueError("Observation source must belong to the recorded official website")
    if observation.get("status") != "UNREVIEWED":
        raise ValueError("Only UNREVIEWED stored first-party observations are accepted")
    if observation.get("qualification_effect") not in (None, "NONE", "NONE_REQUIRES_HUMAN_EVIDENCE_CAPTURE"):
        raise ValueError("Observation with a qualification effect cannot be assessed here")
    if observation.get("purpose") not in {"company", "product", "institutional", "team", "leadership", "payment_infrastructure"}:
        raise ValueError("Unsupported first-party observation purpose")
    title, text, retrieved_at = (
        observation.get("page_title"), observation.get("extracted_text"),
        observation.get("retrieved_at"),
    )
    if not isinstance(title, str) or not title.strip() or not isinstance(text, str) or not text.strip():
        raise ValueError("Observation must contain a page title and extracted text")
    if not isinstance(retrieved_at, str) or not retrieved_at.strip():
        raise ValueError("Observation retrieval timestamp is required")
    if not isinstance(max_findings, int) or isinstance(max_findings, bool) or not 1 <= max_findings <= 100:
        raise ValueError("max_findings must be an integer between 1 and 100")

    findings, seen = [], set()
    for category, patterns in _PATTERNS.items():
        for pattern in patterns:
            for match in re.finditer(pattern, text, re.IGNORECASE):
                start, end = match.span()
                if _NEGATION.search(text[max(0, start - 100):start]):
                    continue
                key = (category, start, end)
                if key in seen:
                    continue
                seen.add(key)
                left, right = max(0, start - 180), min(len(text), end + 180)
                findings.append({
                    "activity_category": category,
                    "activity_phrase": match.group(0),
                    "excerpt": " ".join(text[left:right].split()),
                    "character_start": start,
                    "character_end": end,
                    "business_payment_language": category in _BUSINESS,
                    "review_status": "UNREVIEWED",
                    "qualification_usable": False,
                })
                if len(findings) >= max_findings:
                    break
            if len(findings) >= max_findings:
                break
        if len(findings) >= max_findings:
            break

    business = any(item["business_payment_language"] for item in findings)
    buyer_fit_findings = []
    buyer_seen = set()
    buyer_patterns = {
        "MERCHANT_OR_MARKETPLACE_PLATFORM": (
            r"\bmarketplace\b", r"\be[ -]?commerce platform\b",
            r"\bmerchant platform\b", r"\bonline retailers?\b",
            r"\bmerchant acquiring\b",
        ),
        "CROSS_BORDER_PAYMENT_FLOWS": (
            r"\bcross[ -]border payments?\b", r"\binternational payments?\b",
            r"\bglobal payouts?\b", r"\binternational remittance\b",
            r"\bforeign exchange payments?\b",
        ),
        "PAYMENT_INTEGRATION_INTENT": (
            r"\b(?:looking|seeking|plans?|planning|intends?|intending|aims?|aiming|preparing|wants?) to (?:integrate|add|support|accept) (?:crypto|cryptocurrency|stablecoin) payments?\b",
            r"\b(?:announced|announcing) plans to (?:integrate|add|support|accept) (?:crypto|cryptocurrency|stablecoin) payments?\b",
            r"\b(?:crypto|stablecoin) payment integration (?:is )?(?:planned|on our roadmap|coming soon)\b",
            r"\b(?:seeking|looking for|evaluating|exploring|selecting|requesting) (?:a |an )?(?:crypto|cryptocurrency|stablecoin) payment (?:providers?|processors?|gateways?|partners?|integrations?|solutions?|infrastructure|rails?)\b",
            r"\b(?:seeking|looking for|evaluating|exploring|selecting|requesting) (?:a |an )?(?:crypto|cryptocurrency|stablecoin) payment integration (?:providers?|partners?|solutions?|platforms?)\b",
            r"\b(?:RFP|request for proposal|vendor selection)\b.{0,100}\b(?:crypto|cryptocurrency|stablecoin) payment (?:provider|processor|gateway|integration|infrastructure|rails?)\b",
            r"\b(?:plans?|planning|intends?|intending|aims?|aiming|preparing|wants?) to (?:integrate|add|adopt|enable|launch) (?:a |an )?(?:crypto|cryptocurrency|stablecoin) payment (?:provider|processor|gateway|integration|solution|infrastructure|rails?)\b",
        ),
    }
    for category, patterns in buyer_patterns.items():
        for pattern in patterns:
            for match in re.finditer(pattern, text, re.IGNORECASE):
                start, end = match.span()
                if _NEGATION.search(text[max(0, start - 100):start]):
                    continue
                key = (category, start, end)
                if key in buyer_seen:
                    continue
                buyer_seen.add(key)
                left, right = max(0, start - 180), min(len(text), end + 180)
                buyer_fit_findings.append({
                    "signal_category": category,
                    "signal_phrase": match.group(0),
                    "excerpt": " ".join(text[left:right].split()),
                    "character_start": start,
                    "character_end": end,
                    "review_status": "UNREVIEWED",
                    "qualification_usable": False,
                })
                if len(buyer_fit_findings) >= max_findings:
                    break
            if len(buyer_fit_findings) >= max_findings:
                break
        if len(buyer_fit_findings) >= max_findings:
            break

    consumer_only = bool(findings) and not business
    explicit_integration_intent = any(
        item["signal_category"] == "PAYMENT_INTEGRATION_INTENT"
        for item in buyer_fit_findings
    )
    return {
        "record_type": "FIRST_PARTY_CRYPTO_PAYMENT_ACTIVITY_CANDIDATE",
        "source_url": source_url,
        "page_title": title,
        "retrieved_at": retrieved_at,
        "finding_count": len(findings),
        "findings": findings,
        "buyer_fit_signal_count": len(buyer_fit_findings),
        "buyer_fit_signals": buyer_fit_findings,
        "buyer_fit_status": (
            "POTENTIAL_BUYER_REQUIRES_REVIEW" if explicit_integration_intent else
            "BUYER_CONTEXT_ONLY" if buyer_fit_findings else "NO_BUYER_SIGNAL_FOUND"
        ),
        "explicit_payment_integration_intent": explicit_integration_intent,
        "business_payment_language_found": business,
        "consumer_or_exchange_language_only": consumer_only,
        "assessment": (
            "BUSINESS_PAYMENT_LANGUAGE_CANDIDATE" if business else
            "CONSUMER_OR_EXCHANGE_LANGUAGE_ONLY" if consumer_only else
            "NO_EXPLICIT_PAYMENT_LANGUAGE_FOUND"
        ),
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "warnings": [
            "Keyword matches are candidate evidence, not proof that a payment product is live or used by customers.",
            "Business payment wording does not establish merchant adoption, payment volume, revenue, or commercial capacity.",
            "Consumer wallet or exchange language alone is not a business crypto-payment use case.",
            "Absence of a phrase is not evidence that the company does not provide payment infrastructure.",
            "Buyer-fit signals identify possible customers of crypto payment infrastructure; they do not establish intent unless an explicit integration-intent phrase is present.",
            "Buyer-fit signals are separate from evidence that a company already sells crypto-payment services.",
            "This assessment does not change qualification scores, hard gates, or internal submissions.",
        ],
    }
