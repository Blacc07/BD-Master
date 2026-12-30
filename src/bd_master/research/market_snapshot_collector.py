"""Bounded, operator-invoked market snapshot collection.

This module performs read-only provider calls and persists only attributed
MarketObservation records. It does not schedule itself or qualify prospects.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlparse
from itertools import islice
from typing import Callable, Iterable

from bd_master.research.market_data import MarketDataProvider, MarketObservation


@dataclass(frozen=True)
class SnapshotRequest:
    provider_id: str
    network_id: str
    asset_identifier: str


@dataclass(frozen=True)
class SnapshotCollectionResult:
    saved_observation_ids: tuple[int, ...]
    collected_count: int
    failed_requests: tuple[dict[str, str], ...]


def collect_market_snapshots(repository, providers: Iterable[MarketDataProvider],
                             requests: Iterable[SnapshotRequest], *,
                             freshness_window_seconds: int = 900,
                             max_requests: int = 50,
                             quota_gate: Callable[[SnapshotRequest], bool] | None = None) -> SnapshotCollectionResult:
    """Fetch a bounded set of exact assets; preserve partial failures and evidence.

    The caller owns invocation cadence. This function intentionally has no
    background scheduler, network discovery, or automatic trading behaviour.
    """
    if isinstance(max_requests, bool) or not isinstance(max_requests, int) or not 1 <= max_requests <= 500:
        raise ValueError("max_requests must be between 1 and 500")
    if (isinstance(freshness_window_seconds, bool)
            or not isinstance(freshness_window_seconds, int)
            or not 1 <= freshness_window_seconds <= 31 * 24 * 60 * 60):
        raise ValueError("freshness_window_seconds must be between 1 second and 31 days")
    if quota_gate is not None and not callable(quota_gate):
        raise ValueError("quota_gate must be callable when supplied")
    provider_map = {}
    for provider in providers:
        provider_id = getattr(provider, "provider_id", None)
        if not isinstance(provider_id, str) or not provider_id.strip():
            raise ValueError("each provider must expose a non-empty provider_id")
        if provider_id in provider_map:
            raise ValueError("provider_id values must be unique")
        fetch_method = getattr(provider, "fetch_observations", None)
        if not callable(fetch_method):
            raise ValueError("each provider must implement fetch_observations")
        provider_map[provider_id] = provider
    request_list = list(islice(iter(requests), max_requests + 1))
    if len(request_list) > max_requests:
        raise ValueError("snapshot request count exceeds max_requests")
    if not request_list:
        return SnapshotCollectionResult((), 0, ())
    seen = set()
    observations = []
    failures = []
    for request in request_list:
        if not isinstance(request, SnapshotRequest):
            raise ValueError("requests must contain SnapshotRequest values")
        key = (request.provider_id, request.network_id, request.asset_identifier)
        if not all(isinstance(x, str) and x.strip() for x in key):
            raise ValueError("provider, network and asset identifiers are required")
        if key in seen:
            failures.append({"provider_id": request.provider_id,
                             "network_id": request.network_id,
                             "asset_identifier": request.asset_identifier,
                             "error": "duplicate request"})
            continue
        seen.add(key)
        provider = provider_map.get(request.provider_id)
        if provider is None:
            failures.append({"provider_id": request.provider_id,
                             "network_id": request.network_id,
                             "asset_identifier": request.asset_identifier,
                             "error": "provider is not configured"})
            continue
        try:
            # Reserve the provider request slot before any outbound call. A
            # rejected quota must not contact the provider.
            if quota_gate is not None and not quota_gate(request):
                failures.append({"provider_id": request.provider_id,
                                 "network_id": request.network_id,
                                 "asset_identifier": request.asset_identifier,
                                 "error": "provider quota exhausted"})
                continue
            rows = provider.fetch_observations(request.network_id, request.asset_identifier)
            if not isinstance(rows, list):
                raise ValueError("provider must return a list of observations")
            validated_rows = []
            for row in rows:
                if not isinstance(row, MarketObservation):
                    raise ValueError("provider returned a non-MarketObservation value")
                if (row.provider_id != request.provider_id
                        or row.network_id != request.network_id
                        or row.asset_identifier != request.asset_identifier):
                    raise ValueError("provider observation identity does not match request")
                parsed_source = urlparse(row.source_url)
                if (parsed_source.scheme != "https" or not parsed_source.hostname
                        or parsed_source.username or parsed_source.password
                        or parsed_source.port not in (None, 443)):
                    raise ValueError("provider observation source URL must be credential-free HTTPS")
                try:
                    retrieved = datetime.fromisoformat(row.retrieved_at.replace("Z", "+00:00"))
                except ValueError as exc:
                    raise ValueError("provider observation retrieved_at must be ISO-8601") from exc
                if retrieved.tzinfo is None or retrieved.utcoffset() is None:
                    raise ValueError("provider observation retrieved_at must include a timezone")
                from datetime import timezone, timedelta
                retrieved_utc = retrieved.astimezone(timezone.utc)
                now_utc = datetime.now(timezone.utc)
                if retrieved_utc > now_utc + timedelta(minutes=5):
                    raise ValueError("provider observation retrieved_at cannot be in the future")
                period_stamps = []
                for period_value in (row.period_start, row.period_end):
                    if period_value is not None:
                        if not isinstance(period_value, str):
                            raise ValueError("provider observation period must be an ISO-8601 string")
                        try:
                            period_stamp = datetime.fromisoformat(period_value.replace("Z", "+00:00"))
                        except ValueError as exc:
                            raise ValueError("provider observation period must be ISO-8601") from exc
                        if period_stamp.tzinfo is None or period_stamp.utcoffset() is None:
                            raise ValueError("provider observation period must include a timezone")
                        period_stamps.append(period_stamp)
                if len(period_stamps) == 2 and period_stamps[0] > period_stamps[1]:
                    raise ValueError("provider observation period_start must not be after period_end")
                if period_stamps and period_stamps[-1].astimezone(timezone.utc) > retrieved_utc + timedelta(minutes=5):
                    raise ValueError("provider observation measurement period cannot end in the future")
                validated_rows.append(row)
            observations.extend(validated_rows)
        except Exception as exc:
            failures.append({"provider_id": request.provider_id,
                             "network_id": request.network_id,
                             "asset_identifier": request.asset_identifier,
                             "error": f"{type(exc).__name__}: {str(exc)[:240]}"})
    saved_ids = ()
    if observations:
        saved_ids = tuple(repository.save_market_observations(
            observations, freshness_window_seconds=freshness_window_seconds))
    return SnapshotCollectionResult(saved_ids, len(observations), tuple(failures))
