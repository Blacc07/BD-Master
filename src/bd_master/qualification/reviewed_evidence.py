"""Build conservative automated-decision inputs from explicitly stored evidence.

This adapter consumes only pipeline-scoped evidence rows entered through the
reviewed evidence workflow. Candidate observations and discovery signals are
intentionally not queried here.
"""
from __future__ import annotations

from urllib.parse import urlparse

from bd_master.qualification.decision import PIPELINE_CHECKS


IDENTITY_CLAIM = "company_identity_and_first_party_presence"
CHECK_CLAIMS = {
    "market_making_hft": {
        "token_or_entity_identity_verified": IDENTITY_CLAIM,
        "active_market_activity": "market_making_or_hft_activity",
        "professional_market_presence": "institutional_or_professional_presence",
        "commercial_capacity": "commercial_capacity",
    },
    "crypto_payments": {
        "operational_business": "operational_business",
        "genuine_payment_use_case": "crypto_payment_product_or_infrastructure",
        "business_customer_or_merchant_focus": "business_customer_or_merchant_focus",
        "commercial_capacity": "commercial_capacity",
    },
}


def _same_official_domain(source_url: str, website: str) -> bool:
    source = urlparse(source_url)
    official = urlparse(website)
    if source.scheme != "https" or official.scheme != "https":
        return False
    if not source.hostname or not official.hostname or source.username or source.password:
        return False
    source_host = source.hostname.lower().removeprefix("www.")
    official_host = official.hostname.lower().removeprefix("www.")
    return source_host == official_host or source_host.endswith("." + official_host)


def build_reviewed_evidence_payload(
    repository,
    company_id: str,
    pipeline: str,
    commercial_metrics: dict,
) -> dict:
    """Build decision inputs without promoting unreviewed observations into evidence."""
    if pipeline not in PIPELINE_CHECKS:
        raise ValueError(f"Unsupported pipeline: {pipeline}")
    if not isinstance(commercial_metrics, dict):
        raise ValueError("commercial_metrics must be a JSON object")
    company = repository.get_company(company_id)
    rows = repository.list_pipeline_evidence(company_id, pipeline)

    evidence = []
    for row in rows:
        source_url = row["source_url"]
        parsed = urlparse(source_url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            continue
        evidence.append({
            "source_name": row["source_name"],
            "source_url": source_url,
            "observed_at": row["observed_at"],
            "excerpt": row["excerpt"],
            "source_reliability": float(row["confidence"]),
            "claim": row["claim"],
        })

    claims = {item["claim"] for item in evidence}
    identity_records = [
        item for item in evidence
        if item["claim"] == IDENTITY_CLAIM
        and _same_official_domain(item["source_url"], company["website"])
    ]
    identity_status = "VERIFIED" if identity_records else "UNKNOWN"

    hard_checks = {}
    mapping = CHECK_CLAIMS[pipeline]
    for check_name in PIPELINE_CHECKS[pipeline]:
        claim = mapping[check_name]
        if check_name == "token_or_entity_identity_verified":
            hard_checks[check_name] = "PASS" if identity_records else "UNKNOWN"
        else:
            hard_checks[check_name] = "PASS" if claim in claims else "UNKNOWN"

    return {
        "company_id": company_id,
        "pipeline": pipeline,
        "identity_status": identity_status,
        "identity_invalid_definitive": False,
        "hard_checks": hard_checks,
        "commercial_metrics": commercial_metrics,
        "evidence": evidence,
        "unavailable_sources": [],
        "retry_count": 0,
    }
