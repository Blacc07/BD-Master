"""Conservatively match RSS discovery signals to company activity claims.

A match is only an independent-publication candidate. It never becomes
qualification evidence or proof of the publisher's editorial independence.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse


_PATTERNS = {
    "market_making_hft": {
        "DIRECT_MARKET_MAKING": (
            r"\\bmarket[ -]making\\b", r"\\bmarket maker\\b",
            r"\\bliquidity provider\\b", r"\\bprovide\\w* liquidity\\b",
        ),
        "PROFESSIONAL_TRADING": (
            r"\\bhigh[ -]frequency trading\\b", r"\\bHFT\\b",
            r"\\bproprietary trading\\b", r"\\balgorithmic trading\\b",
            r"\\belectronic trading\\b",
        ),
    },
    "crypto_payments": {
        "CRYPTO_PAYMENT_PROCESSING": (
            r"\\bcrypto payment (?:gateway|processing|processor)\\b",
            r"\\bmerchant(?:s)? accept(?:ing)? crypto payments?\\b",
            r"\\bcrypto payments? for merchants\\b",
            r"\\bstablecoin payments?\\b",
            r"\\bmerchant settlement\\b",
            r"\\bbusiness payouts?\\b",
            r"\\bpayment API\\b",
        ),
    },
}


def assess_discovery_signal(signal: dict, *, official_website: str) -> dict:
    """Classify an already-discovered RSS item against one company pipeline."""
    if not isinstance(signal, dict):
        raise ValueError("Discovery signal must be an object")
    pipeline = signal.get("pipeline")
    if pipeline not in _PATTERNS:
        raise ValueError("Unsupported corroboration pipeline")
    article_url = signal.get("article_url")
    parsed = urlparse(article_url) if isinstance(article_url, str) else None
    if not parsed or parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Independent article source must be a credential-free HTTPS URL")
    official = urlparse(official_website)
    if official.scheme != "https" or not official.hostname:
        raise ValueError("Company official website must be HTTPS")
    source_domain = parsed.hostname.lower().removeprefix("www.")
    official_domain = official.hostname.lower().removeprefix("www.")
    if source_domain == official_domain or source_domain.endswith("." + official_domain):
        independence = "SAME_COMPANY_DOMAIN"
    else:
        independence = "EXTERNAL_PUBLISHER_DOMAIN"

    title, summary = signal.get("title"), signal.get("summary", "")
    if not isinstance(title, str) or not title.strip() or not isinstance(summary, str):
        raise ValueError("Discovery signal requires a title and text summary")
    haystack = f"{title} {summary}"
    matches = []
    for category, patterns in _PATTERNS[pipeline].items():
        found = sorted({m.group(0) for pattern in patterns for m in re.finditer(pattern, haystack, re.IGNORECASE)})
        if found:
            matches.append({"claim_category": category, "matched_phrases": found})
    if independence != "EXTERNAL_PUBLISHER_DOMAIN":
        status = "NON_INDEPENDENT_SOURCE"
    elif matches:
        status = "INDEPENDENT_SUPPORT_CANDIDATE"
    else:
        status = "NO_EXPLICIT_ACTIVITY_MATCH"

    return {
        "record_type": "INDEPENDENT_ACTIVITY_CORROBORATION_CANDIDATE",
        "signal_id": signal.get("signal_id"),
        "pipeline": pipeline,
        "source_name": signal.get("source_name", ""),
        "publisher": signal.get("publisher"),
        "source_url": article_url,
        "source_domain": source_domain,
        "official_company_domain": official_domain,
        "domain_relationship": independence,
        "title": title,
        "summary": summary,
        "published_at": signal.get("published_at"),
        "observed_at": signal.get("observed_at"),
        "matched_claims": matches,
        "status": status,
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "warnings": [
            "A different domain does not establish different ownership or editorial independence.",
            "RSS title/summary matches are candidate corroboration, not verification of the company's activity.",
            "The article may discuss a market or competitor rather than this company; entity attribution needs separate evidence.",
            "No qualification hard gates, scores, or submissions are changed.",
        ],
    }
