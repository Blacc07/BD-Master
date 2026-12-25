"""Conservative external-article corroboration candidates for HFT activity.

Requires exact company attribution and explicit activity wording. A different
publisher domain is not proof of editorial independence; records remain
unreviewed and cannot enter qualification evidence or scoring.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import re
from urllib.parse import urlparse

from bd_master.research.source_independence import assess_source_independence
from bd_master.research.article_similarity import content_shingles, compare_article_text

MAX_ARTICLE_AGE = timedelta(days=90)
FUTURE_CLOCK_SKEW = timedelta(minutes=5)

_PATTERNS = {
    "MARKET_MAKING": (
        r"\bmarket[ -]making\b", r"\bmarket maker\b",
        r"\bliquidity provider\b", r"\bprovide\w* liquidity\b",
        r"\bliquidity provision\b",
    ),
    "HIGH_FREQUENCY_OR_PROPRIETARY_TRADING": (
        r"\bhigh[ -]frequency trading\b", r"\bHFT\b",
        r"\bproprietary trading\b", r"\balgorithmic trading\b",
    ),
    "INSTITUTIONAL_MARKET_ACTIVITY": (
        r"\binstitutional (?:trading|liquidity|clients?)\b",
        r"\bprofessional (?:trading|market participants|counterparties)\b",
    ),
}
_NEGATION = re.compile(
    r"\b(?:not|never|no longer|ceased|stopped|does not|doesn't|do not|don't)\b"
    r"(?:\W+\w+){0,5}\W*$", re.IGNORECASE,
)


def _host(url: str) -> str:
    parsed = urlparse(url)
    try:
        standard_port = parsed.port in (None, 443)
    except ValueError:
        standard_port = False
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or not standard_port):
        raise ValueError("Article and company URLs must be credential-free standard-port HTTPS")
    return parsed.hostname.lower().removeprefix("www.").rstrip(".")


def _timestamp(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Article retrieval timestamp must be timezone-aware ISO-8601")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Article retrieval timestamp must be timezone-aware ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Article retrieval timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def _company_mentioned(name: str, text: str) -> bool:
    normalized = " ".join(name.casefold().split())
    return bool(
        len(normalized) >= 6 and len(normalized.split()) >= 2
        and re.search(r"(?<![\w])" + re.escape(normalized) + r"(?![\w])",
                      " ".join(text.casefold().split()))
    )


def _extract_activity(text: str) -> list[dict]:
    found = []
    for category, patterns in _PATTERNS.items():
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if not match:
                continue
            prefix = text[max(0, match.start() - 100):match.start()]
            if _NEGATION.search(prefix):
                continue
            found.append({
                "claim_category": category,
                "matched_phrase": match.group(0),
                "excerpt": " ".join(text[max(0, match.start()-180):match.end()+180].split()),
                "review_status": "UNREVIEWED",
                "qualification_usable": False,
            })
            break
    return found


def assess_hft_external_article(
    company: dict,
    official_website: str,
    article_observation: dict,
    *,
    prior_source_urls: list[str] | None = None,
    known_affiliated_domains: list[str] | None = None,
    prior_content_fingerprints: list[str] | None = None,
    prior_content_shingles: list[list[str]] | None = None,
    as_of: datetime | None = None,
) -> dict:
    """Create an external activity corroboration candidate; never assert truth."""
    if not isinstance(company, dict) or not isinstance(company.get("name"), str):
        raise ValueError("Company name is required")
    official_host = _host(official_website)
    if not isinstance(article_observation, dict):
        raise ValueError("Article observation is required")
    source_url = article_observation.get("source_url")
    publisher = _host(source_url) if isinstance(source_url, str) else ""
    if publisher == official_host or publisher.endswith("." + official_host) or official_host.endswith("." + publisher):
        raise ValueError("External corroboration requires a publisher domain separate from the company")
    title = article_observation.get("page_title")
    body = article_observation.get("extracted_text")
    if not isinstance(title, str) or not title.strip() or not isinstance(body, str) or not body.strip():
        raise ValueError("Article title and extracted text are required")
    retrieved = _timestamp(article_observation.get("retrieved_at", ""))
    now = as_of or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    now = now.astimezone(timezone.utc)
    if retrieved > now + FUTURE_CLOCK_SKEW:
        raise ValueError("Article retrieval timestamp is materially in the future")
    published_value = article_observation.get("published_at")
    if published_value is None or published_value == "":
        published = None
        freshness = "UNKNOWN"
    else:
        published = _timestamp(published_value)
        if published > now + FUTURE_CLOCK_SKEW:
            raise ValueError("Article publication timestamp is materially in the future")
        freshness = "FRESH" if now - published <= MAX_ARTICLE_AGE else "STALE"
    combined = title + " " + body
    name_match = _company_mentioned(company["name"], combined)
    official_domain_match = bool(re.search(
        r"(?<![A-Za-z0-9.-])" + re.escape(official_host) + r"(?![A-Za-z0-9.-])",
        combined, re.IGNORECASE,
    ))
    if not name_match and not official_domain_match:
        raise ValueError("Article must explicitly identify the exact company name or official domain")
    claims = _extract_activity(combined) if freshness == "FRESH" else []
    provenance = assess_source_independence(
        source_url, official_website,
        prior_source_urls=prior_source_urls,
        known_affiliated_domains=known_affiliated_domains,
        source_text=body,
        prior_content_fingerprints=prior_content_fingerprints,
    )
    non_independent = provenance["relationship_status"] in {
        "SAME_COMPANY_DOMAIN", "KNOWN_AFFILIATED_DOMAIN",
        "SAME_PUBLISHER_DOMAIN", "DUPLICATE_CONTENT_ACROSS_DOMAINS",
    }
    status = (
        "STALE_ARTICLE" if freshness == "STALE" else
        "PUBLICATION_DATE_UNKNOWN" if freshness == "UNKNOWN" else
        "NON_INDEPENDENT_SOURCE" if non_independent else
        "EXTERNAL_HFT_ACTIVITY_CANDIDATE" if claims else
        "NO_EXPLICIT_HFT_ACTIVITY_MATCH"
    )
    fingerprint = hashlib.sha256(re.sub(r"\s+", " ", body).strip().casefold().encode("utf-8")).hexdigest()
    similarity = compare_article_text(body, prior_content_shingles or [])
    return {
        "record_type": "HFT_EXTERNAL_CORROBORATION_CANDIDATE",
        "company_id": company.get("company_id"),
        "company_name": company["name"],
        "company_official_website": official_website,
        "source_url": source_url,
        "publisher_domain": publisher,
        "retrieved_at": retrieved.isoformat(),
        "published_at": published.isoformat() if published else None,
        "freshness": freshness,
        "identity_match": "EXACT_COMPANY_NAME_AND_DOMAIN" if name_match and official_domain_match else
                          "EXACT_COMPANY_NAME" if name_match else "EXACT_OFFICIAL_DOMAIN",
        "content_fingerprint": fingerprint,
        "content_shingles": content_shingles(body),
        "article_similarity": similarity,
        "article_similarity_is_non_qualifying": True,
        "source_provenance": provenance,
        "independence_assessment": provenance["relationship_status"],
        "activity_claims": claims,
        "claim_count": len(claims),
        "status": status,
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "limitations": [
            "Exact company mention is candidate attribution, not proof that every article statement refers to the company.",
            "A different domain does not prove different ownership or editorial independence.",
            "Article wording is not proof of current operations, trading volume, liquidity, customers, or commercial capacity.",
            "Stale articles are retained as stale candidates and cannot support current activity.",
            "No claim enters qualification evidence, hard gates, scoring, or submissions.",
            "Text similarity is a possible content-reuse signal only; it does not establish syndication, ownership, or editorial independence.",
        ],
    }



def classify_external_corroboration_candidate(candidate: dict, *, publisher_registry: dict | None = None) -> dict:
    """Apply deterministic triage without asserting publisher independence or promoting evidence.

    Only explicit failure signals are auto-rejected. Otherwise the candidate
    remains quarantined because domain separation and lack of exact duplication
    cannot establish independent ownership/editorial control.
    """
    if not isinstance(candidate, dict):
        raise ValueError("External corroboration candidate must be an object")
    record_type = candidate.get("record_type")
    status = candidate.get("status")
    duplicate_status = candidate.get("content_duplicate_status")
    claims = candidate.get("activity_claims" if record_type == "HFT_EXTERNAL_CORROBORATION_CANDIDATE" else "claims")
    reasons = []
    if record_type == "HFT_EXTERNAL_CORROBORATION_CANDIDATE":
        if status in {"NON_INDEPENDENT_SOURCE", "NO_EXPLICIT_HFT_ACTIVITY_MATCH", "STALE_ARTICLE", "PUBLICATION_DATE_UNKNOWN"}:
            reasons.append("EXPLICIT_HFT_SOURCE_OR_ACTIVITY_FAILURE")
        if candidate.get("freshness") in {"STALE", "UNKNOWN"}:
            reasons.append("PUBLICATION_NOT_CURRENTLY_VERIFIABLE")
    elif record_type == "CRYPTO_PAYMENT_EXTERNAL_CORROBORATION_CANDIDATE":
        if duplicate_status in {"EXACT_CROSS_PUBLISHER_DUPLICATE", "SAME_PUBLISHER_REPEAT_CONTENT"}:
            reasons.append("DUPLICATED_OR_REPEATED_ARTICLE_CONTENT")
    else:
        raise ValueError("Unsupported external corroboration record type")
    if not isinstance(claims, list) or not claims:
        reasons.append("NO_EXPLICIT_CLAIM_EXTRACTED")
    if publisher_registry is None:
        from bd_master.research.publisher_registry import load_default_publisher_registry
        publisher_registry = load_default_publisher_registry()
    from bd_master.research.publisher_registry import compare_publishers, lookup_publisher
    publisher = lookup_publisher(
        publisher_registry,
        candidate.get("publisher_domain") or (
            urlparse(candidate.get("source_url", "")).hostname
            if isinstance(candidate.get("source_url"), str) else None
        ),
    )
    related_domains = candidate.get("related_publisher_domains", [])
    if not isinstance(related_domains, list) or any(
        not isinstance(value, str) for value in related_domains
    ):
        raise ValueError("related_publisher_domains must be a list of domains")
    publisher_relationships = [
        compare_publishers(publisher_registry, candidate.get("publisher_domain") or (
            urlparse(candidate.get("source_url", "")).hostname
            if isinstance(candidate.get("source_url"), str) else ""
        ), related_domain)
        for related_domain in related_domains
    ]
    decision = "AUTO_REJECT" if reasons else "QUARANTINE"
    return {
        "record_type": "EXTERNAL_CORROBORATION_TRIAGE",
        "source_record_type": record_type,
        "decision": decision,
        "reason_codes": reasons if reasons else ["PUBLISHER_INDEPENDENCE_UNVERIFIED"],
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "may_create_evidence": False,
        "may_create_metric": False,
        "publisher_independence_verified": False,
        "publisher_registry_status": "VERIFIED_ENTRY" if publisher else "UNKNOWN",
        "publisher_group_id": publisher.get("publisher_group_id") if publisher else None,
        "legal_owner_id": publisher.get("legal_owner_id") if publisher else None,
        "editorial_control_id": publisher.get("editorial_control_id") if publisher else None,
        "publisher_registry_evidence_urls": publisher.get("evidence_urls", []) if publisher else [],
        "publisher_registry_verified_at": publisher.get("verified_at") if publisher else None,
        "registry_is_attribution_only": True,
        "publisher_relationships": publisher_relationships,
        "publisher_relationships_are_non_qualifying": True,
        "policy": "deterministic_fail_closed_v1",
    }
