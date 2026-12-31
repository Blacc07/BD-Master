"""Extract explicit first-party payment-platform activity and crypto capability evidence.

The result is bounded research only. It does not infer purchasing intent, claim
that crypto support is absent, or change qualification without human review.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse


_PATTERNS = {
    "PAYMENT_PLATFORM_OR_CHECKOUT_ACTIVITY": (
        r"\bpayment (?:platform|gateway|processing|processor|infrastructure|API)\b",
        r"\bmerchant checkout\b",
        r"\bonline checkout\b",
        r"\bcard payments?\b",
        r"\bbank transfer payments?\b",
        r"\bmerchant acquiring\b",
        r"\bmerchant settlement\b",
        r"\bbusiness payouts?\b",
        r"\bpayment rails?\b",
        r"\bcheckout (?:platform|API|infrastructure)\b",
    ),
    "CRYPTO_PAYMENT_SUPPORT": (
        r"\bcrypto payment (?:gateway|processing|processor|infrastructure)\b",
        r"\bcryptocurrency payment processing\b",
        r"\bprocess(?:es|ing)? (?:crypto|cryptocurrency|stablecoin) payments?\b",
        r"\baccept(?:s|ing)? (?:crypto|cryptocurrency|stablecoin) payments?\b",
        r"\bstablecoin payment rails?\b",
        r"\bcrypto payment orchestration\b",
    ),
    "MERCHANT_OR_B2B_ACTIVITY": (
        r"\bmerchants?\b",
        r"\bbusiness customers?\b",
        r"\benterprise customers?\b",
        r"\bB2B payments?\b",
        r"\bsupplier payouts?\b",
    ),
    "CONSUMER_WALLET_OR_EXCHANGE_ONLY": (
        r"\bpersonal crypto wallet\b",
        r"\bretail crypto exchange\b",
        r"\btrade cryptocurrencies\b",
        r"\bconsumer wallet\b",
    ),
}
_NEGATION = re.compile(
    r"\b(?:not|never|does not|do not|doesn't|don't|no longer|no|ceased|stopped)\b"
    r"(?:\W+\w+){0,5}\W*$", re.IGNORECASE,
)
_EXTERNAL_PROVIDER_REQUEST_CONTEXT = re.compile(
    r"\b(?:seeking|looking for|evaluating|selecting|procuring|requesting|"
    r"inviting proposals from)\b(?:\W+\w+){0,8}\W*$", re.IGNORECASE,
)


def _host(url: str) -> str:
    parsed = urlparse(url)
    try:
        standard_port = parsed.port in (None, 443)
    except ValueError:
        standard_port = False
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or not standard_port):
        raise ValueError("First-party payment source must be a credential-free standard-port HTTPS URL")
    return parsed.hostname.lower().removeprefix("www.").rstrip(".")


def assess_crypto_payment_first_party_observation(
    observation: dict, *, official_website: str, max_findings: int = 20,
) -> dict:
    """Extract payment-platform activity and explicit crypto support from one official page."""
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
                prefix = text[max(0, start - 140):start]
                if _NEGATION.search(prefix):
                    continue
                if (
                    category in {"PAYMENT_PLATFORM_OR_CHECKOUT_ACTIVITY", "CRYPTO_PAYMENT_SUPPORT"}
                    and _EXTERNAL_PROVIDER_REQUEST_CONTEXT.search(prefix)
                ):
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
                    "review_status": "UNREVIEWED",
                    "qualification_usable": False,
                })
                if len(findings) >= max_findings:
                    break
            if len(findings) >= max_findings:
                break
        if len(findings) >= max_findings:
            break

    platform_activity = any(
        item["activity_category"] == "PAYMENT_PLATFORM_OR_CHECKOUT_ACTIVITY"
        for item in findings
    )
    crypto_support = any(
        item["activity_category"] == "CRYPTO_PAYMENT_SUPPORT"
        for item in findings
    )
    merchant_activity = any(
        item["activity_category"] == "MERCHANT_OR_B2B_ACTIVITY"
        for item in findings
    )
    integration_fit = platform_activity and merchant_activity and not crypto_support
    return {
        "record_type": "FIRST_PARTY_PAYMENT_PLATFORM_ACTIVITY_CANDIDATE",
        "source_url": source_url,
        "page_title": title,
        "retrieved_at": retrieved_at,
        "finding_count": len(findings),
        "findings": findings,
        "payment_platform_activity_found": platform_activity,
        "crypto_payment_support_found": crypto_support,
        "merchant_or_b2b_activity_found": merchant_activity,
        "potential_crypto_payment_integration_fit": integration_fit,
        "assessment": (
            "PAYMENT_PLATFORM_CRYPTO_SUPPORT_NOT_OBSERVED_REQUIRES_REVIEW" if integration_fit else
            "CRYPTO_PAYMENT_SUPPORT_OBSERVED" if crypto_support else
            "PAYMENT_PLATFORM_ACTIVITY_OBSERVED" if platform_activity else
            "NO_EXPLICIT_PAYMENT_PLATFORM_ACTIVITY_FOUND"
        ),
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "qualification_effect": "NONE",
        "warnings": [
            "Phrase matches are unreviewed research signals, not proof of live product capability, customer adoption, payment volume, or revenue.",
            "Not observing crypto-payment support on a reviewed page is not proof that the company lacks that capability.",
            "Potential integration fit requires merchant/B2B context and human review of the complete product and payment-method documentation.",
            "This bounded observation does not change qualification, scoring or outreach state.",
        ],
    }
