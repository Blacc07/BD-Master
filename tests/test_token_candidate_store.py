from datetime import datetime, timezone

from bd_master.token_candidate_store import (\n    list_token_candidates, persist_token_candidates,\n    list_token_candidate_review_events, set_token_candidate_review_status,\n)


def _candidate():
    return {
        "chain_id": "ethereum",
        "token_address": "0xAbC",
        "token_name": "Example Protocol",
        "token_symbol": "EXP",
        "project_url": "https://example.org",
        "signals": ["dexscreener_pair_search"],
        "source_urls": ["https://api.dexscreener.com/latest/dex/search?q=example"],
        "market_observations": {"liquidity_usd": 1000},
        "qualification_usable": False,
    }


def test_token_candidate_persistence_is_idempotent_and_review_only(tmp_path):
    db = tmp_path / "bd.sqlite3"
    observed = datetime.now(timezone.utc).isoformat()
    first = persist_token_candidates(db, [_candidate()], observed_at=observed)
    second = persist_token_candidates(db, [_candidate()], observed_at=observed)

    assert first["inserted"] == 1
    assert second["updated"] == 1
    assert second["qualification_usable"] is False
    assert second["companies_created"] == 0
    result = list_token_candidates(db)
    assert result["count"] == 1
    item = result["candidates"][0]
    assert item["chain_id"] == "ethereum"
    assert item["token_address"] == "0xabc"
    assert item["review_status"] == "UNREVIEWED"
    assert item["qualification_usable"] == 0


def test_token_candidate_persistence_merges_source_provenance(tmp_path):
    db = tmp_path / "bd.sqlite3"
    observed = datetime.now(timezone.utc).isoformat()
    row = _candidate()
    persist_token_candidates(db, [row], observed_at=observed)
    row["signals"] = ["geckoterminal_new_pool"]
    row["source_urls"] = ["https://api.geckoterminal.com/api/v2/networks/new_pools"]
    row["market_observations"] = {"reserve_usd": 500}
    persist_token_candidates(db, [row], observed_at=observed)

    item = list_token_candidates(db)["candidates"][0]
    assert set(item["signals"]) == {"dexscreener_pair_search", "geckoterminal_new_pool"}
    assert len(item["source_urls"]) == 2
    assert item["market_observations"]["liquidity_usd"] == 1000
    assert item["market_observations"]["reserve_usd"] == 500


def test_token_candidate_persistence_skips_unkeyed_rows(tmp_path):
    db = tmp_path / "bd.sqlite3"
    result = persist_token_candidates(db, [{"token_name": "No address"}],
                                      observed_at=datetime.now(timezone.utc).isoformat())
    assert result["skipped"] == 1
    assert list_token_candidates(db)["count"] == 0



def test_case_sensitive_chain_addresses_are_preserved_and_not_collapsed(tmp_path):
    db = tmp_path / "bd.sqlite3"
    observed = datetime.now(timezone.utc).isoformat()
    first = _candidate()
    first["chain_id"] = "solana"
    first["token_address"] = "AbCdEf123"
    second = dict(first, token_address="abcdef123")
    result = persist_token_candidates(db, [first, second], observed_at=observed)

    assert result["inserted"] == 2
    addresses = {item["token_address"] for item in list_token_candidates(db)["candidates"]}
    assert addresses == {"AbCdEf123", "abcdef123"}


def test_invalid_metadata_is_filtered_and_missing_metrics_do_not_erase_values(tmp_path):
    db = tmp_path / "bd.sqlite3"
    observed = datetime.now(timezone.utc).isoformat()
    row = _candidate()
    row["signals"] = ["good", None, 7, "  ", "good"]
    row["source_urls"] = ["https://example.org", {}, "https://example.org"]
    row["token_name"] = 123
    persist_token_candidates(db, [row], observed_at=observed)

    updated = _candidate()
    updated["market_observations"] = {"liquidity_usd": None, "volume_24h_usd": 50}
    persist_token_candidates(db, [updated], observed_at=observed)
    item = list_token_candidates(db)["candidates"][0]

    assert item["token_name"] == "Example Protocol"
    assert item["signals"] == ["good"]
    assert item["source_urls"] == ["https://example.org"]
    assert item["market_observations"]["liquidity_usd"] == 1000
    assert item["market_observations"]["volume_24h_usd"] == 50



def test_token_candidate_review_state_is_audited_and_never_qualifies(tmp_path):
    db = tmp_path / "bd.sqlite3"
    observed = datetime.now(timezone.utc).isoformat()
    persist_token_candidates(db, [_candidate()], observed_at=observed)

    changed = set_token_candidate_review_status(
        db, 1, "IN_REVIEW", actor="analyst", notes="Checking official project identity",
        changed_at=observed,
    )
    repeated = set_token_candidate_review_status(db, 1, "IN_REVIEW", actor="analyst")
    dismissed = set_token_candidate_review_status(db, 1, "DISMISSED", actor="analyst")

    assert changed["previous_status"] == "UNREVIEWED"
    assert changed["qualification_usable"] is False
    assert repeated["changed"] is False
    assert dismissed["previous_status"] == "IN_REVIEW"
    history = list_token_candidate_review_events(db, 1)
    assert [event["target_status"] for event in history] == ["IN_REVIEW", "DISMISSED"]
    assert history[0]["actor"] == "analyst"


def test_token_candidate_review_rejects_unknown_candidate_and_invalid_state(tmp_path):
    db = tmp_path / "bd.sqlite3"
    persist_token_candidates(db, [_candidate()], observed_at=datetime.now(timezone.utc).isoformat())
    import pytest

    with pytest.raises(ValueError, match="does not exist"):
        set_token_candidate_review_status(db, 99, "IN_REVIEW")
    with pytest.raises(ValueError, match="target_status"):
        set_token_candidate_review_status(db, 1, "PROMOTED")
