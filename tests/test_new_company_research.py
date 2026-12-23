import json
import sqlite3

import pytest

from bd_master import new_company_research


def _database(path):
    connection = sqlite3.connect(path)
    connection.executescript("""
        CREATE TABLE companies(company_id TEXT PRIMARY KEY,name TEXT,website TEXT);
        CREATE TABLE discovery_signals(
            signal_id TEXT PRIMARY KEY,pipeline TEXT,article_url TEXT,title TEXT,
            summary TEXT,company_id TEXT,observed_at TEXT
        );
        CREATE TABLE audit_events(
            event_id INTEGER PRIMARY KEY,entity_id TEXT,action TEXT,actor TEXT,
            details_json TEXT,occurred_at TEXT
        );
        CREATE TABLE new_company_candidates(
            candidate_id INTEGER PRIMARY KEY,signal_id TEXT,pipeline TEXT,source_url TEXT,
            candidate_domain TEXT,status TEXT,review_status TEXT,qualification_usable INTEGER
        );
        INSERT INTO discovery_signals VALUES(
            'sig1','market_making_hft','https://news.example/story','New firm','newfirm.io',
            NULL,'2026-12-23T10:00:00Z'
        );
        INSERT INTO new_company_candidates VALUES(
            1,'sig1','market_making_hft','https://news.example/story','newfirm.io',
            'DOMAIN_MENTION_CANDIDATE','UNREVIEWED',0
        );
    """)
    connection.commit()
    connection.close()


def _page(website, page_url, purpose):
    assert website == "https://newfirm.io"
    assert page_url == website
    assert purpose == "company"
    return {
        "source_url": website,
        "page_title": "New Firm | Institutional Liquidity",
        "text": "Public homepage text about the company.",
        "retrieved_at": "2026-12-23T10:00:00+00:00",
    }


def test_research_is_dry_run_by_default_and_does_not_write(tmp_path, monkeypatch):
    db = tmp_path / "research.sqlite3"
    _database(db)
    monkeypatch.setattr(new_company_research, "inspect_first_party_page", _page)

    result = new_company_research.research_candidate(str(db), 1)
    assert result["status"] == "FETCHED_UNREVIEWED"
    assert result["persisted"] is False
    connection = sqlite3.connect(db)
    tables = {row[0] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    )}
    connection.close()
    assert "new_company_domain_observations" not in tables


def test_research_persists_only_non_qualifying_observation(tmp_path, monkeypatch):
    db = tmp_path / "research.sqlite3"
    _database(db)
    monkeypatch.setattr(new_company_research, "inspect_first_party_page", _page)

    result = new_company_research.research_candidate(str(db), 1, persist=True, actor="test")
    assert result["newly_persisted"] is True
    assert result["qualification_usable"] is False
    connection = sqlite3.connect(db)
    row = connection.execute("""
        SELECT review_status,qualification_usable,observation_json
        FROM new_company_domain_observations
    """).fetchone()
    audit_count = connection.execute(
        "SELECT COUNT(*) FROM audit_events WHERE action='new_company_homepage_observation_saved'"
    ).fetchone()[0]
    connection.close()
    assert row[0:2] == ("UNREVIEWED", 0)
    assert json.loads(row[2])["status"] == "FETCHED_UNREVIEWED"
    assert audit_count == 1


def test_fetch_failure_is_reported_without_persistence(tmp_path, monkeypatch):
    db = tmp_path / "research.sqlite3"
    _database(db)

    def fail(*args, **kwargs):
        raise ValueError("private host blocked")

    monkeypatch.setattr(new_company_research, "inspect_first_party_page", fail)
    result = new_company_research.research_candidate(str(db), 1, persist=True)
    assert result["status"] == "FETCH_FAILED"
    assert result["persisted"] is False


def test_unknown_candidate_and_invalid_id_fail_closed(tmp_path):
    db = tmp_path / "research.sqlite3"
    _database(db)
    with pytest.raises(ValueError, match="positive integer"):
        new_company_research.research_candidate(str(db), 0)
    with pytest.raises(KeyError, match="Unknown"):
        new_company_research.research_candidate(str(db), 999)
