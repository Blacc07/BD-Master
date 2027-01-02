import json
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



def test_web_search_domains_enter_first_party_research_queue_without_qualification(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    from bd_master.new_company_discovery import scan_web_search

    db = tmp_path / "web-company-discovery.sqlite3"
    SQLiteRepository(db)

    class Provider:
        def search(self, query, limit):
            return [
                {"title": "Acme Exchange seeks a market maker",
                 "url": "https://acmeexchange.example/markets",
                 "snippet": "Acme Exchange is seeking a market maker for its spot order book.",
                 "source": "DuckDuckGo HTML"},
                {"title": "Public project request",
                 "url": "https://x.com/acme/status/123",
                 "snippet": "We are seeking a market maker for the Acme Exchange listing.",
                 "source": "DuckDuckGo HTML"},
                {"title": "Industry coverage",
                 "url": "https://coindesk.com/story",
                 "snippet": "Exchange market structure news.",
                 "source": "DuckDuckGo HTML"},
            ]

    result = scan_web_search(
        db, pipeline="market_making_hft", persist=True,
        max_queries=1, provider=Provider(),
    )
    assert result["candidate_count"] == 1
    assert result["new_candidates_persisted"] == 1
    assert result["buying_intent_signal_count"] == 2
    assert result["new_buying_intent_signal_count"] == 2
    assert len(result["new_buying_intent_signals"]) == 2
    candidate = result["candidates"][0]
    assert candidate["candidate_domain"] == "acmeexchange.example"
    assert candidate["qualification_usable"] is False
    assert result["safety"]["company_records_created"] == 0
    assert result["safety"]["outreach_sent"] is False

    connection = sqlite3.connect(db)
    row = connection.execute(
        "SELECT candidate_domain,source_url,review_status,qualification_usable "
        "FROM new_company_candidates"
    ).fetchone()
    signal_count = connection.execute("SELECT COUNT(*) FROM discovery_signals").fetchone()[0]
    connection.close()
    assert row == (
        "acmeexchange.example", "https://acmeexchange.example/markets", "UNREVIEWED", 0,
    )
    assert signal_count == 3

    repeated = scan_web_search(
        db, pipeline="market_making_hft", persist=True,
        max_queries=1, provider=Provider(),
    )
    assert repeated["new_signals_persisted"] == 0
    assert repeated["new_candidates_persisted"] == 0
    assert repeated["new_buying_intent_signal_count"] == 0
    assert repeated["new_buying_intent_signals"] == []
    assert repeated["buying_intent_signal_count"] == 2



def test_web_search_domain_candidate_uses_existing_first_party_research_stage(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from bd_master.database.repository import SQLiteRepository
    from bd_master import new_company_research
    from bd_master.new_company_discovery import scan_web_search

    db = tmp_path / "web-company-first-party.sqlite3"
    SQLiteRepository(db)

    class Provider:
        def search(self, query, limit):
            return [{
                "title": "Acme Exchange",
                "url": "https://acmeexchange.example/about",
                "snippet": "Digital asset exchange order book and liquidity.",
                "source": "DuckDuckGo HTML",
            }]

    scan_web_search(db, pipeline="market_making_hft", persist=True,
                    max_queries=1, provider=Provider())

    def first_party(website, page_url, purpose):
        assert website == "https://acmeexchange.example"
        assert page_url == website
        assert purpose == "company"
        return {
            "source_url": website,
            "page_title": "Acme Exchange",
            "text": "Official exchange homepage.",
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "structured_data": [json.dumps({
                "@type": "Organization", "name": "Acme Exchange",
                "url": "https://acmeexchange.example/",
            })],
        }

    monkeypatch.setattr(new_company_research, "inspect_first_party_page", first_party)
    result = new_company_research.research_candidate(str(db), 1, persist=True)
    assert result["status"] == "FETCHED_UNREVIEWED"
    assert result["identity_candidates"][0]["company_name"] == "Acme Exchange"
    assert result["qualification_usable"] is False
    assert result["qualification_effect"] == "NONE"


def test_rss_publisher_reference_url_becomes_unreviewed_domain_candidate(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    from bd_master.new_company_discovery import scan_web_search

    db = tmp_path / "rss-reference-discovery.sqlite3"
    SQLiteRepository(db)

    class Provider:
        def search(self, query, limit):
            return [{
                "title": "Industry coverage of exchange liquidity",
                "url": "https://coindesk.com/story",
                "snippet": (
                    "Market update. Referenced publisher links: "
                    "https://acmeexchange.example/markets"
                ),
                "source": "Google News RSS",
            }]

    result = scan_web_search(
        db, pipeline="market_making_hft", persist=True,
        max_queries=1, provider=Provider(),
    )
    assert result["candidate_count"] == 1
    candidate = result["candidates"][0]
    assert candidate["candidate_domain"] == "acmeexchange.example"
    assert candidate["source_url"] == "https://coindesk.com/story"
    assert "https://acmeexchange.example/markets" in candidate["matched_text"]
    assert candidate["review_status"] == "UNREVIEWED"
    assert candidate["qualification_usable"] is False
    assert result["safety"]["company_records_created"] == 0
    assert result["safety"]["outreach_sent"] is False


def test_rss_reference_extraction_ignores_unmarked_and_unsafe_urls():
    from bd_master.new_company_discovery import _rss_reference_domains

    assert _rss_reference_domains(
        "An unrelated https://not-a-reference.example URL"
    ) == []
    result = _rss_reference_domains(
        "Referenced publisher links: "
        "https://safe.example/path "
        "http://insecure.example/ "
        "https://user:pass@credential.example/ "
        "https://unsafe-port.example:8443/ "
        "https://127.0.0.1/ "
        "https://safe.example/duplicate"
    )
    assert [domain for domain, _ in result] == ["safe.example"]


def test_public_x_and_telegram_results_are_not_company_domains(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    from bd_master.new_company_discovery import scan_web_search

    db = tmp_path / "social-source-discovery.sqlite3"
    SQLiteRepository(db)

    class Provider:
        def search(self, query, limit):
            return [
                {
                    "title": "Project seeks market-making support",
                    "url": "https://x.com/project/status/123",
                    "snippet": "Public post asking for a market maker.",
                    "source": "DuckDuckGo",
                },
                {
                    "title": "Public crypto BD channel",
                    "url": "https://t.me/s/public_bd_channel/123",
                    "snippet": "Public channel post seeking a liquidity provider.",
                    "source": "DuckDuckGo",
                },
            ]

    result = scan_web_search(
        db, pipeline="market_making_hft", persist=True,
        max_queries=1, provider=Provider(),
    )
    assert result["signal_count"] == 2
    assert result["candidate_count"] == 0



def test_public_x_and_telegram_posts_are_classified_as_unreviewed_buyer_intent_evidence(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    from bd_master.new_company_discovery import scan_web_search

    db = tmp_path / "public-social-buying-intent.sqlite3"
    SQLiteRepository(db)

    class Provider:
        def search(self, query, limit):
            return [
                {
                    "title": "Project seeks a market-making partner",
                    "url": "https://x.com/project/status/123",
                    "snippet": "We are seeking a market maker for our token markets.",
                    "source": "DuckDuckGo HTML",
                },
                {
                    "title": "Public BD channel request",
                    "url": "https://t.me/s/public_bd_channel/123",
                    "snippet": "We are looking for a liquidity provider for our exchange listing.",
                    "source": "DuckDuckGo HTML",
                },
            ]

    result = scan_web_search(
        db, pipeline="market_making_hft", persist=True,
        max_queries=1, provider=Provider(),
    )
    assert result["candidate_count"] == 0
    assert result["buying_intent_signal_count"] == 2
    assert {item["classification"] for item in result["buying_intent_signals"]} == {
        "ACTIVE_PROCUREMENT",
    }
    assert {item["source_type"] for item in result["buying_intent_signals"]} == {
        "PUBLIC_X_POST_OR_PROFILE",
        "PUBLIC_TELEGRAM_CHANNEL_OR_PROFILE",
    }
    assert {item["search_provider"] for item in result["buying_intent_signals"]} == {
        "DuckDuckGo HTML",
    }
    assert all(item["company_attribution_status"] == "UNVERIFIED"
               for item in result["buying_intent_signals"])
    assert all(item["verification_state"] == "UNREVIEWED"
               for item in result["buying_intent_signals"])
    assert all(item["qualification_effect"] == "NONE"
               for item in result["buying_intent_signals"])
    assert {item["source_url"] for item in result["buying_intent_signals"]} == {
        "https://x.com/project/status/123",
        "https://t.me/s/public_bd_channel/123",
    }

def test_web_search_dry_run_does_not_persist_signals_or_domain_candidates(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    from bd_master.new_company_discovery import scan_web_search

    db = tmp_path / "web-company-dry-run.sqlite3"
    SQLiteRepository(db)

    class Provider:
        def search(self, query, limit):
            return [{
                "title": "Acme Exchange seeks liquidity",
                "url": "https://acmeexchange.example/markets",
                "snippet": "Acme Exchange seeks a market maker.",
                "source": "DuckDuckGo HTML",
            }]

    result = scan_web_search(
        db, pipeline="market_making_hft", persist=False,
        max_queries=1, provider=Provider(),
    )
    assert result["candidate_count"] == 1
    assert result["new_candidates_persisted"] == 0
    assert result["new_signals_persisted"] == 0

    connection = sqlite3.connect(db)
    tables = {
        row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    signal_count = connection.execute("SELECT COUNT(*) FROM discovery_signals").fetchone()[0]
    connection.close()
    assert "new_company_candidates" not in tables
    assert signal_count == 0

