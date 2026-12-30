from datetime import datetime, timezone

from bd_master.token_candidate_store import list_token_candidates, persist_token_candidates, list_token_candidate_review_events, set_token_candidate_review_status, link_token_candidate_to_company, list_token_candidate_company_links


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


def test_authenticated_autonomous_exact_domain_link_accepts_unreviewed_candidate(tmp_path, monkeypatch):
    import sqlite3

    db = tmp_path / "bd.sqlite3"
    persist_token_candidates(db, [_candidate()], observed_at=datetime.now(timezone.utc).isoformat())
    connection = sqlite3.connect(db)
    connection.execute("CREATE TABLE companies(company_id TEXT PRIMARY KEY,name TEXT,website TEXT)")
    connection.execute("INSERT INTO companies VALUES('co-1','Example Protocol','https://example.org')")
    connection.execute("CREATE TABLE audit_events(event_id INTEGER PRIMARY KEY,entity_id TEXT,action TEXT,actor TEXT,details_json TEXT,occurred_at TEXT)")
    connection.commit()
    connection.close()
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", "test-only-secret-material-that-is-at-least-32-bytes-long")

    result = link_token_candidate_to_company(
        db, 1, "co-1", actor="ignored-actor",
        notes="Exact official HTTPS domain match", automated=True,
    )
    assert result["status"] == "LINKED"
    assert result["qualification_effect"] == "NONE"
    links = list_token_candidate_company_links(db)
    assert links[0]["actor"] == "bd-master-automated-analyst"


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
    assert item["signals"] == ["dexscreener_pair_search", "good"]
    assert item["source_urls"] == ["https://api.dexscreener.com/latest/dex/search?q=example", "https://example.org"]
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


def _company_database(db):
    import sqlite3
    connection = sqlite3.connect(db)
    connection.executescript("""
        CREATE TABLE companies(company_id TEXT PRIMARY KEY,name TEXT NOT NULL,website TEXT NOT NULL);
        CREATE TABLE audit_events(entity_id TEXT,action TEXT,actor TEXT,details_json TEXT,occurred_at TEXT);
        INSERT INTO companies(company_id,name,website)
        VALUES('company-1','Example Protocol','https://example.org');
    """)
    connection.commit()
    connection.close()


def test_token_candidate_can_link_to_existing_company_after_domain_review(tmp_path):
    db = tmp_path / "bd.sqlite3"
    observed = datetime.now(timezone.utc).isoformat()
    row = _candidate()
    row["project_url"] = "https://www.example.org/about"
    persist_token_candidates(db, [row], observed_at=observed)
    set_token_candidate_review_status(db, 1, "IN_REVIEW", actor="reviewer")
    _company_database(db)

    result = link_token_candidate_to_company(
        db, 1, "company-1", actor="reviewer", notes="Official project domain corroborated",
        linked_at=observed,
    )
    assert result["status"] == "LINKED"
    assert result["verified_domain"] == "example.org"
    assert result["qualification_effect"] == "NONE"
    assert result["companies_created"] == 0
    assert result["outreach_sent"] is False
    links = list_token_candidate_company_links(db)
    assert len(links) == 1
    assert links[0]["company_id"] == "company-1"


def test_token_candidate_company_link_fails_closed_on_domain_or_review_mismatch(tmp_path):
    import pytest
    db = tmp_path / "bd.sqlite3"
    observed = datetime.now(timezone.utc).isoformat()
    row = _candidate()
    row["project_url"] = "https://unrelated.example"
    persist_token_candidates(db, [row], observed_at=observed)
    _company_database(db)
    with pytest.raises(ValueError, match="IN_REVIEW"):
        link_token_candidate_to_company(db, 1, "company-1", actor="reviewer")
    set_token_candidate_review_status(db, 1, "IN_REVIEW", actor="reviewer")
    with pytest.raises(ValueError, match="domains do not match"):
        link_token_candidate_to_company(db, 1, "company-1", actor="reviewer")
    assert list_token_candidate_company_links(db) == []


def test_token_candidate_company_link_rejects_unknown_company(tmp_path):
    import pytest
    db = tmp_path / "bd.sqlite3"
    observed = datetime.now(timezone.utc).isoformat()
    row = _candidate()
    row["project_url"] = "https://example.org"
    persist_token_candidates(db, [row], observed_at=observed)
    set_token_candidate_review_status(db, 1, "IN_REVIEW", actor="reviewer")
    _company_database(db)
    with pytest.raises(ValueError, match="does not exist"):
        link_token_candidate_to_company(db, 1, "missing", actor="reviewer")


def test_market_gap_assessment_is_persisted_and_cannot_be_promoted(tmp_path):
    import pytest
    db = tmp_path / "bd.sqlite3"
    observed = datetime.now(timezone.utc).isoformat()
    row = _candidate()
    row["market_gap_assessment"] = {
        "status": "MARKET_GAP_CANDIDATE",
        "signals": [{"code": "LARGE_CAP_LOW_TRADING_TURNOVER"}],
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "qualification_effect": "NONE",
    }
    persist_token_candidates(db, [row], observed_at=observed)
    item = list_token_candidates(db)["candidates"][0]
    assert item["market_gap_assessment"]["status"] == "MARKET_GAP_CANDIDATE"
    assert item["market_gap_assessment"]["qualification_usable"] is False

    row["market_gap_assessment"]["qualification_usable"] = True
    with pytest.raises(ValueError, match="remain unreviewed"):
        persist_token_candidates(db, [row], observed_at=observed)
