"""Provider-neutral observation contracts and conservative conflict detection.

Adapters return observations, not qualification scores. Missing values stay None.
Conflicting providers are preserved as separate records and explicitly flagged.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, localcontext
from datetime import datetime, timezone
from typing import Any, Protocol, runtime_checkable


VERIFICATION_STATES = {
    "VERIFIED", "PARTIALLY_VERIFIED", "UNVERIFIED",
    "UNAVAILABLE", "STALE", "CONFLICTING",
}


@dataclass(frozen=True)
class MarketObservation:
    network_id: str
    asset_identifier: str
    venue_id: str
    metric_name: str
    value: int | float | Decimal | None
    unit: str
    period_start: str | None
    period_end: str | None
    provider_id: str
    source_url: str
    retrieved_at: str
    verification_status: str
    methodology: str = ""

    def __post_init__(self) -> None:
        for field_name in ("network_id", "asset_identifier", "venue_id",
                           "metric_name", "unit", "provider_id", "source_url",
                           "retrieved_at"):
            if not isinstance(getattr(self, field_name), str) or not getattr(self, field_name).strip():
                raise ValueError(f"{field_name} is required")
        if self.value is not None and (isinstance(self.value, bool) or not isinstance(self.value, (int, float, Decimal))):
            raise ValueError("value must be a finite numeric value or None")
        if self.value is not None:
            import math
            if not (self.value.is_finite() if isinstance(self.value, Decimal) else math.isfinite(float(self.value))):
                raise ValueError("value must be finite")
        if self.verification_status not in VERIFICATION_STATES:
            raise ValueError("unknown verification_status")


@runtime_checkable
class MarketDataProvider(Protocol):
    """Minimal replaceable provider contract."""

    provider_id: str

    def fetch_observations(self, network_id: str, asset_identifier: str) -> list[MarketObservation]:
        """Fetch source-attributed observations for an exact network + asset ID."""


def compare_observations(observations: list[MarketObservation]) -> dict[str, Any]:
    """Group comparable values; retain all providers and flag disagreement.

    Comparability requires identical network, asset, venue, metric, unit and
    measurement period. No source is silently preferred.
    """
    groups: dict[tuple, list[MarketObservation]] = {}
    for item in observations:
        key = (item.network_id, item.asset_identifier, item.venue_id,
               item.metric_name, item.unit, item.period_start, item.period_end)
        groups.setdefault(key, []).append(item)
    results = []
    for key, rows in groups.items():
        # Keep original numeric values in the audit result and compare via
        # Decimal strings so uint256-derived metrics are never rounded through
        # binary float during provider-conflict detection.
        values = [row.value for row in rows if row.value is not None]
        comparable = [Decimal(str(value)) for value in values]
        precision = max((len(value.as_tuple().digits) for value in comparable), default=28) + 12
        with localcontext() as context:
            context.prec = max(28, precision)
            conflict = len(comparable) > 1 and any(
                abs(left - right) > max(abs(left), abs(right), Decimal(1)) * Decimal("0.01")
                for index, left in enumerate(comparable) for right in comparable[index + 1:]
            )
        results.append({
            "identity": key,
            "status": "CONFLICTING" if conflict else (
                "UNAVAILABLE" if not values else "PARTIALLY_VERIFIED"
            ),
            "observations": rows,
            "values": values,
        })
    return {"groups": results, "conflict_count": sum(x["status"] == "CONFLICTING" for x in results)}




def compare_cross_venue_observations(observations: list[MarketObservation],
                                    tolerance_fraction: float = 0.01,
                                    max_snapshot_age_seconds: int = 120) -> dict[str, Any]:
    """Describe venue dispersion without mislabelling normal venue differences as data conflicts.

    Only last-price observations receive a dispersion threshold. Volume, spread,
    depth and order-book metrics are venue-specific and are retained side by side.
    """
    if (isinstance(tolerance_fraction, bool)
            or not isinstance(tolerance_fraction, (int, float))
            or not 0 <= tolerance_fraction <= 1):
        raise ValueError("tolerance_fraction must be between zero and one")
    if (isinstance(max_snapshot_age_seconds, bool)
            or not isinstance(max_snapshot_age_seconds, int)
            or max_snapshot_age_seconds < 0):
        raise ValueError("max_snapshot_age_seconds must be a non-negative integer")
    groups: dict[tuple, list[MarketObservation]] = {}
    for item in observations:
        # Spot prices are sampled at different timestamps across venues.
        # Compare only inside a bounded time window; period metrics still
        # require exact matching periods.
        period_end_key = None if item.metric_name == "cex_last_price" else item.period_end
        key = (item.network_id, item.asset_identifier, item.metric_name, item.unit,
               item.period_start, period_end_key)
        groups.setdefault(key, []).append(item)
    results = []
    for key, rows in groups.items():
        by_venue: dict[str, list[MarketObservation]] = {}
        for row in rows:
            by_venue.setdefault(row.venue_id, []).append(row)
        # Stale or explicitly unavailable observations remain in the audit
        # output, but must not influence current cross-venue comparisons.
        eligible_rows = [
            row for row in rows
            if row.verification_status not in {"STALE", "UNAVAILABLE"}
        ]
        # Cross-venue price comparisons must preserve exact large integer/
        # Decimal observations too; float conversion can erase small but
        # material differences at uint256-scale magnitudes.
        values = [Decimal(str(row.value)) for row in eligible_rows if row.value is not None]
        eligible_venues = {row.venue_id for row in eligible_rows}
        excluded_statuses = {row.verification_status for row in rows if row not in eligible_rows}
        multiple_venues = len(eligible_venues) > 1
        is_price = key[2] == "cex_last_price"
        dispersion = None
        time_mismatch = False
        if multiple_venues and values and is_price:
            from datetime import datetime
            try:
                stamps = [datetime.fromisoformat(row.retrieved_at.replace("Z", "+00:00"))
                          for row in eligible_rows]
                # Naive timestamps cannot be safely compared with aware UTC
                # timestamps and must never be treated as simultaneous.
                if any(stamp.tzinfo is None or stamp.utcoffset() is None for stamp in stamps):
                    time_mismatch = True
                else:
                    normalized = [stamp.astimezone(timezone.utc) for stamp in stamps]
                    time_mismatch = (
                        max(normalized) - min(normalized)
                    ).total_seconds() > max_snapshot_age_seconds
            except (TypeError, ValueError, OverflowError):
                time_mismatch = True
            if not time_mismatch:
                low, high = min(values), max(values)
                precision = max(len(value.as_tuple().digits) for value in values) + 12
                with localcontext() as context:
                    context.prec = max(28, precision)
                    midpoint = (low + high) / Decimal(2)
                    dispersion = (high - low) / midpoint if midpoint else None
        divergent = bool(dispersion is not None
                         and dispersion > Decimal(str(tolerance_fraction)))
        results.append({
            "identity": key,
            "venues": sorted(by_venue),
            "eligible_venues": sorted(eligible_venues),
            "excluded_observation_count": len(rows) - len(eligible_rows),
            "excluded_statuses": sorted(excluded_statuses),
            "comparison_type": "cross_venue_price_dispersion" if is_price else "venue_specific_metric",
            "status": "DIVERGENT" if divergent else (
                "TIME_MISMATCH" if time_mismatch else (
                    ("STALE" if excluded_statuses == {"STALE"} else "UNAVAILABLE") if not values else (
                        "INSUFFICIENT_FRESH_DATA" if len(eligible_venues) < 2 and len(by_venue) > 1 else (
                            "COMPARABLE" if multiple_venues and is_price else (
                                "VENUE_SPECIFIC" if multiple_venues else "SINGLE_VENUE"
                            )
                        )
                    )
                )
            ),
            "price_dispersion_fraction": dispersion,
            "observations": rows,
            "eligible_observations": eligible_rows,
            "values": values,
        })
    return {"groups": results,
            "divergent_price_count": sum(row["status"] == "DIVERGENT" for row in results)}
