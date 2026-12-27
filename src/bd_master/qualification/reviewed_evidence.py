"""Build conservative automated-decision inputs from explicitly stored evidence.

This adapter consumes only pipeline-scoped evidence rows entered through the
reviewed evidence workflow. Candidate observations and discovery signals are
intentionally not queried here.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import sqlite3
from urllib.parse import urlparse

from bd_master.qualification.decision import METRIC_EVIDENCE_CLAIMS, PIPELINE_CHECKS


IDENTITY_CLAIM = "company_identity_and_first_party_presence"
MAX_METRIC_AGE_DAYS = 90
MAX_EVIDENCE_AGE_DAYS = {
    IDENTITY_CLAIM: 365,
    "market_making_or_hft_activity": 90,
    "buying_signals": 90,
    "institutional_or_professional_presence": 180,
    "operational_business": 180,
    "crypto_payment_product_or_infrastructure": 90,
    "verified_payment_activity": 90,
    "business_customer_or_merchant_focus": 180,
    "commercial_capacity": 180,
}
DEFAULT_EVIDENCE_AGE_DAYS = 180
FUTURE_CLOCK_SKEW = timedelta(minutes=5)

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
    if (not source.hostname or not official.hostname
            or source.username or source.password or official.username or official.password):
        return False
    try:
        if source.port not in (None, 443) or official.port not in (None, 443):
            return False
    except ValueError:
        return False
    source_host = source.hostname.lower().removeprefix("www.")
    official_host = official.hostname.lower().removeprefix("www.")
    return source_host == official_host or source_host.endswith("." + official_host)


def _timestamp(value: str) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _freshness(value: str, *, now: datetime, max_age_days: int) -> tuple[bool, str | None]:
    observed = _timestamp(value)
    if observed is None:
        return False, "MISSING_OR_INVALID_TIMEZONE_AWARE_TIMESTAMP"
    if observed > now + FUTURE_CLOCK_SKEW:
        return False, "OBSERVATION_TIMESTAMP_IN_FUTURE"
    if now - observed > timedelta(days=max_age_days):
        return False, "OBSERVATION_EXCEEDS_MAXIMUM_AGE"
    return True, None




def _protected_specialized_evidence_ids(repository, company_id: str) -> set[int]:
    """Return evidence IDs backed by protected first-party or HFT review outbox events."""
    try:
        with repository._connect() as connection:
            rows = connection.execute(
                """SELECT event_type,payload_json FROM audit_outbox_events
                   WHERE entity_type='company' AND entity_id=?
                     AND event_type IN (
                       'pipeline_evidence.created',
                       'first_party_verification.reviewed',
                       'hft_independent_evidence.reviewed',
                       'hft_external_corroboration.reviewed',
                       'crypto_payment_metric_claim.reviewed',
                       'crypto_payment_external_corroboration.reviewed'
                     )""",
                (company_id,),
            ).fetchall()
    except sqlite3.Error:
        return set()
    evidence_ids: set[int] = set()
    for row in rows:
        try:
            payload = json.loads(row["payload_json"])
            details = payload.get("details", {})
            if not isinstance(details, dict):
                continue
            if row["event_type"] == "first_party_verification.reviewed":
                if details.get("decision") != "APPROVE_AS_EVIDENCE":
                    continue
                values = details.get("evidence_ids", [])
                if isinstance(values, list):
                    evidence_ids.update(
                        int(value) for value in values
                        if isinstance(value, int) and not isinstance(value, bool)
                    )
            else:
                value = details.get("evidence_id")
                if isinstance(value, int) and not isinstance(value, bool):
                    evidence_ids.add(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
    return evidence_ids


def _protected_reviewed_metric_ids(repository, company_id: str) -> set[int]:
    """Return metric IDs created by protected reviewer transactions only."""
    try:
        with repository._connect() as connection:
            rows = connection.execute(
                """SELECT payload_json FROM audit_outbox_events
                   WHERE entity_type='company' AND entity_id=?
                     AND event_type IN (
                       'commercial_metric.reviewed',
                       'crypto_payment_metric_claim.reviewed',
                       'hft_external_corroboration.reviewed',
                       'crypto_payment_external_corroboration.reviewed'
                     )""",
                (company_id,),
            ).fetchall()
    except sqlite3.Error:
        return set()
    metric_ids: set[int] = set()
    for row in rows:
        try:
            payload = json.loads(row["payload_json"])
            details = payload.get("details", {})
            value = details.get("metric_id") if isinstance(details, dict) else None
            if isinstance(value, int) and not isinstance(value, bool):
                metric_ids.add(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
    return metric_ids

def _approved_crypto_payment_review_ids(repository, company_id: str) -> tuple[set[int], set[int]]:
    """Fail closed unless evidence and metrics are linked to an approved external review."""
    try:
        with repository._connect() as connection:
            rows = connection.execute(
                """SELECT evidence_id,metric_id
                   FROM crypto_payment_external_corroboration_reviews
                   WHERE company_id=? AND decision='APPROVE_AS_METRIC'
                     AND evidence_id IS NOT NULL AND metric_id IS NOT NULL""",
                (company_id,),
            ).fetchall()
    except sqlite3.Error:
        return set(), set()
    return (
        {int(row["evidence_id"]) for row in rows},
        {int(row["metric_id"]) for row in rows},
    )

def build_reviewed_evidence_payload(
    repository,
    company_id: str,
    pipeline: str,
    commercial_metrics: dict,
    *,
    as_of: datetime | None = None,
) -> dict:
    """Build decision inputs from fresh, reviewed evidence; stale facts remain UNKNOWN."""
    if pipeline not in PIPELINE_CHECKS:
        raise ValueError(f"Unsupported pipeline: {pipeline}")
    if not isinstance(commercial_metrics, dict):
        raise ValueError("commercial_metrics must be a JSON object")
    now = as_of or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    now = now.astimezone(timezone.utc)

    company = repository.get_company(company_id)
    rows = repository.list_pipeline_evidence(company_id, pipeline)
    approved_payment_evidence_ids, approved_payment_metric_ids = (
        _approved_crypto_payment_review_ids(repository, company_id)
        if pipeline == "crypto_payments" else (set(), set())
    )
    protected_specialized_evidence_ids = _protected_specialized_evidence_ids(
        repository, company_id,
    )
    protected_metric_ids = _protected_reviewed_metric_ids(repository, company_id)
    evidence = []
    stale_evidence = []
    all_https_urls = set()
    fresh_https_urls = set()

    for row in rows:
        source_url = row["source_url"]
        claim = row["claim"]
        if (claim == IDENTITY_CLAIM
                and int(row.get("evidence_id", -1)) not in protected_specialized_evidence_ids):
            stale_evidence.append({
                "claim": claim, "source_url": source_url,
                "observed_at": row["observed_at"],
                "reason": "MISSING_PROTECTED_FIRST_PARTY_REVIEW_OUTBOX_EVENT",
            })
            continue
        if (pipeline == "market_making_hft"
                and claim in {
                    "company_exchange_account_control",
                    "verified_company_trading_activity",
                }
                and (
                    not row.get("independent_reviewed_by")
                    or not row.get("independent_reviewed_at")
                    or row.get("company_attribution_confirmed") != 1
                    or row.get("claim_attribution_confirmed") != 1
                    or row.get("source_independence_confirmed") != 1
                    or int(row.get("evidence_id", -1)) not in protected_specialized_evidence_ids
                )):
            stale_evidence.append({
                "claim": claim,
                "source_url": source_url,
                "observed_at": row["observed_at"],
                "reason": "MISSING_EXPLICIT_HFT_INDEPENDENT_REVIEW",
            })
            continue
        parsed = urlparse(source_url)
        if claim == "verified_payment_activity" and _same_official_domain(source_url, company["website"]):
            stale_evidence.append({
                "claim": claim,
                "source_url": source_url,
                "observed_at": row["observed_at"],
                "reason": "PAYMENT_ACTIVITY_REQUIRES_EXTERNAL_CORROBORATION",
            })
            continue
        if (pipeline == "crypto_payments" and claim == "verified_payment_activity"
                and int(row.get("evidence_id", -1)) not in approved_payment_evidence_ids):
            stale_evidence.append({
                "claim": claim, "source_url": source_url,
                "observed_at": row["observed_at"],
                "reason": "MISSING_APPROVED_EXTERNAL_PAYMENT_CORROBORATION_REVIEW",
            })
            continue
        if int(row.get("evidence_id", -1)) not in protected_specialized_evidence_ids:
            stale_evidence.append({
                "claim": claim, "source_url": source_url,
                "observed_at": row["observed_at"],
                "reason": "MISSING_PROTECTED_REVIEW_OUTBOX_EVENT",
            })
            continue
        if int(row.get("evidence_id", -1)) not in protected_specialized_evidence_ids:
            stale_evidence.append({
                "claim": claim, "source_url": source_url,
                "observed_at": row["observed_at"],
                "reason": "MISSING_PROTECTED_REVIEW_OUTBOX_EVENT",
            })
            continue
        try:
            standard_port = parsed.port in (None, 443)
        except ValueError:
            standard_port = False
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                or parsed.password or not standard_port):
            continue
        all_https_urls.add(source_url)
        max_age = MAX_EVIDENCE_AGE_DAYS.get(claim, DEFAULT_EVIDENCE_AGE_DAYS)
        is_fresh, reason = _freshness(row["observed_at"], now=now, max_age_days=max_age)
        if not is_fresh:
            stale_evidence.append({
                "claim": claim,
                "source_url": source_url,
                "observed_at": row["observed_at"],
                "max_age_days": max_age,
                "reason": reason,
            })
            continue
        fresh_https_urls.add(source_url)
        evidence.append({
            "source_name": row["source_name"],
            "source_url": source_url,
            "observed_at": row["observed_at"],
            "excerpt": row["excerpt"],
            "source_reliability": float(row["confidence"]),
            "claim": claim,
        })

    stale_metrics = []
    fresh_metrics = {}
    for name, metric in commercial_metrics.items():
        if name not in METRIC_EVIDENCE_CLAIMS[pipeline]:
            stale_metrics.append({
                "metric": name,
                "reason": "UNSUPPORTED_COMMERCIAL_METRIC",
            })
            continue
        if not isinstance(metric, dict):
            stale_metrics.append({
                "metric": name,
                "reason": "INVALID_METRIC_RECORD",
            })
            continue
        metric_id = metric.get("metric_id")
        if (pipeline == "crypto_payments" and name == "payment_activity"
                and int(metric.get("metric_id", -1)) not in approved_payment_metric_ids):
            stale_metrics.append({
                "metric": name, "source_url": metric.get("source_url"),
                "reason": "MISSING_APPROVED_EXTERNAL_PAYMENT_CORROBORATION_REVIEW",
            })
            continue
        if (metric_id is not None and int(metric_id) not in protected_metric_ids):
            stale_metrics.append({
                "metric": name, "source_url": metric.get("source_url"),
                "reason": "MISSING_PROTECTED_REVIEW_OUTBOX_EVENT",
            })
            continue
        if (metric_id is not None and int(metric_id) not in protected_metric_ids):
            stale_metrics.append({
                "metric": name, "source_url": metric.get("source_url"),
                "reason": "MISSING_PROTECTED_REVIEW_OUTBOX_EVENT",
            })
            continue

        source_url = metric.get("source_url")
        parsed_metric_source = urlparse(source_url) if isinstance(source_url, str) else None
        try:
            standard_metric_port = parsed_metric_source.port in (None, 443) if parsed_metric_source else False
        except ValueError:
            standard_metric_port = False
        if (not parsed_metric_source or parsed_metric_source.scheme != "https"
                or not parsed_metric_source.hostname or parsed_metric_source.username
                or parsed_metric_source.password or not standard_metric_port):
            stale_metrics.append({
                "metric": name,
                "source_url": source_url,
                "reason": "INVALID_METRIC_SOURCE_URL",
            })
            continue
        if source_url not in all_https_urls:
            stale_metrics.append({
                "metric": name,
                "source_url": source_url,
                "reason": "METRIC_SOURCE_EVIDENCE_MISSING",
            })
            continue
        if source_url not in fresh_https_urls:
            stale_metrics.append({
                "metric": name,
                "source_url": source_url,
                "reason": "METRIC_SOURCE_EVIDENCE_STALE",
            })
            continue

        supporting_claims = METRIC_EVIDENCE_CLAIMS[pipeline][name]
        if not any(
            item["source_url"] == source_url and item["claim"] in supporting_claims
            for item in evidence
        ):
            stale_metrics.append({
                "metric": name,
                "source_url": source_url,
                "reason": "METRIC_SOURCE_CLAIM_MISMATCH",
            })
            continue

        is_fresh, reason = _freshness(
            metric.get("observed_at", ""), now=now, max_age_days=MAX_METRIC_AGE_DAYS,
        )
        if not is_fresh:
            stale_metrics.append({
                "metric": name,
                "source_url": source_url,
                "reason": reason,
            })
            continue
        fresh_metrics[name] = metric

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
        "company_website": company["website"],
        "pipeline": pipeline,
        "identity_status": identity_status,
        "identity_invalid_definitive": False,
        "hard_checks": hard_checks,
        "commercial_metrics": fresh_metrics,
        "evidence": evidence,
        "stale_evidence": stale_evidence,
        "stale_metrics": stale_metrics,
        "unavailable_sources": [],
        "retry_count": 0,
    }
