"""SQLite-backed, atomic request quota accounting for public data providers.

This module tracks operator-invoked requests only. It does not assume a
provider's published limit; pass a reviewed limit when one is known, otherwise
record usage with quota_limit=None and keep the endpoint REVIEW_REQUIRED.
"""
from __future__ import annotations

from datetime import datetime, timezone


def consume_provider_quota(
    connection,
    provider_id: str,
    endpoint_id: str,
    *,
    observed_at: str,
    window_seconds: int,
    quota_limit: int | None = None,
) -> bool:
    """Atomically account for one request; return False when the window is capped.

    The caller must invoke this before an outbound request. A successful return
    means the request slot was reserved, not that the provider call succeeded.
    """
    for name, value in (("provider_id", provider_id), ("endpoint_id", endpoint_id)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} is required")
    if isinstance(window_seconds, bool) or not isinstance(window_seconds, int) or not 1 <= window_seconds <= 31 * 24 * 60 * 60:
        raise ValueError("window_seconds must be an integer between 1 second and 31 days")
    if quota_limit is not None and (
        isinstance(quota_limit, bool) or not isinstance(quota_limit, int) or quota_limit < 0
    ):
        raise ValueError("quota_limit must be a non-negative integer or None")
    if not isinstance(observed_at, str) or not observed_at.strip():
        raise ValueError("observed_at is required")
    try:
        timestamp = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("observed_at must be ISO-8601") from exc
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("observed_at must include a timezone")
    timestamp = timestamp.astimezone(timezone.utc)
    epoch = int(timestamp.timestamp())
    window_start_epoch = epoch - (epoch % window_seconds)
    window_start = datetime.fromtimestamp(window_start_epoch, timezone.utc).isoformat()

    endpoint = connection.execute(
        "SELECT provider_id FROM provider_endpoints WHERE endpoint_id=?",
        (endpoint_id,),
    ).fetchone()
    if endpoint is None or endpoint[0] != provider_id:
        raise ValueError("endpoint_id must belong to the supplied provider_id")

    if quota_limit == 0:
        # Persist the explicit disabled cap without counting a request.
        connection.execute(
            """INSERT INTO provider_quotas(
                   provider_id, endpoint_id, window_started_at, window_seconds,
                   request_count, quota_limit, observed_at
               ) VALUES(?,?,?,?,0,0,?)
               ON CONFLICT(provider_id, endpoint_id, window_started_at, window_seconds)
               DO UPDATE SET quota_limit=0, observed_at=excluded.observed_at""",
            (provider_id, endpoint_id, window_start, window_seconds, observed_at),
        )
        return False

    cursor = connection.execute(
        """INSERT INTO provider_quotas(
               provider_id, endpoint_id, window_started_at, window_seconds,
               request_count, quota_limit, observed_at
           ) VALUES(?,?,?,?,1,?,?)
           ON CONFLICT(provider_id, endpoint_id, window_started_at, window_seconds)
           DO UPDATE SET
               request_count=provider_quotas.request_count + 1,
               quota_limit=COALESCE(excluded.quota_limit, provider_quotas.quota_limit),
               observed_at=excluded.observed_at
           WHERE COALESCE(excluded.quota_limit, provider_quotas.quota_limit) IS NULL
              OR provider_quotas.request_count < COALESCE(excluded.quota_limit, provider_quotas.quota_limit)""",
        (provider_id, endpoint_id, window_start, window_seconds, quota_limit, observed_at),
    )
    return cursor.rowcount == 1


class SQLiteProviderQuotaGate:
    """Callable quota gate for the bounded snapshot collector.

    endpoint_ids maps provider IDs to seeded endpoint IDs. limits maps
    provider IDs to a reviewed per-window request cap; omit a provider's limit
    to record usage without inventing a quota.
    """

    def __init__(
        self,
        connection,
        *,
        endpoint_ids: dict[str, str],
        limits: dict[str, int | None] | None = None,
        window_seconds: int = 60,
    ) -> None:
        if not isinstance(endpoint_ids, dict) or not endpoint_ids:
            raise ValueError("endpoint_ids must map configured provider IDs to endpoint IDs")
        if isinstance(window_seconds, bool) or not isinstance(window_seconds, int) or not 1 <= window_seconds <= 31 * 24 * 60 * 60:
            raise ValueError("window_seconds must be between 1 second and 31 days")
        self.connection = connection
        self.endpoint_ids = dict(endpoint_ids)
        self.limits = dict(limits or {})
        self.window_seconds = window_seconds

    def __call__(self, request) -> bool:
        provider_id = getattr(request, "provider_id", None)
        endpoint_id = self.endpoint_ids.get(provider_id)
        if endpoint_id is None:
            raise ValueError(f"no quota endpoint configured for provider: {provider_id}")
        return consume_provider_quota(
            self.connection,
            provider_id,
            endpoint_id,
            observed_at=datetime.now(timezone.utc).isoformat(),
            window_seconds=self.window_seconds,
            quota_limit=self.limits.get(provider_id),
        )
