import sqlite3
from pathlib import Path

import pytest

from bd_master.research.provider_quota import consume_provider_quota
from bd_master.research.provider_registry import seed_public_provider_registry


@pytest.fixture
def quota_db(tmp_path):
    schema = Path(__file__).parents[1] / "src" / "bd_master" / "database" / "schema.sql"
    connection = sqlite3.connect(tmp_path / "quota.sqlite3")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript(schema.read_text(encoding="utf-8"))
    seed_public_provider_registry(connection, updated_at="2026-12-30T00:00:00+00:00")
    yield connection
    connection.close()


def test_provider_quota_atomically_caps_requests_within_window(quota_db):
    args = dict(
        provider_id="dexscreener",
        endpoint_id="dexscreener.token-pairs.v1",
        observed_at="2026-12-30T12:00:01+00:00",
        window_seconds=60,
        quota_limit=2,
    )
    assert consume_provider_quota(quota_db, **args) is True
    assert consume_provider_quota(quota_db, **args) is True
    assert consume_provider_quota(quota_db, **args) is False
    row = quota_db.execute(
        "SELECT request_count, quota_limit FROM provider_quotas"
    ).fetchone()
    assert row == (2, 2)


def test_provider_quota_starts_new_window_without_resetting_prior_audit(quota_db):
    common = dict(
        provider_id="dexscreener",
        endpoint_id="dexscreener.token-pairs.v1",
        window_seconds=60,
        quota_limit=1,
    )
    assert consume_provider_quota(
        quota_db, **common, observed_at="2026-12-30T12:00:01+00:00"
    )
    assert not consume_provider_quota(
        quota_db, **common, observed_at="2026-12-30T12:00:20+00:00"
    )
    assert consume_provider_quota(
        quota_db, **common, observed_at="2026-12-30T12:01:00+00:00"
    )
    assert quota_db.execute("SELECT COUNT(*) FROM provider_quotas").fetchone()[0] == 2


def test_provider_quota_tracks_usage_when_limit_is_unknown(quota_db):
    args = dict(
        provider_id="dexscreener",
        endpoint_id="dexscreener.token-pairs.v1",
        observed_at="2026-12-30T12:00:01+00:00",
        window_seconds=60,
        quota_limit=None,
    )
    assert consume_provider_quota(quota_db, **args)
    assert consume_provider_quota(quota_db, **args)
    assert quota_db.execute(
        "SELECT request_count, quota_limit FROM provider_quotas"
    ).fetchone() == (2, None)


def test_provider_quota_rejects_endpoint_owned_by_another_provider(quota_db):
    with pytest.raises(ValueError, match="belong"):
        consume_provider_quota(
            quota_db,
            "coinbase-exchange-public",
            "dexscreener.token-pairs.v1",
            observed_at="2026-12-30T12:00:01+00:00",
            window_seconds=60,
            quota_limit=1,
        )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"window_seconds": True, "quota_limit": 1, "observed_at": "2026-12-30T12:00:00+00:00"},
        {"window_seconds": 0, "quota_limit": 1, "observed_at": "2026-12-30T12:00:00+00:00"},
        {"window_seconds": 60, "quota_limit": -1, "observed_at": "2026-12-30T12:00:00+00:00"},
        {"window_seconds": 60, "quota_limit": True, "observed_at": "2026-12-30T12:00:00+00:00"},
        {"window_seconds": 60, "quota_limit": 1, "observed_at": "2026-12-30T12:00:00"},
    ],
)
def test_provider_quota_rejects_invalid_limits_and_timestamps(quota_db, kwargs):
    with pytest.raises(ValueError):
        consume_provider_quota(
            quota_db,
            "dexscreener",
            "dexscreener.token-pairs.v1",
            **kwargs,
        )


def test_provider_quota_zero_limit_blocks_without_creating_a_request(quota_db):
    assert not consume_provider_quota(
        quota_db,
        "dexscreener",
        "dexscreener.token-pairs.v1",
        observed_at="2026-12-30T12:00:00+00:00",
        window_seconds=60,
        quota_limit=0,
    )
    assert quota_db.execute(
        "SELECT request_count, quota_limit FROM provider_quotas"
    ).fetchone() == (0, 0)


def test_sqlite_quota_gate_reserves_snapshot_requests(quota_db):
    from bd_master.research.market_snapshot_collector import SnapshotRequest
    from bd_master.research.provider_quota import SQLiteProviderQuotaGate

    gate = SQLiteProviderQuotaGate(
        quota_db,
        endpoint_ids={"dexscreener": "dexscreener.token-pairs.v1"},
        limits={"dexscreener": 1},
        window_seconds=60,
    )
    request = SnapshotRequest("dexscreener", "eip155:1", "0x" + "a" * 40)
    assert gate(request) is True
    assert gate(request) is False
    assert quota_db.execute(
        "SELECT request_count, quota_limit FROM provider_quotas"
    ).fetchone() == (1, 1)


def test_sqlite_quota_gate_fails_closed_for_unconfigured_provider(quota_db):
    from bd_master.research.market_snapshot_collector import SnapshotRequest
    from bd_master.research.provider_quota import SQLiteProviderQuotaGate

    gate = SQLiteProviderQuotaGate(
        quota_db,
        endpoint_ids={"dexscreener": "dexscreener.token-pairs.v1"},
    )
    with pytest.raises(ValueError, match="no quota endpoint configured"):
        gate(SnapshotRequest("unknown", "eip155:1", "asset"))
