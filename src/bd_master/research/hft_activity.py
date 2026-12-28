"""Extract attributable HFT/market-making activity candidates from stored first-party pages.

This is a research signal generator, not a qualification adapter. All findings
remain unreviewed and non-qualifying until independently assessed.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse


# Ordered, explicit phrases. General electronic/algorithmic trading is deliberately
# kept separate from direct market-making/liquidity-provision disclosures.
_PATTERNS = {
    "MARKET_MAKING": (
        r"\bmarket[ -]making\b", r"\bmarket[ -]maker\b",
        r"\bmake markets? in\b", r"\bmaking markets? in\b",
    ),
    "LIQUIDITY_PROVISION": (
        r"\bliquidity provider\b", r"\bprovide liquidity\b",
        r"\bproviding liquidity\b", r"\bliquidity provision\b",
    ),
    "PROPRIETARY_TRADING": (
        r"\bproprietary trading\b", r"\bprop trading\b",
        r"\btrades? on its own account\b",
    ),
    "ELECTRONIC_TRADING": (
        r"\belectronic trading\b", r"\balgorithmic trading\b",
        r"\bautomated trading\b",
    ),
    "HIGH_FREQUENCY_TRADING": (
        r"\bhigh[ -]frequency trading\b", r"\bHFT\b",
    ),
}
_DIRECT = {"MARKET_MAKING", "LIQUIDITY_PROVISION"}
_NEGATION = re.compile(
    r"\b(?:not|never|does not|do not|doesn't|don't|no longer|ceased|stopped)\b"
    r"(?:\W+\w+){0,5}\W*$",
    re.IGNORECASE,
)


def _official_host(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("First-party HFT source must be a credential-free HTTPS URL")
    if parsed.port not in (None, 443):
        raise ValueError("First-party HFT source must use standard HTTPS port")
    return parsed.hostname.lower().removeprefix("www.").rstrip(".")


def _same_site(host: str, official: str) -> bool:
    host = host.lower().removeprefix("www.").rstrip(".")
    return host == official or host.endswith("." + official)


def assess_hft_first_party_observation(
    observation: dict,
    *,
    official_website: str,
    max_findings: int = 20,
) -> dict:
    """Find explicit HFT/market-activity language in one stored official page.

    Required observation fields: purpose, source_url, page_title, extracted_text,
    retrieved_at, status. The page must already be stored as UNREVIEWED.
    """
    if not isinstance(observation, dict):
        raise ValueError("Observation must be an object")
    official = _official_host(official_website)
    source_url = observation.get("source_url")
    host = _official_host(source_url) if isinstance(source_url, str) else ""
    if not _same_site(host, official):
        raise ValueError("Observation source must belong to the recorded official website")
    if observation.get("status") != "UNREVIEWED":
        raise ValueError("Only UNREVIEWED stored first-party observations are accepted")
    if observation.get("qualification_effect") not in (None, "NONE"):
        raise ValueError("Observation with a qualification effect cannot be assessed here")
    if observation.get("purpose") not in {"company", "product", "institutional", "team", "leadership", "market_activity"}:
        raise ValueError("Unsupported first-party observation purpose")
    title = observation.get("page_title")
    text = observation.get("extracted_text")
    retrieved_at = observation.get("retrieved_at")
    if not isinstance(title, str) or not isinstance(text, str) or not text.strip():
        raise ValueError("Observation must contain a page title and extracted text")
    if not isinstance(retrieved_at, str) or not retrieved_at.strip():
        raise ValueError("Observation retrieval timestamp is required")
    if not isinstance(max_findings, int) or not 1 <= max_findings <= 100:
        raise ValueError("max_findings must be between 1 and 100")

    findings = []
    seen = set()
    for category, patterns in _PATTERNS.items():
        for pattern in patterns:
            for match in re.finditer(pattern, text, re.IGNORECASE):
                start, end = match.span()
                # Keep a short, exact source excerpt around the match.
                left = max(0, start - 180)
                right = min(len(text), end + 180)
                excerpt = " ".join(text[left:right].split())
                prefix = text[max(0, start - 100):start]
                if _NEGATION.search(prefix):
                    continue
                key = (category, start, end)
                if key in seen:
                    continue
                seen.add(key)
                findings.append({
                    "activity_category": category,
                    "activity_phrase": match.group(0),
                    "excerpt": excerpt,
                    "character_start": start,
                    "character_end": end,
                    "direct_market_making_language": category in _DIRECT,
                    "review_status": "UNREVIEWED",
                    "qualification_usable": False,
                })
                if len(findings) >= max_findings:
                    break
            if len(findings) >= max_findings:
                break
        if len(findings) >= max_findings:
            break

    direct = any(item["direct_market_making_language"] for item in findings)
    return {
        "record_type": "FIRST_PARTY_HFT_ACTIVITY_CANDIDATE",
        "source_url": source_url,
        "page_title": title,
        "retrieved_at": retrieved_at,
        "finding_count": len(findings),
        "findings": findings,
        "direct_market_making_language_found": direct,
        "assessment": (
            "DIRECT_ACTIVITY_LANGUAGE_CANDIDATE" if direct else
            "RELATED_TRADING_LANGUAGE_ONLY" if findings else
            "NO_EXPLICIT_ACTIVITY_LANGUAGE_FOUND"
        ),
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "warnings": [
            "Keyword matches are candidate evidence, not proof of current operations, scale, client activity, or market-making mandate.",
            "Proprietary, electronic, algorithmic, and high-frequency trading language alone does not establish market-making activity.",
            "Absence of a phrase is not evidence that the company does not perform the activity.",
            "No token, exchange, or third-party trading activity is attributed to the company.",
            "This assessment does not change qualification scores or hard-gate decisions.",
        ],
    }
