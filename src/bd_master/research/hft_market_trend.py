"""Summarize repeated HFT exchange snapshots as market-context candidates only.

This module deliberately does not calculate company performance, HFT activity,
commercial scores, or qualification evidence from exchange-wide observations.
"""
from __future__ import annotations

import math
from urllib.parse import urlparse
from datetime import datetime, timedelta, timezone


MAX_LATEST_SNAPSHOT_AGE = timedelta(hours=48)
MAX_SNAPSHOT_LOOKBACK = timedelta(days=7)
MIN_DISTINCT_DAYS = 3
MIN_WINDOW = timedelta(days=2)
METRICS = {
    "quote_volume_24h": ("ticker_24h", "quote_volume"),
    "trade_count_24h": ("ticker_24h", "trade_count"),
    "spread_bps": ("order_book", "spread_bps"),
    "bid_depth_quote_notional": ("order_book", "bid_depth_quote_notional"),
    "ask_depth_quote_notional": ("order_book", "ask_depth_quote_notional"),
}


def _timestamp(value: object) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Snapshot timestamp must be a timezone-aware ISO-8601 value")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Snapshot timestamp must be a timezone-aware ISO-8601 value") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Snapshot timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def _number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a finite non-negative number")
    result = float(value)
    if not math.isfinite(result) or result < 0:
        raise ValueError(f"{field} must be a finite non-negative number")
    return result


def assess_hft_market_context_trend(
    observations: list[dict],
    *,
    as_of: datetime | None = None,
) -> dict:
    """Summarize a minimum multi-day sample for one symbol without inferring company activity."""
    now = as_of or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    now = now.astimezone(timezone.utc)
    if not isinstance(observations, list):
        raise ValueError("observations must be a list")

    accepted = []
    rejected = []
    symbols = set()
    for item in observations:
        if not isinstance(item, dict):
            rejected.append("INVALID_OBSERVATION_RECORD")
            continue
        if item.get("review_status") != "UNREVIEWED":
            rejected.append("REVIEW_STATUS_NOT_CANDIDATE")
            continue
        if item.get("qualification_usable") not in (False, 0):
            rejected.append("OBSERVATION_MARKED_QUALIFICATION_USABLE")
            continue
        snapshot = item.get("snapshot")
        if not isinstance(snapshot, dict) or snapshot.get("qualification_usable") is not False:
            rejected.append("SNAPSHOT_NOT_NON_QUALIFYING")
            continue
        attribution = snapshot.get("symbol_attribution")
        if (not isinstance(attribution, dict)
                or attribution.get("status") != "FRESH_REVIEWED_OFFICIAL_DOMAIN_ATTRIBUTION"):
            rejected.append("SYMBOL_ATTRIBUTION_NOT_VERIFIED")
            continue
        attribution_url = attribution.get("source_url")
        parsed_attribution = urlparse(attribution_url) if isinstance(attribution_url, str) else None
        try:
            valid_attribution_port = parsed_attribution.port in (None, 443) if parsed_attribution else False
        except ValueError:
            valid_attribution_port = False
        if (not parsed_attribution or parsed_attribution.scheme != "https"
                or not parsed_attribution.hostname or parsed_attribution.username
                or parsed_attribution.password or not valid_attribution_port):
            rejected.append("INVALID_SYMBOL_ATTRIBUTION_SOURCE")
            continue
        symbol = item.get("symbol") or snapshot.get("symbol")
        if not isinstance(symbol, str) or not symbol.strip() or snapshot.get("symbol") != symbol:
            rejected.append("SYMBOL_MISMATCH_OR_MISSING")
            continue
        market = snapshot.get("market_snapshot")
        if not isinstance(market, dict):
            rejected.append("MARKET_DATA_MISSING")
            continue
        try:
            observed = _timestamp(item.get("observed_at") or market.get("observed_at"))
        except ValueError:
            rejected.append("INVALID_SNAPSHOT_TIMESTAMP")
            continue
        if observed > now + timedelta(minutes=5):
            rejected.append("FUTURE_SNAPSHOT")
            continue
        if now - observed > MAX_SNAPSHOT_LOOKBACK:
            rejected.append("OUTSIDE_TREND_LOOKBACK")
            continue
        row = {"symbol": symbol, "observed_at": observed, "values": {}}
        invalid_metric = False
        for metric, (section, field) in METRICS.items():
            block = market.get(section)
            if not isinstance(block, dict):
                invalid_metric = True
                break
            try:
                row["values"][metric] = _number(block.get(field), f"{section}.{field}")
            except ValueError:
                invalid_metric = True
                break
        if invalid_metric:
            rejected.append("INVALID_MARKET_METRIC")
            continue
        accepted.append(row)
        symbols.add(symbol)

    if len(symbols) > 1:
        raise ValueError("A market-context trend must contain exactly one exchange symbol")
    accepted.sort(key=lambda row: row["observed_at"])
    timestamp_groups = {}
    for row in accepted:
        timestamp_groups.setdefault(row["observed_at"].isoformat(), []).append(row)
    deduplicated = []
    for timestamp, rows in timestamp_groups.items():
        value_sets = {tuple(sorted(row["values"].items())) for row in rows}
        if len(value_sets) > 1:
            rejected.append("CONFLICTING_DUPLICATE_TIMESTAMP")
            continue
        deduplicated.append(rows[0])
    accepted = deduplicated
    days = sorted({row["observed_at"].date().isoformat() for row in accepted})
    span = (
        accepted[-1]["observed_at"] - accepted[0]["observed_at"]
        if len(accepted) >= 2 else timedelta(0)
    )
    latest_is_fresh = bool(
        accepted and now - accepted[-1]["observed_at"] <= MAX_LATEST_SNAPSHOT_AGE
    )
    if accepted and not latest_is_fresh:
        rejected.append("LATEST_SNAPSHOT_STALE")
    sufficient = (
        len(accepted) >= MIN_DISTINCT_DAYS
        and len(days) >= MIN_DISTINCT_DAYS
        and span >= MIN_WINDOW
        and latest_is_fresh
    )
    metrics = {}
    if sufficient:
        for name in METRICS:
            values = [row["values"][name] for row in accepted]
            ordered = sorted(values)
            middle = len(ordered) // 2
            median = (
                ordered[middle] if len(ordered) % 2
                else (ordered[middle - 1] + ordered[middle]) / 2
            )
            metrics[name] = {
                "minimum": min(values),
                "maximum": max(values),
                "median": median,
                "first_observation": values[0],
                "last_observation": values[-1],
                "observation_count": len(values),
            }

    return {
        "record_type": "HFT_EXCHANGE_MARKET_CONTEXT_TREND_CANDIDATE",
        "symbol": next(iter(symbols)) if symbols else None,
        "status": "MULTI_DAY_MARKET_CONTEXT_CANDIDATE" if sufficient else "INSUFFICIENT_HISTORY",
        "observation_count": len(accepted),
        "distinct_utc_days": days,
        "window_start": accepted[0]["observed_at"].isoformat() if accepted else None,
        "window_end": accepted[-1]["observed_at"].isoformat() if accepted else None,
        "window_seconds": int(span.total_seconds()),
        "metrics": metrics,
        "rejected_observation_reasons": rejected,
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "qualification_effect": "NONE",
        "limitations": [
            "Binance observations describe exchange-wide symbol conditions, not activity attributable to the company.",
            "Rolling 24-hour ticker windows overlap and must not be summed as independent daily volume.",
            "Order-book depth and spread are instantaneous snapshots and may change rapidly.",
            "A multi-day market-context trend does not prove company account ownership, trading, market making, HFT, revenue, or buying intent.",
            "No trend value is converted into a commercial score or qualification evidence.",
        ],
    }
