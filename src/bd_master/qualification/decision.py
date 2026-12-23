"""Deterministic autonomous qualification with separate eligibility, confidence, and opportunity scores.

This engine evaluates structured facts supplied by source adapters. It does not infer
facts from prose, invent missing metrics, or treat a confidence score as a probability.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse


RETRY_LIMIT = 3
MIN_SUBMISSION_CONFIDENCE = 75.0
HIGH_OPPORTUNITY_SCORE = 75.0
MEDIUM_OPPORTUNITY_SCORE = 55.0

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


PIPELINE_DIMENSIONS = {
    "market_making_hft": {
        "liquidity_and_trading_activity": 0.25,
        "market_quality_need": 0.20,
        "professional_maturity": 0.15,
        "buying_signals": 0.20,
        "ability_to_pay": 0.20,
    },
    "crypto_payments": {
        "operational_maturity": 0.20,
        "payment_activity": 0.20,
        "expansion_and_adoption": 0.20,
        "crypto_payment_fit": 0.20,
        "ability_to_pay": 0.20,
    },
}


@dataclass(frozen=True, slots=True)
class AutomatedDecision:
    pipeline: str
    status: str
    submission_eligible: bool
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


def _validate_evidence(items: Any) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        raise ValueError("evidence must be a list")
    normalized = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"evidence[{index}] must be an object")
        for key in ("source_name", "source_url", "observed_at", "excerpt"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise ValueError(f"evidence[{index}].{key} is required")
        parsed = urlparse(item["source_url"])
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError(f"evidence[{index}].source_url must be HTTPS")
        reliability = item.get("source_reliability")
        if isinstance(reliability, bool) or not isinstance(reliability, (int, float)) or not 0 <= reliability <= 1:
            raise ValueError(f"evidence[{index}].source_reliability must be from 0 to 1")
        try:
            datetime.fromisoformat(item["observed_at"].replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"evidence[{index}].observed_at must be ISO-8601") from exc
        normalized.append({
            "source_name": item["source_name"].strip(),
            "source_url": item["source_url"],
            "source_domain": parsed.hostname.lower().removeprefix("www."),
            "source_group": _source_group(parsed.hostname),
            "observed_at": item["observed_at"],
            "excerpt": item["excerpt"].strip(),
            "source_reliability": float(reliability),
            "claim": str(item.get("claim", "")).strip(),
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


def evaluate_candidate(payload: dict[str, Any]) -> AutomatedDecision:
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

    evidence = _validate_evidence(payload.get("evidence", []))
    required = PIPELINE_CHECKS[pipeline]
    reasons: list[str] = []
    normalized_checks: dict[str, str] = {}
    definitive_failure = False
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
        if not isinstance(observed_at, str) or not isinstance(method, str) or not method.strip():
            raise ValueError(f"commercial_metrics.{name} requires observed_at and a non-empty method")
        try:
            datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"commercial_metrics.{name}.observed_at must be ISO-8601") from exc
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
    elif present_weight < 0.60:
        status = "MONITOR"
    elif opportunity_score < MEDIUM_OPPORTUNITY_SCORE:
        status = "MONITOR"
        reasons.append("Commercial opportunity is below the medium-priority threshold")
    else:
        status = "QUALIFIED_HIGH" if opportunity_score >= HIGH_OPPORTUNITY_SCORE else "QUALIFIED_MEDIUM"
        eligible = True
        reasons.append("Identity verified; all mandatory checks passed; confidence and commercial thresholds met")

    if identity == "INVALID" and not identity_invalid_definitive and not definitive_failure:
        reasons.append("Identity invalidity was supplied without definitive corroboration; treated as unknown")
        status = "EXCLUDE"
        eligible = False

    return AutomatedDecision(
        pipeline=pipeline,
        status=status,
        submission_eligible=eligible,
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
