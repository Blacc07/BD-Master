"""Thirty-day, venue-separated market history summaries.

This module reports observed market-data coverage and descriptive statistics only.
It does not score a buyer, infer procurement, or merge DEX TVL with CEX depth.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from statistics import median
from urllib.parse import urlparse


def _aware(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def build_market_quality_profile(
    observations: list[dict] | None,
    *,
    network_id: str,
    asset_identifier: str,
    as_of: datetime | None = None,
) -> dict:
    """Summarize exact-asset, venue-specific observations inside a rolling window."""
    if not isinstance(observations, list):
        raise ValueError("observations must be a list")
    if not isinstance(network_id, str) or not network_id.strip():
        raise ValueError("network_id is required")
    if not isinstance(asset_identifier, str) or not asset_identifier.strip():
        raise ValueError("asset_identifier is required")
    now = as_of or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    now = now.astimezone(timezone.utc)
    window_days = 30
    start = now - timedelta(days=window_days)

    grouped: dict[tuple[str, str, str, str, str], list[dict]] = {}
    excluded = {"wrong_identity": 0, "invalid_timestamp": 0, "outside_window": 0,
                "unavailable": 0, "missing_value": 0}
    for row in observations:
        if not isinstance(row, dict):
            continue
        if row.get("network_id") != network_id or row.get("asset_identifier") != asset_identifier:
            excluded["wrong_identity"] += 1
            continue
        observed_at = _aware(row.get("retrieved_at"))
        if observed_at is None:
            excluded["invalid_timestamp"] += 1
            continue
        if observed_at < start or observed_at > now:
            excluded["outside_window"] += 1
            continue
        verification_status = row.get("verification_status", "UNKNOWN")
        freshness_status = row.get("freshness_status", "UNKNOWN")
        if verification_status == "UNAVAILABLE" or freshness_status == "UNAVAILABLE":
            excluded["unavailable"] += 1
            continue
        if row.get("metric_value") is None:
            excluded["missing_value"] += 1
            continue
        try:
            value = Decimal(str(row["metric_value"]))
        except (InvalidOperation, TypeError, ValueError):
            excluded["missing_value"] += 1
            continue
        if not value.is_finite():
            excluded["missing_value"] += 1
            continue
        venue = row.get("venue_id")
        metric = row.get("metric_name")
        unit = row.get("unit")
        source_url = row.get("source_url")
        provider_id = row.get("provider_id")
        if not isinstance(source_url, str) or not source_url.strip():
            excluded["missing_value"] += 1
            continue
        try:
            parsed_source = urlparse(source_url)
            source_port = parsed_source.port
        except (TypeError, ValueError):
            parsed_source, source_port = None, None
        if (parsed_source is None or parsed_source.scheme != "https" or not parsed_source.hostname
                or parsed_source.username or parsed_source.password or source_port not in (None, 443)):
            excluded["missing_value"] += 1
            continue
        if (not all(isinstance(item, str) and item.strip() for item in (venue, metric, unit, provider_id))):
            excluded["missing_value"] += 1
            continue
        grouped.setdefault((venue, metric, unit, source_url, provider_id), []).append({
            "observed_at": observed_at,
            "value": value,
            "source_url": row.get("source_url"),
            "verification_status": verification_status,
            "freshness_status": freshness_status,
            "period_start": row.get("period_start"),
            "period_end": row.get("period_end"),
            "methodology": row.get("methodology", ""),
        })

    metric_groups = []
    for (venue, metric, unit, source_url, provider_id), rows in sorted(grouped.items()):
        rows.sort(key=lambda item: item["observed_at"])
        values = [item["value"] for item in rows]
        first, last = rows[0]["observed_at"], rows[-1]["observed_at"]
        span_days = (last - first).total_seconds() / 86400
        change_pct = None
        if len(values) >= 2 and values[0] != 0:
            change_pct = float((values[-1] - values[0]) / abs(values[0]) * Decimal(100))
        group = {
            "venue_id": venue,
            "metric_name": metric,
            "unit": unit,
            "source_url": source_url,
            "provider_id": provider_id,
            "sample_count": len(rows),
            "first_observed_at": first.isoformat(),
            "last_observed_at": last.isoformat(),
            "coverage_days": round(span_days, 2),
            "latest_value": str(values[-1]),
            "minimum_value": str(min(values)),
            "maximum_value": str(max(values)),
            "median_value": str(median(values)),
            "change_pct_first_to_last": change_pct,
            "verification_statuses": sorted({item["verification_status"] for item in rows}),
            "freshness_statuses": sorted({item["freshness_status"] for item in rows}),
            "observations": [
                {
                    "observed_at": item["observed_at"].isoformat(),
                    "value": str(item["value"]),
                    "source_url": item["source_url"],
                    "verification_status": item["verification_status"],
                    "freshness_status": item["freshness_status"],
                    "period_start": item["period_start"],
                    "period_end": item["period_end"],
                    "methodology": item["methodology"],
                }
                for item in rows
            ],
        }
        if any(term in metric.casefold() for term in ("volume", "liquidity", "tvl", "depth", "spread")):
            mean_value = sum(values) / Decimal(len(values))
            group["coefficient_of_variation_pct"] = (
                float((((sum((value - mean_value) ** 2 for value in values) / Decimal(len(values))).sqrt())
                       / abs(mean_value)) * Decimal(100))
                if len(values) >= 2 and mean_value != 0 else None
            )
        metric_groups.append(group)

    return {
        "record_type": "THIRTY_DAY_MARKET_QUALITY_PROFILE",
        "network_id": network_id,
        "asset_identifier": asset_identifier,
        "window_days": window_days,
        "window_start": start.isoformat(),
        "window_end": now.isoformat(),
        "metric_group_count": len(metric_groups),
        "history_available": bool(metric_groups),
        "metric_groups": metric_groups,
        "excluded_observation_counts": excluded,
        "venue_metrics_are_not_aggregated": True,
        "dex_amm_tvl_is_separate_from_cex_orderbook_depth": True,
        "venue_concentration": {
            "status": "UNKNOWN",
            "reason": (
                "A complete, comparable and verified cross-venue volume/depth set "
                "is not available; venue-specific observations remain separate."
            ),
        },
        "slippage_estimates": {
            "status": "UNKNOWN",
            "reason": (
                "A trade notional and verified executable order book are required; "
                "no trade notional was supplied."
            ),
        },
        "interpretation": (
            "Descriptive, source-attributed market history only. Sample count and "
            "observed coverage are reported without an invented consistency cutoff. Missing "
            "data remains unknown; venue-specific metrics are never combined."
        ),
        "qualification_effect": "NONE",
        "outreach_authorized": False,
    }
