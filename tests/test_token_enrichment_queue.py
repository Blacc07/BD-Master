from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from bd_master.token_enrichment_queue import (
    claim_token_candidate_batch,
    complete_token_candidate_batch,
    enqueue_token_candidates,
    pending_token_candidate_count,
    release_token_candidate_batch,
    token_enrichment_queue_status,
)


def _candidate(index: int) -> dict:
    return {
        "chain_id": "eip155:1",
        "token_address": f"0x{index:040x}",
        "token_name": f"Project {index}",
        "token_symbol": f"P{index}",
        "links": [{"type": "telegram", "url": f"https://t.me/project{index}"}],
        "market_observations": {"liquidity_usd": 1000 + index},
    }


def test_queue_persists_full_candidate_metadata_and_claims_fifo_batches_of_twenty(tmp_path):
    db = tmp_path / "state.sqlite3"
    now = datetime(2026, 12, 31, 10, tzinfo=timezone.utc).isoformat()
    added = enqueue_token_candidates(db, [_candidate(i) for i in range(45)], discovered_at=now)
    assert added == {"inserted": 45, "refreshed_pending": 0, "requeued_enriched": 0, "skipped": 0}
    assert pending_token_candidate_count(db) == 45

    first = claim_token_candidate_batch(db, limit=20, now=now)
    assert first["claimed_count"] == 20
    complete_token_candidate_batch(db, first["queue_ids"])

    second = claim_token_candidate_batch(
        db, limit=20, now=(datetime.fromisoformat(now) + timedelta(hours=2)).isoformat(),
    )
    assert second["claimed_count"] == 20
    complete_token_candidate_batch(db, second["queue_ids"])

    third = claim_token_candidate_batch(
        db, limit=20, now=(datetime.fromisoformat(now) + timedelta(hours=4)).isoformat(),
    )
    assert third["claimed_count"] == 5
    complete_token_candidate_batch(db, third["queue_ids"])
    assert first["candidates"][0]["token_name"] == "Project 0"
    assert first["candidates"][0]["links"][0]["url"] == "https://t.me/project0"
    assert len(set(first["queue_ids"] + second["queue_ids"] + third["queue_ids"])) == 45
    assert token_enrichment_queue_status(db) == {
        "pending": 0, "processing": 0, "enriched": 45, "total": 45,
    }


def test_enriched_projects_are_not_requeued_when_discovery_finds_them_again(tmp_path):
    db = tmp_path / "state.sqlite3"
    now = datetime.now(timezone.utc).isoformat()
    candidate = _candidate(1)
    enqueue_token_candidates(db, [candidate], discovered_at=now)
    claimed = claim_token_candidate_batch(db, limit=20)
    result = complete_token_candidate_batch(
        db, claimed["queue_ids"],
        result_by_identity={"eip155:1:0x" + f"{1:040x}": {"prospect_status": "NO_SERVICE_RELEVANT_WEAKNESS_FOUND"}},
    )
    assert result["enriched"] == 1

    again = enqueue_token_candidates(db, [candidate], discovered_at=now)
    assert again == {"inserted": 0, "refreshed_pending": 0, "requeued_enriched": 0, "skipped": 0}
    assert pending_token_candidate_count(db) == 0
    assert token_enrichment_queue_status(db)["enriched"] == 1


def test_failed_batch_can_be_released_and_retried(tmp_path):
    db = tmp_path / "state.sqlite3"
    now = datetime.now(timezone.utc).isoformat()
    enqueue_token_candidates(db, [_candidate(1)], discovered_at=now)
    claimed = claim_token_candidate_batch(db, limit=20)
    assert release_token_candidate_batch(db, claimed["queue_ids"]) == 1
    retry = claim_token_candidate_batch(db, limit=20)
    assert retry["claimed_count"] == 1
    assert retry["queue_ids"] == claimed["queue_ids"]


def test_stale_processing_claims_are_recovered_after_worker_crash(tmp_path):
    db = tmp_path / "state.sqlite3"
    now = datetime(2026, 12, 31, 10, tzinfo=timezone.utc)
    enqueue_token_candidates(db, [_candidate(1)], discovered_at=now.isoformat())
    first = claim_token_candidate_batch(db, limit=20, now=now.isoformat())
    recovered = claim_token_candidate_batch(
        db, limit=20, now=(now + timedelta(minutes=91)).isoformat(),
    )
    assert recovered["queue_ids"] == first["queue_ids"]


def test_queue_rejects_unbounded_or_invalid_batch_size(tmp_path):
    db = tmp_path / "state.sqlite3"
    with pytest.raises(ValueError, match="1 to 100"):
        claim_token_candidate_batch(db, limit=0)
    with pytest.raises(ValueError, match="1 to 100"):
        claim_token_candidate_batch(db, limit=101)


def test_queue_preserves_decimal_market_metrics_as_exact_strings(tmp_path):
    db = tmp_path / "state.sqlite3"
    candidate = _candidate(7)
    candidate["market_observations"]["volume_24h_usd"] = Decimal("123456.7890123456789")
    now = datetime.now(timezone.utc).isoformat()
    enqueue_token_candidates(db, [candidate], discovered_at=now)
    claimed = claim_token_candidate_batch(db, limit=20)
    assert claimed["candidates"][0]["market_observations"]["volume_24h_usd"] == "123456.7890123456789"

def test_enriched_candidate_is_requeued_when_official_website_arrives_later(tmp_path):
    db = tmp_path / "state.sqlite3"
    now = datetime.now(timezone.utc)
    first = _candidate(2)
    enqueue_token_candidates(db, [first], discovered_at=now.isoformat())
    claimed = claim_token_candidate_batch(db, limit=20, now=now.isoformat())
    key = "eip155:1:0x" + f"{2:040x}"
    complete_token_candidate_batch(
        db, claimed["queue_ids"],
        result_by_identity={key: {"official_website": None, "public_contacts": []}},
    )

    richer = _candidate(2)
    richer["links"].append({"type": "website", "url": "https://project.example"})
    updated = enqueue_token_candidates(
        db, [richer], discovered_at=(now + timedelta(hours=2)).isoformat(),
    )
    assert updated == {"inserted": 0, "refreshed_pending": 0, "requeued_enriched": 1, "skipped": 0}
    assert pending_token_candidate_count(db) == 1
    retry = claim_token_candidate_batch(
        db, limit=20, now=(now + timedelta(hours=2)).isoformat(),
    )
    assert retry["claimed_count"] == 1
    assert {"type": "website", "url": "https://project.example"} in retry["candidates"][0]["links"]


def test_enriched_candidate_is_requeued_when_new_public_contact_link_arrives(tmp_path):
    db = tmp_path / "state.sqlite3"
    now = datetime.now(timezone.utc)
    first = _candidate(3)
    first["links"] = []
    enqueue_token_candidates(db, [first], discovered_at=now.isoformat())
    claimed = claim_token_candidate_batch(db, limit=20, now=now.isoformat())
    key = "eip155:1:0x" + f"{3:040x}"
    complete_token_candidate_batch(
        db, claimed["queue_ids"],
        result_by_identity={key: {"official_website": None, "public_contacts": []}},
    )

    richer = _candidate(3)
    updated = enqueue_token_candidates(
        db, [richer], discovered_at=(now + timedelta(hours=1)).isoformat(),
    )
    assert updated["requeued_enriched"] == 1
    assert pending_token_candidate_count(db) == 1



def test_requeue_merges_structured_signal_records_without_hashability_assumptions(tmp_path):
    db = tmp_path / "state.sqlite3"
    now = datetime.now(timezone.utc)
    first = _candidate(4)
    first["signals"] = [{"signal_id": "signal-a", "matched_terms": ["market maker"]}]
    enqueue_token_candidates(db, [first], discovered_at=now.isoformat())
    claimed = claim_token_candidate_batch(db, limit=20, now=now.isoformat())
    key = "eip155:1:0x" + f"{4:040x}"
    complete_token_candidate_batch(
        db, claimed["queue_ids"],
        result_by_identity={key: {"official_website": None, "public_contacts": []}},
    )

    richer = _candidate(4)
    richer["signals"] = [{"signal_id": "signal-b", "matched_terms": ["liquidity"]}]
    richer["links"].append({"type": "website", "url": "https://project.example"})
    enqueue_token_candidates(
        db, [richer], discovered_at=(now + timedelta(hours=1)).isoformat(),
    )
    retry = claim_token_candidate_batch(
        db, limit=20, now=(now + timedelta(hours=1)).isoformat(),
    )
    assert {item["signal_id"] for item in retry["candidates"][0]["signals"]} == {
        "signal-a", "signal-b",
    }
