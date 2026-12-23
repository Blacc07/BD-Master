"""Exact, conservative identity matching for unlinked RSS discovery signals.

These records are identity-match candidates only. They never promote signals,
create companies, or enter qualification evidence.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse


def _domain(website: str) -> str:
    parsed = urlparse(website)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Company website must be a credential-free HTTPS URL")
    return parsed.hostname.lower().removeprefix("www.")


def _exact_phrase(text: str, phrase: str) -> bool:
    escaped = re.escape(" ".join(phrase.split()))
    return bool(re.search(r"(?<![\w])" + escaped + r"(?![\w])", text, re.IGNORECASE))


def match_signal_to_companies(signal: dict, companies: list[dict]) -> list[dict]:
    """Return only exact domain/name candidates; no fuzzy or inferred matching."""
    if not isinstance(signal, dict) or not isinstance(signal.get("title"), str):
        raise ValueError("Discovery signal requires a title")
    if signal.get("pipeline") not in {"market_making_hft", "crypto_payments"}:
        raise ValueError("Unsupported discovery pipeline")
    article = signal.get("article_url")
    parsed = urlparse(article) if isinstance(article, str) else None
    if not parsed or parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Discovery article must be a credential-free HTTPS URL")
    text = " ".join((signal.get("title") or "", signal.get("summary") or ""))
    matches = []
    for company in companies:
        if not isinstance(company.get("name"), str) or not isinstance(company.get("website"), str):
            continue
        domain = _domain(company["website"])
        domain_mentioned = _exact_phrase(text, domain)
        # Name matching requires a full multi-word legal/trading name. Short or
        # single-token names are too collision-prone for unattended attribution.
        name = " ".join(company["name"].split())
        name_eligible = len(name) >= 6 and len(name.split()) >= 2
        name_mentioned = name_eligible and _exact_phrase(text, name)
        if domain_mentioned:
            method = "EXACT_OFFICIAL_DOMAIN_MENTION"
        elif name_mentioned:
            method = "EXACT_COMPANY_NAME_MENTION"
        else:
            continue
        matches.append({
            "company_id": company["company_id"],
            "company_name": company["name"],
            "company_domain": domain,
            "signal_id": signal["signal_id"],
            "pipeline": signal["pipeline"],
            "source_url": article,
            "match_method": method,
            "matched_text": domain if domain_mentioned else name,
            "title": signal["title"],
            "summary": signal.get("summary") or "",
            "published_at": signal.get("published_at"),
            "observed_at": signal.get("observed_at"),
            "status": "IDENTITY_MATCH_CANDIDATE",
            "review_status": "UNREVIEWED",
            "qualification_usable": False,
            "warnings": [
                "Exact text matching is a candidate identity signal, not proof the article is about this company.",
                "No fuzzy matching, company creation, signal promotion, or qualification change is performed.",
            ],
        })
    name_only = [m for m in matches if m["match_method"] == "EXACT_COMPANY_NAME_MENTION"]
    if len(name_only) > 1:
        for item in name_only:
            item["status"] = "AMBIGUOUS_IDENTITY_CANDIDATE"
            item["warnings"].append("The exact company name matches multiple registered companies.")
    return matches
