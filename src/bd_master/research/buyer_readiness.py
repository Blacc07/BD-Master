"""Transparent seven-dimension public buyer-readiness evidence profile.

This is a completeness/evidence view, not a probability, buyer-intent score or
qualification decision. No competitor weights or undisclosed cutoffs are copied.
"""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlparse

DIMENSION_PATTERNS = {
    "investors_raise": r"\b(?:investors?|backed by|funding round|raised \$|series [a-f]|seed round|strategic investment)\b",
    "tokenomics": r"\b(?:tokenomics|token allocation|total supply|circulating supply|vesting schedule|token distribution)\b",
    "fdv": r"\b(?:FDV|fully diluted valuation)\b",
    "compliance_team": r"\b(?:compliance|regulatory|AML|KYC|legal counsel|security audit|audited by|founder|team|leadership|advisor)\b",
    "market_maker_readiness": r"\b(?:market maker|market making|liquidity provider|exchange listing|listing partner)\b",
    "budget": r"\b(?:budget of|budget:|allocated \$|market making budget|liquidity budget|procurement budget)\b",
    "community_usage": r"\b(?:active users|monthly active users|daily active users|transactions per day|monthly transactions|community members)\b",
}
DIMENSIONS = tuple(DIMENSION_PATTERNS)


def assess_buyer_readiness(pages: list[dict] | None = None) -> dict:
    """Extract exact, unreviewed page excerpts for seven readiness dimensions."""
    if pages is None:
        pages = []
    if not isinstance(pages, list):
        raise ValueError("pages must be a list")
    evidence = {name: [] for name in DIMENSIONS}
    for page in pages:
        if not isinstance(page, dict):
            continue
        text = page.get("text") or page.get("extracted_text")
        source_url = page.get("source_url")
        retrieved_at = page.get("retrieved_at")
        if not isinstance(text, str) or not isinstance(source_url, str) or not isinstance(retrieved_at, str):
            continue
        parsed_url = urlparse(source_url)
        try:
            valid_port = parsed_url.port in (None, 443)
            timestamp = datetime.fromisoformat(retrieved_at.replace("Z", "+00:00"))
        except ValueError:
            continue
        if (parsed_url.scheme != "https" or not parsed_url.hostname
                or parsed_url.username or parsed_url.password or not valid_port
                or timestamp.tzinfo is None or timestamp.utcoffset() is None):
            continue
        for dimension, pattern in DIMENSION_PATTERNS.items():
            for match in re.finditer(pattern, text[:1_000_000], re.IGNORECASE):
                excerpt = " ".join(text[max(0, match.start() - 160):match.end() + 220].split())[:600]
                row = {
                    "excerpt": excerpt,
                    "source_url": source_url,
                    "published_at": page.get("published_at"),
                    "retrieved_at": retrieved_at,
                    "review_status": "UNREVIEWED",
                    "qualification_effect": "NONE",
                }
                if row not in evidence[dimension]:
                    evidence[dimension].append(row)
                if len(evidence[dimension]) >= 5:
                    break
    dimensions = {
        name: {
            "status": "OBSERVED_UNREVIEWED" if evidence[name] else "UNKNOWN",
            "evidence_count": len(evidence[name]),
            "evidence": evidence[name],
        }
        for name in DIMENSIONS
    }
    return {
        "record_type": "PUBLIC_BUYER_READINESS_EVIDENCE_PROFILE",
        "dimensions": dimensions,
        "dimensions_observed": sum(bool(evidence[name]) for name in DIMENSIONS),
        "dimensions_unknown": sum(not evidence[name] for name in DIMENSIONS),
        "overall_score": None,
        "weights": None,
        "cutoff": None,
        "interpretation": (
            "Seven public-readiness dimensions are shown independently. "
            "Unknown means not observed in reviewed public pages, not that the "
            "project lacks the capability, funding, budget or activity."
        ),
        "qualification_effect": "NONE",
        "outreach_authorized": False,
    }
