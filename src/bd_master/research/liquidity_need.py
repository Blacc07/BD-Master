"""Candidate-only extraction of market-quality and venue-expansion observations.

This module does not look for external provider requests or procurement intent.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse


_PATTERNS = {
    "LIQUIDITY_QUALITY_PROBLEM": (
        r"\bthin liquidity\b",
        r"\blow (?:order[ -]book )?(?:market )?depth\b",
        r"\bwide bid[ -]ask spreads?\b",
        r"\bfragmented liquidity\b",
        r"\bpoor market depth\b",
        r"\bshallow order books?\b",
        r"\bhigh slippage\b",
    ),
    "TOKEN_LAUNCH_OR_LISTING": (
        r"\btoken generation event\b", r"\bTGE\b", r"\btoken launch\b",
        r"\bexchange listing\b", r"\bnew trading pair\b",
        r"\blaunch(?:ing)? (?:our |the )?token\b",
    ),
    "CEX_DEX_VENUE_EXPANSION": (
        r"\bexpand(?:ing)? to (?:new |additional )?(?:CEX|DEX|exchanges|trading venues)\b",
        r"\bmultiple exchange listings\b", r"\badditional trading venues\b",
        r"\bnew liquidity pools?\b",
    ),
}
_NEGATION = re.compile(
    r"\b(?:not|never|does not|do not|doesn't|don't|no longer|ceased|stopped)\b"
    r"(?:\W+\w+){0,5}\W*$", re.IGNORECASE,
)


def detect_liquidity_need_candidate(
    observation: dict, *, official_website: str, max_findings: int = 30,
) -> dict:
    """Extract first-party market-quality and expansion observations for review."""
    if not isinstance(observation, dict):
        raise ValueError("Observation must be an object")

    def host(value):
        parsed = urlparse(value) if isinstance(value, str) else None
        try:
            standard_port = parsed.port in (None, 443) if parsed else False
        except ValueError:
            standard_port = False
        if (parsed is None or parsed.scheme != "https" or not parsed.hostname
                or parsed.username or parsed.password or not standard_port):
            raise ValueError("Market activity source must be standard-port official HTTPS")
        return parsed.hostname.lower().removeprefix("www.").rstrip(".")

    official = host(official_website)
    source = host(observation.get("source_url"))
    if source != official and not source.endswith("." + official):
        raise ValueError("Market activity observation must come from the recorded official website")
    if observation.get("status") != "UNREVIEWED" or observation.get("qualification_effect") not in (None, "NONE"):
        raise ValueError("Only unreviewed, non-qualifying observations are accepted")
    text = observation.get("extracted_text")
    retrieved_at = observation.get("retrieved_at")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Observation requires extracted text")
    if not isinstance(retrieved_at, str) or not retrieved_at.strip():
        raise ValueError("Observation requires a retrieval timestamp")
    if isinstance(max_findings, bool) or not isinstance(max_findings, int) or not 1 <= max_findings <= 100:
        raise ValueError("max_findings must be an integer from 1 to 100")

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
                    "signal_category": category,
                    "signal_phrase": match.group(0),
                    "excerpt": " ".join(text[left:right].split()),
                    "source_url": observation["source_url"],
                    "retrieved_at": retrieved_at,
                    "review_status": "UNREVIEWED",
                    "qualification_usable": False,
                })
                if len(findings) >= max_findings:
                    break
            if len(findings) >= max_findings:
                break
        if len(findings) >= max_findings:
            break

    quality = any(item["signal_category"] == "LIQUIDITY_QUALITY_PROBLEM" for item in findings)
    return {
        "record_type": "FIRST_PARTY_MARKET_ACTIVITY_CANDIDATE",
        "source_url": observation["source_url"],
        "retrieved_at": retrieved_at,
        "finding_count": len(findings),
        "findings": findings,
        "market_quality_concern_observed": quality,
        "status": (
            "MARKET_QUALITY_CONCERN_REQUIRES_MARKET_DATA_CORROBORATION" if quality else
            "MARKET_ACTIVITY_OBSERVED_REQUIRES_REVIEW" if findings else
            "NO_RELEVANT_MARKET_ACTIVITY_FOUND"
        ),
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "qualification_effect": "NONE",
        "warnings": [
            "Market-quality phrases are company statements, not measured market data.",
            "Corroborate exact asset, pair, venue, depth, spread, slippage and observation window.",
            "Token launches and venue expansion are activity signals, not evidence of a liquidity weakness.",
            "No provider request or buyer intent is inferred.",
        ],
    }
