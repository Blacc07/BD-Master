"""Compare external article payment claims with first-party claims conservatively."""
from __future__ import annotations

from datetime import datetime
from urllib.parse import urlparse

from bd_master.research.crypto_payment_metric_claims import extract_crypto_payment_metric_claims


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
    candidates = []
    for claim in extracted["claims"]:
        matches = []
        for record in prior:
            stored = record.get("claim", {}) if isinstance(record, dict) else {}
            if (
                stored.get("claim_type") == claim["claim_type"]
                and stored.get("normalized_numeric_value") == claim["normalized_numeric_value"]
                and stored.get("unit") == claim["unit"]
            ):
                matches.append(record.get("claim_id"))
        candidates.append({
            **claim,
            "corroboration_status": (
                "EXTERNAL_CLAIM_MATCHES_FIRST_PARTY_CLAIM"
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
        "claim_count": len(candidates),
        "claims": candidates,
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "limitations": [
            "A different publisher domain does not prove editorial independence or absence of corporate affiliation.",
            "Exact company-name/domain mention is candidate identity attribution, not proof the article's claims are accurate.",
            "An exact numeric match is corroboration candidate only; reporting period, scope, currency and methodology still require review.",
            "No numeric claim becomes a verified commercial metric or qualification evidence.",
        ],
    }
