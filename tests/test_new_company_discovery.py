import sqlite3

import pytest

from bd_master.new_company_discovery import extract_domain_candidates, scan_database


def test_extracts_explicit_domain_mentions_and_deduplicates():
    result = extract_domain_candidates(
        "The firm works with AcmePay.com and acmepay.com; details at https://example.org.",
        excluded_domains={"example.org"},
    )
    assert [item["candidate_domain"] for item in result] == ["acmepay.com"]
    assert result[0]["qualification_usable"] is False
    assert result[0]["review_status"] == "UNREVIEWED"


def test_excludes_publisher_registered_domains_and_subdomains():
    result = extract_domain_candidates(
        "news.example.org covered https://known.com and team.known.com, plus newco.io",
        excluded_domains={"example.org", "known.com"},
    )
    assert [item["candidate_domain"] for item in result] == ["newco.io"]


def test_rejects_file_extensions_and_malformed_domains():
    result = extract_domain_candidates("See image.png, report.pdf, and bad..domain.com")
    assert result == []


def test_scan_dry_run_and_persist_are_separate(tmp_path):
    db = tmp_path / "leads.sqlite3"
    connection = sqlite3.connect(db)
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
        INSERT INTO companies VALUES('co1','Known Co','https://known.com');
        INSERT INTO discovery_signals VALUES(
            'sig1','crypto_payments','https://publisher.example/story',
            'NewCo launches merchant settlement',
            'NewCo.io expands business payments; known.com covered',
            NULL,'2026-12-23T10:00:00Z'
        );
    """)
    connection.commit()
    connection.close()

    dry = scan_database(db)
    assert dry["candidate_count"] == 1
    assert dry["newly_persisted"] == 0
    assert dry["safety"]["company_records_created"] == 0
    connection = sqlite3.connect(db)
    tables = {row[0] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    )}
    connection.close()
    assert "new_company_candidates" not in tables

    saved = scan_database(db, persist=True, actor="test")
    assert saved["newly_persisted"] == 1
    again = scan_database(db, persist=True, actor="test")
    assert again["newly_persisted"] == 0

    connection = sqlite3.connect(db)
    row = connection.execute(
        "SELECT candidate_domain,review_status,qualification_usable FROM new_company_candidates"
    ).fetchone()
    audit_count = connection.execute(
        "SELECT COUNT(*) FROM audit_events WHERE action='new_company_domain_candidate_saved'"
    ).fetchone()[0]
    connection.close()
    assert row == ("newco.io", "UNREVIEWED", 0)
    assert audit_count == 1


def test_invalid_actor_rejected(tmp_path):
    with pytest.raises(ValueError, match="actor"):
        scan_database(tmp_path / "missing.sqlite3", persist=True, actor=" ")
