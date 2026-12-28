"""Compare external article payment claims with first-party claims conservatively."""
from __future__ import annotations

from datetime import datetime
import hashlib
import re
from urllib.parse import urlparse

from bd_master.research.crypto_payment_metric_claims import extract_crypto_payment_metric_claims
from bd_master.research.source_independence import assess_source_independence
from bd_master.research.article_similarity import content_shingles, compare_article_text


def _host(url: str) -> str:
    parsed = urlparse(url)
    try:
        standard_port = parsed.port in (None, 443)
    except ValueError:
        standard_port = False
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or not standard_port):
        raise ValueError("External article and official website must be standard-port HTTPS")
    return parsed.hostname.lower().removeprefix("www.").rstrip(".")


def _same_site(left: str, right: str) -> bool:
    return left == right or left.endswith("." + right) or right.endswith("." + left)


def assess_external_payment_claims(
    company: dict,
    official_website: str,
    article_observation: dict,
    first_party_claim_records: list[dict] | None = None,
    prior_external_candidates: list[dict] | None = None,
    known_affiliated_domains: list[str] | None = None,
) -> dict:
    """Extract explicit article claims only after exact company identity is present."""
    if not isinstance(company, dict) or not isinstance(company.get("name"), str):
        raise ValueError("Company name is required")
    official_host = _host(official_website)
    source_url = article_observation.get("source_url") if isinstance(article_observation, dict) else None
    source_host = _host(source_url) if isinstance(source_url, str) else ""
    if _same_site(source_host, official_host):
        raise ValueError("External corroboration requires a different publisher domain")
    title = article_observation.get("page_title")
    text = article_observation.get("extracted_text")
    if not isinstance(title, str) or not title.strip() or not isinstance(text, str) or not text.strip():
        raise ValueError("External article title and extracted text are required")

    company_name = " ".join(company["name"].split())
    import re
    name_match = (
        len(company_name) >= 6 and len(company_name.split()) >= 2
        and bool(re.search(r"(?<![\w])" + re.escape(company_name) + r"(?![\w])",
                           text, re.IGNORECASE))
    )
    domain_match = bool(re.search(
        r"(?<![A-Za-z0-9.-])" + re.escape(official_host) + r"(?![A-Za-z0-9.-])",
        text, re.IGNORECASE,
    ))
    if not name_match and not domain_match:
        raise ValueError("External article does not explicitly identify the exact company name or official domain")

    observation = {
        "purpose": "company",
        "source_url": source_url,
        "page_title": title,
        "extracted_text": text,
        "retrieved_at": article_observation.get("retrieved_at"),
        "status": "UNREVIEWED",
        "qualification_effect": "NONE",
    }
    extracted = extract_crypto_payment_metric_claims(
        observation, official_website=source_url,
    )
    prior = first_party_claim_records or []
    normalized_text = re.sub(r"\s+", " ", text).strip().casefold()
    content_fingerprint = hashlib.sha256(normalized_text.encode("utf-8")).hexdigest()
    prior_shingles = [
        stored.get("content_shingles") for record in (prior_external_candidates or [])
        if isinstance(record, dict)
        for stored in [record.get("candidate", record)]
        if isinstance(stored, dict) and isinstance(stored.get("content_shingles"), list)
        and stored.get("content_shingles")
    ]
    similarity = compare_article_text(text, prior_shingles)
    duplicate_records = []
    for record in prior_external_candidates or []:
        stored = record.get("candidate", record) if isinstance(record, dict) else {}
        if (not isinstance(stored, dict)
                or stored.get("content_fingerprint") != content_fingerprint
                or stored.get("source_url") == source_url):
            continue
        duplicate_records.append({
            "corroboration_id": record.get("corroboration_id") if isinstance(record, dict) else None,
            "publisher_domain": stored.get("publisher_domain", ""),
        })
    same_publisher_duplicates = [
        item for item in duplicate_records
        if _same_site(item["publisher_domain"], source_host)
    ]
    cross_publisher_duplicates = [
        item for item in duplicate_records
        if item not in same_publisher_duplicates
    ]
    duplicate_ids = [
        item["corroboration_id"] for item in duplicate_records
        if isinstance(item.get("corroboration_id"), int)
    ]
    independence = assess_source_independence(
        source_url,
        official_website,
        prior_source_urls=[
            (item.get("candidate", item) if isinstance(item, dict) else {}).get("publisher_domain", "")
            for item in (prior_external_candidates or [])
            if isinstance(item, dict)
            and isinstance((item.get("candidate", item) if isinstance(item, dict) else {}).get("publisher_domain"), str)
            and (item.get("candidate", item) if isinstance(item, dict) else {}).get("publisher_domain")
        ],
        known_affiliated_domains=known_affiliated_domains,
        source_text=text,
        prior_content_fingerprints=[
            (item.get("candidate", item) if isinstance(item, dict) else {}).get("content_fingerprint")
            for item in (prior_external_candidates or [])
            if isinstance(item, dict)
            and (item.get("candidate", item) if isinstance(item, dict) else {}).get("content_fingerprint")
        ],
    )
    candidates = []
    for claim in extracted["claims"]:
        matches = []
        for record in prior:
            stored = record.get("claim", {}) if isinstance(record, dict) else {}
            same_period = (
                stored.get("reporting_period_status", "NOT_STATED")
                == claim.get("reporting_period_status", "NOT_STATED")
                and stored.get("reporting_period_text") == claim.get("reporting_period_text")
            )
            if (
                stored.get("claim_type") == claim["claim_type"]
                and stored.get("normalized_numeric_value") == claim["normalized_numeric_value"]
                and stored.get("unit") == claim["unit"]
                and same_period
            ):
                matches.append(record.get("claim_id"))
        explicit_period = claim.get("reporting_period_status") == "EXPLICIT"
        candidates.append({
            **claim,
            "first_party_claim_match_status": (
                "EXACT_AMOUNT_UNIT_AND_EXPLICIT_PERIOD_MATCH_CANDIDATE"
                if matches and explicit_period else
                "EXACT_AMOUNT_AND_UNIT_MATCH_PERIOD_UNRESOLVED"
                if matches else "NO_EXACT_AMOUNT_UNIT_AND_PERIOD_MATCH"
            ),
            "corroboration_status": (
                "DUPLICATE_CONTENT_NOT_INDEPENDENT"
                if duplicate_records else
                "EXTERNAL_CLAIM_MATCHES_FIRST_PARTY_CLAIM"
                if matches and explicit_period else
                "AMOUNT_MATCH_PERIOD_UNRESOLVED"
                if matches else "EXTERNAL_CLAIM_NO_EXACT_FIRST_PARTY_MATCH"
            ),
            "matching_first_party_claim_ids": [item for item in matches if item is not None],
            "review_status": "UNREVIEWED",
            "qualification_usable": False,
        })

    try:
        retrieved = datetime.fromisoformat(
            article_observation["retrieved_at"].replace("Z", "+00:00")
        )
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise ValueError("External article retrieval timestamp must be ISO-8601") from exc
    if retrieved.tzinfo is None or retrieved.utcoffset() is None:
        raise ValueError("External article retrieval timestamp must include a timezone")

    return {
        "record_type": "CRYPTO_PAYMENT_EXTERNAL_CORROBORATION_CANDIDATE",
        "company_id": company.get("company_id"),
        "company_name": company_name,
        "company_official_website": official_website,
        "source_url": source_url,
        "publisher_domain": source_host,
        "publisher_domain_differs_from_company": True,
        "identity_match": (
            "EXACT_COMPANY_NAME_AND_DOMAIN" if name_match and domain_match else
            "EXACT_COMPANY_NAME" if name_match else "EXACT_OFFICIAL_DOMAIN"
        ),
        "retrieved_at": retrieved.isoformat(),
        "content_fingerprint": content_fingerprint,
        "content_shingles": content_shingles(text),
        "article_similarity": similarity,
        "article_similarity_is_non_qualifying": True,
        "content_duplicate_status": (
            "EXACT_CROSS_PUBLISHER_DUPLICATE"
            if cross_publisher_duplicates else
            "SAME_PUBLISHER_REPEAT_CONTENT"
            if same_publisher_duplicates else
            "NO_EXACT_DUPLICATE_FOUND"
        ),
        "duplicate_corroboration_ids": duplicate_ids,
        "independence_assessment": independence["relationship_status"],
        "source_provenance": independence,
        "claim_count": len(candidates),
        "claims": candidates,
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "limitations": [
            "A different publisher domain does not prove editorial independence or absence of corporate affiliation.",
            "Exact normalized article-body matches across publishers are treated as duplicate/syndicated content, not independent corroboration.",
            "No exact duplicate found does not establish independence; paraphrased syndication and shared ownership remain possible.",
            "Near-duplicate text similarity is a reuse signal only and cannot establish syndication, ownership, or editorial independence.",
            "Exact company-name/domain mention is candidate identity attribution, not proof the article's claims are accurate.",
            "An exact amount/unit match is not a period match unless both sources explicitly state the same reporting period; unstated periods remain unresolved.",
            "Even an exact amount/unit/period match is a candidate only; scope, currency, methodology and source accuracy still require review.",
            "No numeric claim becomes a verified commercial metric or qualification evidence.",
        ],
    }
