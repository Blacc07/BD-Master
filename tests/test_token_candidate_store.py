from datetime import datetime, timezone

from bd_master.token_candidate_store import list_token_candidates, persist_token_candidates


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
