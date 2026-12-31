"""Deterministic autonomous qualification with separate eligibility, confidence, and opportunity scores.

This engine evaluates structured facts supplied by source adapters. It does not infer
facts from prose, invent missing metrics, or treat a confidence score as a probability.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from types import MappingProxyType
from typing import Any
from urllib.parse import urlparse

from bd_master.qualification.rules import PIPELINE_EXCLUDED_EVIDENCE_CLAIMS


RETRY_LIMIT = 3
MIN_SUBMISSION_CONFIDENCE = 75.0
HIGH_OPPORTUNITY_SCORE = 75.0
MEDIUM_OPPORTUNITY_SCORE = 55.0

FUTURE_CLOCK_SKEW = timedelta(minutes=5)
MAX_METRIC_AGE = timedelta(days=90)
MAX_EVIDENCE_AGE = {
    "company_identity_and_first_party_presence": timedelta(days=365),
    "market_making_or_hft_activity": timedelta(days=90),
    "market_making_activity": timedelta(days=90),
    "hft_activity": timedelta(days=90),
    "buying_signals": timedelta(days=90),
    "external_buying_mandate": timedelta(days=90),
    "institutional_or_professional_presence": timedelta(days=180),
    "operational_business": timedelta(days=180),
    "crypto_payment_product_or_infrastructure": timedelta(days=90),
    "crypto_payment_integration_intent": timedelta(days=90),
    "verified_payment_activity": timedelta(days=90),
    "business_customer_or_merchant_focus": timedelta(days=180),
    "commercial_capacity": timedelta(days=180),
}
DEFAULT_EVIDENCE_AGE = timedelta(days=180)

# First-party disclosure can establish what a company says about itself, but it
# cannot independently establish exchange-account control or actual trading.
# HFT submission therefore needs two separately sourced, externally reviewed
# evidence claims; exchange-wide market snapshots are never acceptable here.
HFT_INDEPENDENT_EVIDENCE_CLAIMS = {
    "company_exchange_account_control",
    "verified_company_trading_activity",
}

CHECK_EVIDENCE_CLAIMS = {
    "market_making_hft": {
        "token_or_entity_identity_verified": "company_identity_and_first_party_presence",
        "active_market_activity": "market_making_or_hft_activity",
        "professional_market_presence": "institutional_or_professional_presence",
        "commercial_capacity": "commercial_capacity",
        "external_buying_mandate": "external_buying_mandate",
    },
    "crypto_payments": {
        "operational_business": "operational_business",
        "genuine_payment_use_case": "crypto_payment_integration_intent",
        "business_customer_or_merchant_focus": "business_customer_or_merchant_focus",
        "commercial_capacity": "commercial_capacity",
        "external_buying_mandate": "external_buying_mandate",
    },
}

METRIC_EVIDENCE_CLAIMS = {
    "market_making_hft": {
        "liquidity_and_trading_activity": {"market_making_or_hft_activity"},
        "market_quality_need": {"market_quality_need", "market_making_or_hft_activity"},
        "professional_maturity": {"institutional_or_professional_presence"},
        "buying_signals": {"buying_signals"},
        "ability_to_pay": {"commercial_capacity"},
    },
    "crypto_payments": {
        "operational_maturity": {"operational_business"},
        "payment_activity": {"verified_payment_activity"},
        "expansion_and_adoption": {"business_customer_or_merchant_focus"},
        "crypto_payment_fit": {"crypto_payment_product_or_infrastructure", "crypto_payment_integration_intent"},
        "ability_to_pay": {"commercial_capacity"},
    },
}

PIPELINE_CHECKS = {
    "market_making_hft": (
        "token_or_entity_identity_verified",
        "active_market_activity",
        "professional_market_presence",
        "commercial_capacity",
    ),
    "crypto_payments": (
        "operational_business",
        "genuine_payment_use_case",
        "business_customer_or_merchant_focus",
        "commercial_capacity",
    ),
}

# Conservative suffix handling for source-independence grouping. This is not a
# Public Suffix List: uncertain cases intentionally collapse to fewer groups
# rather than inflating independence through subdomains or shared hosting.
_MULTI_LABEL_SUFFIXES = {
    "ac.uk", "co.uk", "gov.uk", "org.uk", "sch.uk",
    "com.au", "net.au", "org.au", "edu.au", "gov.au",
    "co.nz", "org.nz", "govt.nz", "ac.nz",
    "co.jp", "ne.jp", "or.jp", "ac.jp",
    "com.br", "com.cn", "com.sg", "com.my", "com.hk", "com.tw",
    "co.in", "firm.in", "net.in", "org.in", "co.za", "com.mx", "com.tr",
}


_SHARED_HOSTING_SUFFIXES = {
    "github.io", "pages.dev", "vercel.app", "netlify.app",
    "herokuapp.com", "appspot.com", "cloudfront.net", "azurewebsites.net",
}


def _source_group(hostname: str) -> str:
    """Collapse subdomains and shared-hosting tenants conservatively."""
    host = hostname.lower().strip(".").removeprefix("www.")
    labels = host.split(".")
    if len(labels) <= 2:
        return host
    suffix = ".".join(labels[-2:])
    if suffix in _SHARED_HOSTING_SUFFIXES:
        return suffix
    if suffix in _MULTI_LABEL_SUFFIXES:
        return ".".join(labels[-3:])
    return suffix


PIPELINE_DIMENSIONS = MappingProxyType({
    "market_making_hft": MappingProxyType({
        "liquidity_and_trading_activity": 0.25,
        "market_quality_need": 0.20,
        "professional_maturity": 0.15,
        "buying_signals": 0.20,
        "ability_to_pay": 0.20,
    }),
    "crypto_payments": MappingProxyType({
        "operational_maturity": 0.20,
        "payment_activity": 0.20,
        "expansion_and_adoption": 0.20,
        "crypto_payment_fit": 0.20,
        "ability_to_pay": 0.20,
    }),
})


@dataclass(frozen=True, slots=True)
class AutomatedDecision:
    pipeline: str
    status: str
    submission_eligible: bool
    buyer_mandate_evidence_present: bool
    opportunity_score: float
    evidence_confidence: float
    confidence_band: str
    identity_status: str
    reasons: tuple[str, ...]
    score_breakdown: dict[str, float]
    metric_provenance: dict[str, dict[str, str]]
    confidence_breakdown: dict[str, float]
    retry_count: int
    evaluated_at: str
    evidence: tuple[dict[str, Any], ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a number from 0 to 100")
    result = float(value)
    if not 0 <= result <= 100:
        raise ValueError(f"{field} must be from 0 to 100")
    return result


def _parse_aware_timestamp(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _standard_https_url(value: Any, field: str):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a standard-port HTTPS URL")
    parsed = urlparse(value)
    try:
        standard_port = parsed.port in (None, 443)
    except ValueError:
        standard_port = False
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or not standard_port):
        raise ValueError(f"{field} must be a standard-port HTTPS URL")
    return parsed


def _validate_evidence(items: Any, *, now: datetime) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        raise ValueError("evidence must be a list")
    normalized = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"evidence[{index}] must be an object")
        for key in ("source_name", "source_url", "observed_at", "excerpt"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise ValueError(f"evidence[{index}].{key} is required")
        parsed = _standard_https_url(item["source_url"], f"evidence[{index}].source_url")
        observed = _parse_aware_timestamp(item["observed_at"], f"evidence[{index}].observed_at")
        claim = str(item.get("claim", "")).strip()
        if observed > now + FUTURE_CLOCK_SKEW:
            raise ValueError(f"evidence[{index}].observed_at is in the future")
        max_age = MAX_EVIDENCE_AGE.get(claim, DEFAULT_EVIDENCE_AGE)
        if now - observed > max_age:
            raise ValueError(f"evidence[{index}] exceeds the maximum age for claim {claim or '<unspecified>'}")
        reliability = item.get("source_reliability")
        if isinstance(reliability, bool) or not isinstance(reliability, (int, float)) or not 0 <= reliability <= 1:
            raise ValueError(f"evidence[{index}].source_reliability must be from 0 to 1")
        normalized.append({
            "source_name": item["source_name"].strip(),
            "source_url": item["source_url"],
            "source_domain": parsed.hostname.lower().removeprefix("www."),
            "source_group": _source_group(parsed.hostname),
            "observed_at": item["observed_at"],
            "excerpt": item["excerpt"].strip(),
            "source_reliability": float(reliability),
            "claim": claim,
        })
    return normalized


def _confidence(evidence: list[dict[str, Any]], passed_checks: int, total_checks: int) -> tuple[float, dict[str, float]]:
    if not evidence:
        return 0.0, {"source_quality": 0.0, "check_completeness": 0.0, "source_independence": 0.0}
    quality = sum(item["source_reliability"] for item in evidence) / len(evidence) * 100
    completeness = passed_checks / total_checks * 100 if total_checks else 0.0
    independent = min(100.0, len({item["source_group"] for item in evidence}) / 2 * 100)
    breakdown = {
        "source_quality": round(quality, 2),
        "check_completeness": round(completeness, 2),
        "source_independence": round(independent, 2),
    }
    # Explicit internal heuristic, not a calibrated probability.
    score = quality * 0.55 + completeness * 0.25 + independent * 0.20
    return round(score, 2), breakdown


def evaluate_candidate(payload: dict[str, Any], *, as_of: datetime | None = None) -> AutomatedDecision:
    if not isinstance(payload, dict):
        raise ValueError("Candidate payload must be a JSON object")
    pipeline = payload.get("pipeline")
    if pipeline not in PIPELINE_CHECKS:
        raise ValueError(f"pipeline must be one of: {', '.join(PIPELINE_CHECKS)}")
    identity = payload.get("identity_status", "UNKNOWN")
    if identity not in {"VERIFIED", "INVALID", "UNKNOWN"}:
        raise ValueError("identity_status must be VERIFIED, INVALID, or UNKNOWN")
    checks = payload.get("hard_checks", {})
    if not isinstance(checks, dict):
        raise ValueError("hard_checks must be an object")
    retry_count = payload.get("retry_count", 0)
    if isinstance(retry_count, bool) or not isinstance(retry_count, int) or retry_count < 0:
        raise ValueError("retry_count must be a non-negative integer")
    unavailable = payload.get("unavailable_sources", [])
    if not isinstance(unavailable, list) or any(not isinstance(x, str) for x in unavailable):
        raise ValueError("unavailable_sources must be a list of source labels")

    now = as_of or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    now = now.astimezone(timezone.utc)
    evidence = _validate_evidence(payload.get("evidence", []), now=now)
    required = PIPELINE_CHECKS[pipeline]
    expected_claims = CHECK_EVIDENCE_CLAIMS[pipeline]
    claims_present = {item["claim"] for item in evidence}
    for check_name in required:
        raw = checks.get(check_name, "UNKNOWN")
        status = raw.get("status", "UNKNOWN") if isinstance(raw, dict) else raw
        if status == "PASS" and expected_claims[check_name] not in claims_present:
            raise ValueError(
                f"hard_checks.{check_name} cannot PASS without reviewed evidence "
                f"for claim {expected_claims[check_name]}"
            )
    if identity == "VERIFIED":
        website = payload.get("company_website")
        official = _standard_https_url(website, "company_website")
        official_host = official.hostname.lower().removeprefix("www.")
        identity_claim = "company_identity_and_first_party_presence"
        identity_sources = [
            item for item in evidence
            if item["claim"] == identity_claim
            and (
                item["source_domain"] == official_host
                or item["source_domain"].endswith("." + official_host)
            )
        ]
        if not identity_sources:
            raise ValueError("VERIFIED identity requires fresh reviewed evidence from the recorded official HTTPS domain")
    hft_independent_evidence_missing = False
    if pipeline == "market_making_hft" and "hft_activity" in claims_present:
        # The independent account-control/trading-activity gate is specific to
        # HFT. Do not make ordinary market-making or liquidity-management leads
        # prove that the company itself operates an HFT desk.
        official_host = ""
        website = payload.get("company_website")
        if identity == "VERIFIED":
            official_host = _standard_https_url(website, "company_website").hostname.lower().removeprefix("www.")
        independent_claim_sources: dict[str, set[str]] = {}
        for claim in HFT_INDEPENDENT_EVIDENCE_CLAIMS:
            independent_claim_sources[claim] = {
                item["source_group"] for item in evidence
                if item["claim"] == claim
                and item["source_domain"] != official_host
                and not item["source_domain"].endswith("." + official_host)
            }
        account_sources = independent_claim_sources["company_exchange_account_control"]
        activity_sources = independent_claim_sources["verified_company_trading_activity"]
        hft_independent_evidence_missing = (
            not account_sources or not activity_sources
            or not account_sources.isdisjoint(activity_sources)
        )

    reasons: list[str] = []
    normalized_checks: dict[str, str] = {}
    excluded_claims = sorted(
        claims_present & PIPELINE_EXCLUDED_EVIDENCE_CLAIMS[pipeline]
    )
    definitive_failure = bool(excluded_claims)
    for claim in excluded_claims:
        reasons.append(f"Definitive exclusion evidence: {claim}")
    for name in required:
        raw = checks.get(name, "UNKNOWN")
        if isinstance(raw, str):
            status, definitive = raw, False
        elif isinstance(raw, dict):
            status, definitive = raw.get("status", "UNKNOWN"), raw.get("definitive", False)
        else:
            raise ValueError(f"hard_checks.{name} must be a status string or object")
        if status not in {"PASS", "FAIL", "UNKNOWN"} or not isinstance(definitive, bool):
            raise ValueError(f"Invalid hard check for {name}")
        normalized_checks[name] = status
        if status == "FAIL" and definitive:
            definitive_failure = True
            reasons.append(f"Definitive hard-gate failure: {name}")
        elif status == "FAIL":
            reasons.append(f"Unconfirmed hard-gate failure requires monitoring: {name}")
        elif status == "UNKNOWN":
            reasons.append(f"Mandatory check is unknown: {name}")

    passed = sum(value == "PASS" for value in normalized_checks.values())
    confidence, confidence_parts = _confidence(evidence, passed, len(required))
    confidence_band = "HIGH" if confidence >= 90 else "ELIGIBLE" if confidence >= 75 else "LOW"

    dimensions = payload.get("commercial_metrics", {})
    if not isinstance(dimensions, dict):
        raise ValueError("commercial_metrics must be an object")
    weights = PIPELINE_DIMENSIONS[pipeline]
    score_parts: dict[str, float] = {}
    metric_provenance: dict[str, dict[str, str]] = {}
    evidence_urls = {item["source_url"] for item in evidence}
    present_weight = 0.0
    weighted_total = 0.0
    for name, metric in dimensions.items():
        if name not in weights:
            raise ValueError(f"Unsupported commercial metric for {pipeline}: {name}")
        if not isinstance(metric, dict):
            raise ValueError(f"commercial_metrics.{name} must include value, source_url, observed_at, and method")
        score = _number(metric.get("value"), f"commercial_metrics.{name}.value")
        source_url = metric.get("source_url")
        observed_at = metric.get("observed_at")
        method = metric.get("method")
        if not isinstance(source_url, str) or urlparse(source_url).scheme != "https" or source_url not in evidence_urls:
            raise ValueError(f"commercial_metrics.{name}.source_url must match a recorded HTTPS evidence source")
        supporting_claims = METRIC_EVIDENCE_CLAIMS[pipeline][name]
        supporting_sources = {
            item["source_url"] for item in evidence
            if item["claim"] in supporting_claims
        }
        if source_url not in supporting_sources:
            expected = ", ".join(sorted(supporting_claims))
            raise ValueError(
                f"commercial_metrics.{name}.source_url must match reviewed evidence "
                f"for claim(s): {expected}"
            )
        if not isinstance(observed_at, str) or not isinstance(method, str) or not method.strip():
            raise ValueError(f"commercial_metrics.{name} requires observed_at and a non-empty method")
        metric_observed = _parse_aware_timestamp(
            observed_at, f"commercial_metrics.{name}.observed_at",
        )
        if metric_observed > now + FUTURE_CLOCK_SKEW:
            raise ValueError(f"commercial_metrics.{name}.observed_at is in the future")
        if now - metric_observed > MAX_METRIC_AGE:
            raise ValueError(f"commercial_metrics.{name}.observed_at exceeds the 90-day freshness limit")
        weight = weights[name]
        score_parts[name] = score
        metric_provenance[name] = {
            "source_url": source_url,
            "observed_at": observed_at,
            "method": method.strip(),
        }
        weighted_total += score * weight
        present_weight += weight
    opportunity_score = round(weighted_total / present_weight, 2) if present_weight else 0.0
    if present_weight < 0.60:
        reasons.append("Insufficient commercial metrics to calculate a reliable opportunity score")

    status = "EXCLUDE"
    eligible = False
    identity_invalid_definitive = payload.get("identity_invalid_definitive", False)
    if not isinstance(identity_invalid_definitive, bool):
        raise ValueError("identity_invalid_definitive must be boolean")
    if definitive_failure or (identity == "INVALID" and identity_invalid_definitive):
        status = "REJECTED"
        reasons.append("A definitive identity or eligibility failure blocks submission")
    elif unavailable:
        if retry_count < RETRY_LIMIT:
            status = "RETRY"
            reasons.append(f"Temporary source failure; retry {retry_count + 1} of {RETRY_LIMIT}")
        else:
            status = "EXCLUDE"
            reasons.append("Temporary source failure persisted through the retry limit")
    elif identity != "VERIFIED":
        status = "EXCLUDE"
        reasons.append("Identity is not verified; insufficient evidence is not treated as fraud")
    elif any(value != "PASS" for value in normalized_checks.values()):
        if any(value == "FAIL" for value in normalized_checks.values()):
            status = "MONITOR"
        else:
            status = "EXCLUDE"
        reasons.append("All mandatory checks must pass before submission")
    elif confidence < MIN_SUBMISSION_CONFIDENCE:
        status = "EXCLUDE"
        reasons.append("Evidence confidence is below the 75-point submission threshold")
    elif hft_independent_evidence_missing:
        status = "MONITOR"
        reasons.append(
            "HFT submission requires separate external evidence for exchange-account control "
            "and verified company trading activity; first-party disclosures and exchange-wide "
            "market observations cannot satisfy this gate"
        )
    elif present_weight < 0.60:
        status = "MONITOR"
    elif opportunity_score < MEDIUM_OPPORTUNITY_SCORE:
        status = "MONITOR"
        reasons.append("Commercial opportunity is below the medium-priority threshold")
    elif "external_buying_mandate" not in claims_present:
        # Activity, capacity, or a provider's own sales activity is not evidence
        # that this company wants to procure our services. Keep it monitor-only.
        status = "MONITOR"
        reasons.append(
            "No explicit external buying mandate is recorded; market activity alone "
            "cannot qualify a prospective buyer"
        )
    else:
        status = "QUALIFIED_HIGH" if opportunity_score >= HIGH_OPPORTUNITY_SCORE else "QUALIFIED_MEDIUM"
        eligible = True
        reasons.append("Identity verified; all mandatory checks passed; external buyer mandate, confidence and commercial thresholds met")

    if identity == "INVALID" and not identity_invalid_definitive and not definitive_failure:
        reasons.append("Identity invalidity was supplied without definitive corroboration; treated as unknown")
        status = "EXCLUDE"
        eligible = False

    return AutomatedDecision(
        pipeline=pipeline,
        status=status,
        submission_eligible=eligible,
        buyer_mandate_evidence_present=("external_buying_mandate" in claims_present),
        opportunity_score=opportunity_score,
        evidence_confidence=confidence,
        confidence_band=confidence_band,
        identity_status=identity,
        reasons=tuple(dict.fromkeys(reasons)),
        score_breakdown=score_parts,
        metric_provenance=metric_provenance,
        confidence_breakdown=confidence_parts,
        retry_count=retry_count,
        evaluated_at=datetime.now(timezone.utc).isoformat(),
        evidence=tuple(evidence),
    )
