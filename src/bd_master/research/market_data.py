"""Provider-neutral observation contracts and conservative conflict detection.

Adapters return observations, not qualification scores. Missing values stay None.
Conflicting providers are preserved as separate records and explicitly flagged.
"""
from __future__ import annotations

from dataclasses import dataclass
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
    value: float | None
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
        if self.value is not None and (isinstance(self.value, bool) or not isinstance(self.value, (int, float))):
            raise ValueError("value must be a finite numeric value or None")
        if self.value is not None:
            import math
            if not math.isfinite(float(self.value)):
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
        values = [float(row.value) for row in rows if row.value is not None]
        conflict = len(values) > 1 and any(
            abs(left - right) > max(abs(left), abs(right), 1.0) * 0.01
            for index, left in enumerate(values) for right in values[index + 1:]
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
