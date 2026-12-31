"""Deterministic, explainable priority ranking for human-reviewed market-gap candidates."""
from __future__ import annotations

from datetime import datetime, timezone
import math


def _finite_number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def score_market_gap_prospect(
    signals: list[dict],
    metrics: dict,
    *,
    observed_at: str,
    source_reliability: float | None = None,
    public_contact_count: int = 0,
    as_of: datetime | None = None,
) -> dict:
    """Return a 0–100 score; unknown evidence receives no assumed credit."""
    if not isinstance(signals, list) or not isinstance(metrics, dict):
        raise ValueError("signals and metrics must be a list and object")
    if isinstance(public_contact_count, bool) or not isinstance(public_contact_count, int) or public_contact_count < 0:
        raise ValueError("public_contact_count must be a non-negative integer")

    severities = {"HIGH": 30, "MEDIUM": 20, "LOW": 10}
    severity_points = max((severities.get(item.get("severity"), 0)
                           for item in signals if isinstance(item, dict)), default=0)
    # Token market-cap and turnover ratios are screening clues, not evidence of
    # executable depth or a service gap. Award service-fit points only for a
    # mapped CEX book observation with verified asset mapping.
    service_fit_signals = [
        item for item in signals if isinstance(item, dict)
        and item.get("code") == "CEX_WIDE_SPREAD_OR_THIN_DEPTH"
        and item.get("service_opportunity") == "CEX_MARKET_MAKING_AND_LIQUIDITY"
    ]
    service_fit_points = 25 if service_fit_signals else 0

    market_cap = _finite_number(metrics.get("market_cap_usd"))
    if market_cap is None or market_cap <= 0:
        scale_points = 0
    elif market_cap >= 100_000_000:
        scale_points = 15
    elif market_cap >= 10_000_000:
        scale_points = 10
    else:
        scale_points = 5

    reliability = _finite_number(source_reliability)
    evidence_points = round(min(reliability, 1.0) * 15, 2) if reliability is not None else 0

    freshness_points = 0
    try:
        observed = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
        reference = as_of or datetime.now(timezone.utc)
        if observed.tzinfo is not None and observed.utcoffset() is not None:
            age_days = max(0.0, (reference - observed.astimezone(timezone.utc)).total_seconds() / 86400)
            freshness_points = 10 if age_days <= 7 else 7 if age_days <= 30 else 4 if age_days <= 90 else 0
    except (AttributeError, TypeError, ValueError):
        freshness_points = 0

    contact_points = 5 if public_contact_count > 0 else 0
    breakdown = {
        "signal_severity": severity_points,
        "service_fit": service_fit_points,
        "commercial_scale": scale_points,
        "evidence_quality": evidence_points,
        "freshness": freshness_points,
        "public_contact_availability": contact_points,
    }
    score = round(sum(breakdown.values()), 2)
    band = "HIGH" if score >= 80 else "MEDIUM" if score >= 60 else "LOW"
    return {
        "score": score,
        "priority_band": band,
        "score_breakdown": breakdown,
        "maximum_score": 100,
        "scoring_version": "market-gap-v1",
        "unknown_inputs_awarded_points": False,
    }
