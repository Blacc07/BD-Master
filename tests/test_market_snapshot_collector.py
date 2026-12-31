from dataclasses import replace
from datetime import datetime, timezone

import pytest

from bd_master.research.market_data import MarketObservation
from bd_master.research.market_snapshot_collector import (
    SnapshotRequest, collect_market_snapshots,
)


def observation(provider="provider-a", network="eip155:1", asset="0xabc"):
    return MarketObservation(
        network_id=network, asset_identifier=asset, venue_id="dex:pool",
        metric_name="dex_pool_liquidity_usd", value=1000.0, unit="USD",
        period_start=None, period_end=None, provider_id=provider,
        source_url="https://api.example.test/pool",
        retrieved_at=datetime.now(timezone.utc).isoformat(),
        verification_status="UNVERIFIED", methodology="test fixture",
    )


class Provider:
    provider_id = "provider-a"

    def __init__(self, rows=None, error=None):
        self.rows, self.error, self.calls = rows, error, []

    def fetch_observations(self, network_id, asset_identifier):
        self.calls.append((network_id, asset_identifier))
        if self.error:
            raise self.error
        return self.rows if self.rows is not None else [observation(asset=asset_identifier)]


class Repository:
    def __init__(self):
        self.saved = []

    def save_market_observations(self, rows, *, freshness_window_seconds):
        self.saved.extend(rows)
        return list(range(1, len(rows) + 1))


def test_collector_persists_valid_provider_observations():
    provider, repo = Provider(), Repository()
    result = collect_market_snapshots(repo, [provider], [
        SnapshotRequest("provider-a", "eip155:1", "0xabc")
    ])
    assert result.collected_count == 1
    assert result.saved_observation_ids == (1,)
    assert repo.saved[0].verification_status == "UNVERIFIED"
    assert provider.calls == [("eip155:1", "0xabc")]


def test_collector_keeps_partial_provider_failure_and_saves_success():
    provider, repo = Provider(), Repository()
    result = collect_market_snapshots(repo, [provider], [
        SnapshotRequest("provider-a", "eip155:1", "0xabc"),
        SnapshotRequest("missing", "eip155:1", "0xdef"),
    ])
    assert result.collected_count == 1
    assert len(repo.saved) == 1
    assert result.failed_requests[0]["error"] == "provider is not configured"


def test_collector_rejects_observation_identity_spoofing_without_partial_save():
    provider = Provider(rows=[observation(), observation(asset="different")])
    repo = Repository()
    result = collect_market_snapshots(repo, [provider], [
        SnapshotRequest("provider-a", "eip155:1", "0xabc")
    ])
    assert result.collected_count == 0
    assert repo.saved == []
    assert "identity does not match" in result.failed_requests[0]["error"]


def test_collector_captures_provider_exception_and_continues():
    broken = Provider(error=TimeoutError("source timeout"))
    good = Provider()
    good.provider_id = "provider-b"
    good.rows = [observation(provider="provider-b", asset="0xdef")]
    repo = Repository()
    result = collect_market_snapshots(repo, [broken, good], [
        SnapshotRequest("provider-a", "eip155:1", "0xabc"),
        SnapshotRequest("provider-b", "eip155:1", "0xdef"),
    ])
    assert result.collected_count == 1
    assert len(result.failed_requests) == 1
    assert len(repo.saved) == 1


def test_collector_enforces_request_bound_and_unique_provider_ids():
    with pytest.raises(ValueError, match="max_requests"):
        collect_market_snapshots(Repository(), [Provider()], [
            SnapshotRequest("provider-a", "eip155:1", "a"),
            SnapshotRequest("provider-a", "eip155:1", "b"),
        ], max_requests=1)
    with pytest.raises(ValueError, match="unique"):
        collect_market_snapshots(Repository(), [Provider(), Provider()], [])


@pytest.mark.parametrize("freshness_window", [0, -1, True, 1.5, "900", 31 * 24 * 60 * 60 + 1])
def test_collector_rejects_invalid_freshness_window_before_provider_calls(freshness_window):
    provider = Provider()
    with pytest.raises(ValueError, match="freshness_window_seconds"):
        collect_market_snapshots(
            Repository(), [provider],
            [SnapshotRequest("provider-a", "eip155:1", "0xabc")],
            freshness_window_seconds=freshness_window,
        )
    assert provider.calls == []


def test_collector_rejects_provider_without_fetch_contract():
    class InvalidProvider:
        provider_id = "invalid"

    with pytest.raises(ValueError, match="fetch_observations"):
        collect_market_snapshots(Repository(), [InvalidProvider()], [])


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"source_url": "http://api.example.test/data"}, "credential-free HTTPS"),
        ({"source_url": "https://user:pass@api.example.test/data"}, "credential-free HTTPS"),
        ({"retrieved_at": "2026-12-29T12:00:00"}, "must include a timezone"),
        ({"period_end": "2026-12-29T12:00:00"}, "period must include a timezone"),
        ({"retrieved_at": "not-a-timestamp"}, "must be ISO-8601"),
    ],
)
def test_collector_rejects_invalid_observation_provenance_and_timestamps(changes, message):
    provider = Provider(rows=[replace(observation(), **changes)])
    repo = Repository()
    result = collect_market_snapshots(repo, [provider], [
        SnapshotRequest("provider-a", "eip155:1", "0xabc")
    ])
    assert result.collected_count == 0
    assert repo.saved == []
    assert message in result.failed_requests[0]["error"]


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"period_start": "2026-12-30T12:00:00+00:00",
          "period_end": "2026-12-29T12:00:00+00:00"},
         "period_start must not be after period_end"),
        ({"period_start": 123}, "period must be an ISO-8601 string"),
    ],
)
def test_collector_rejects_invalid_measurement_period_order_and_types(changes, message):
    provider = Provider(rows=[replace(observation(), **changes)])
    repo = Repository()
    result = collect_market_snapshots(repo, [provider], [
        SnapshotRequest("provider-a", "eip155:1", "0xabc")
    ])
    assert result.collected_count == 0
    assert repo.saved == []
    assert message in result.failed_requests[0]["error"]


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"retrieved_at": "2099-01-01T00:00:00+00:00"},
         "retrieved_at cannot be in the future"),
        ({"period_end": "2099-01-01T00:00:00+00:00"},
         "measurement period cannot end in the future"),
    ],
)
def test_collector_rejects_future_dated_market_observations(changes, message):
    provider = Provider(rows=[replace(observation(), **changes)])
    repo = Repository()
    result = collect_market_snapshots(repo, [provider], [
        SnapshotRequest("provider-a", "eip155:1", "0xabc")
    ])
    assert result.collected_count == 0
    assert repo.saved == []
    assert message in result.failed_requests[0]["error"]


def test_collector_reserves_quota_before_provider_call_and_skips_when_exhausted():
    provider, repo = Provider(), Repository()
    requests = [SnapshotRequest("provider-a", "eip155:1", "0xabc")]
    gate_calls = []
    def exhausted(request):
        gate_calls.append(request)
        return False
    result = collect_market_snapshots(
        repo, [provider], requests, quota_gate=exhausted
    )
    assert result.collected_count == 0
    assert provider.calls == []
    assert repo.saved == []
    assert len(gate_calls) == 1
    assert result.failed_requests[0]["error"] == "provider quota exhausted"


def test_collector_proceeds_only_after_quota_gate_reserves_request():
    provider, repo = Provider(), Repository()
    result = collect_market_snapshots(
        repo, [provider],
        [SnapshotRequest("provider-a", "eip155:1", "0xabc")],
        quota_gate=lambda request: request.provider_id == "provider-a",
    )
    assert result.collected_count == 1
    assert provider.calls == [("eip155:1", "0xabc")]


def test_collector_records_quota_gate_failure_without_calling_provider():
    provider, repo = Provider(), Repository()
    def broken_gate(request):
        raise RuntimeError("quota database unavailable")
    result = collect_market_snapshots(
        repo, [provider],
        [SnapshotRequest("provider-a", "eip155:1", "0xabc")],
        quota_gate=broken_gate,
    )
    assert result.collected_count == 0
    assert provider.calls == []
    assert "quota database unavailable" in result.failed_requests[0]["error"]


def test_collector_rejects_non_callable_quota_gate_before_provider_calls():
    provider = Provider()
    with pytest.raises(ValueError, match="quota_gate"):
        collect_market_snapshots(
            Repository(), [provider],
            [SnapshotRequest("provider-a", "eip155:1", "0xabc")],
            quota_gate=True,
        )
    assert provider.calls == []
