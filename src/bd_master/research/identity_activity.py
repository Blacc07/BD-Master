"""Converge exact article identity candidates with pipeline activity language.

This module produces research candidates only. It never creates qualification
evidence, changes hard gates, or asserts that an article proves company activity.
"""
from __future__ import annotations

import re


_PATTERNS = {
    "market_making_hft": {
        "DIRECT_MARKET_MAKING": (
            r"\\bmarket[ -]making\\b", r"\\bmarket maker\\b",
            r"\\bliquidity provider\\b", r"\\bprovide\\w* liquidity\\b",
            r"\\bliquidity provision\\b",
        ),
        "RELATED_PROFESSIONAL_TRADING": (
            r"\\bhigh[ -]frequency trading\\b", r"\\bHFT\\b",
            r"\\bproprietary trading\\b", r"\\bprop trading\\b",
            r"\\balgorithmic trading\\b", r"\\belectronic trading\\b",
        ),
    },
    "crypto_payments": {
        "BUSINESS_CRYPTO_PAYMENT_ACTIVITY": (
            r"\\bcrypto payment (?:gateway|processing|processor)\\b",
            r"\\bmerchants? accept(?:s|ing)? crypto payments?\\b",
            r"\\bcrypto payments? for merchants\\b",
            r"\\bstablecoin payments?\\b",
            r"\\bmerchant settlement\\b", r"\\bbusiness payouts?\\b",
            r"\\bpayment API\\b", r"\\bcrypto payment infrastructure\\b",
        ),
    },
}

_NEGATION = re.compile(
    r"\\b(?:no|not|never|without|does not|doesn't|did not|isn't|is not)\\b"
    r"(?:\\W+\\w+){0,4}\\W*$", re.IGNORECASE
)


def _record(identity_candidate: dict) -> dict:
    if not isinstance(identity_candidate, dict):
        raise ValueError("Identity candidate must be an object")
    nested = identity_candidate.get("match")
    return nested if isinstance(nested, dict) else identity_candidate


def assess_identity_activity_candidate(identity_candidate: dict) -> dict:
    """Return an unreviewed identity/activity candidate from exact matched text."""
    match = _record(identity_candidate)
    if match.get("status") != "IDENTITY_MATCH_CANDIDATE":
        raise ValueError("Only unambiguous identity match candidates can be assessed")
    pipeline = match.get("pipeline")
    if pipeline not in _PATTERNS:
        raise ValueError("Unsupported identity/activity pipeline")
    title = match.get("title")
    summary = match.get("summary", "")
    if not isinstance(title, str) or not title.strip() or not isinstance(summary, str):
        raise ValueError("Identity candidate must contain a title and text summary")
    source_url = match.get("source_url")
    if not isinstance(source_url, str) or not source_url.startswith("https://"):
        raise ValueError("Identity candidate source must be HTTPS")

    haystack = f"{title} {summary}"
    findings = []
    for category, patterns in _PATTERNS[pipeline].items():
        for pattern in patterns:
            for found in re.finditer(pattern, haystack, re.IGNORECASE):
                excerpt = haystack[max(0, found.start() - 100):min(len(haystack), found.end() + 100)]
                prefix = haystack[max(0, found.start() - 70):found.start()]
                if _NEGATION.search(prefix):
                    continue
                findings.append({
                    "activity_category": category,
                    "matched_phrase": found.group(0),
                    "excerpt": excerpt,
                    "start": found.start(),
                    "end": found.end(),
                })

    direct = any(item["activity_category"] in {
        "DIRECT_MARKET_MAKING", "BUSINESS_CRYPTO_PAYMENT_ACTIVITY"
    } for item in findings)
    if direct:
        status = "IDENTITY_AND_ACTIVITY_CANDIDATE"
    elif findings:
        status = "IDENTITY_AND_ACTIVITY_CANDIDATE"
    else:
        status = "IDENTITY_MATCH_WITHOUT_ACTIVITY_CANDIDATE"

    return {
        "record_type": "IDENTITY_AND_ACTIVITY_CONVERGENCE_CANDIDATE",
        "company_id": match.get("company_id"),
        "company_name": match.get("company_name"),
        "signal_id": match.get("signal_id"),
        "pipeline": pipeline,
        "source_url": source_url,
        "identity_match_method": match.get("match_method"),
        "identity_matched_text": match.get("matched_text"),
        "activity_findings": findings,
        "status": status,
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "warnings": [
            "Exact article text matching is a candidate identity signal, not proof the article concerns this company.",
            "Activity phrases do not prove current operations, scale, client activity, payment intent, or revenue.",
            "Publisher ownership and editorial independence are not established by this assessment.",
            "No qualification evidence, hard gates, scores, or submissions are changed.",
        ],
    }
