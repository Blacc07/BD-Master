import json
import sqlite3
from datetime import datetime, timezone

import pytest

from bd_master import new_company_research


def _database(path):
    connection = sqlite3.connect(path)
    connection.executescript("""
        CREATE TABLE companies(company_id TEXT PRIMARY KEY,name TEXT,website TEXT,country TEXT,created_at TEXT);
        CREATE TABLE discovery_signals(
            signal_id TEXT PRIMARY KEY,pipeline TEXT,article_url TEXT,title TEXT,
            summary TEXT,company_id TEXT,observed_at TEXT,review_state TEXT,
            reviewed_by TEXT,reviewed_at TEXT,review_notes TEXT
        );
        CREATE TABLE opportunities(
            opportunity_id INTEGER PRIMARY KEY,company_id TEXT,pipeline TEXT,
            status TEXT,score REAL,reasons_json TEXT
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
            NULL,'2026-12-23T10:00:00Z','NEW',NULL,NULL,NULL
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
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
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



def _identity_page(website, page_url, purpose):
    result = _page(website, page_url, purpose)
    result["structured_data"] = [json.dumps({
        "@context": "https://schema.org",
        "@type": "Organization",
        "name": "New Firm Holdings",
        "legalName": "New Firm Holdings Limited",
        "url": "https://newfirm.io/",
        "@id": "https://newfirm.io/#organization",
    })]
    return result


def test_extracts_only_explicit_same_domain_organization_jsonld():
    page = {
        "source_url": "https://newfirm.io/",
        "retrieved_at": "2026-12-23T10:00:00+00:00",
        "structured_data": [
            json.dumps({"@graph": [
                {"@type": "Organization", "name": "New Firm", "url": "https://newfirm.io"},
                {"@type": "Person", "name": "Alex", "url": "https://newfirm.io/alex"},
                {"@type": "Organization", "name": "Impostor", "url": "https://other.test"},
                {"@type": "Organization", "name": "No URL"},
            ]})
        ],
    }
    result = new_company_research.extract_organization_identity_candidates(page, "newfirm.io")
    assert len(result) == 1
    assert result[0]["company_name"] == "New Firm"
    assert result[0]["qualification_usable"] is False
    assert result[0]["review_status"] == "UNREVIEWED"


def test_research_persists_jsonld_identity_candidate_without_creating_company(tmp_path, monkeypatch):
    db = tmp_path / "identity-candidate.sqlite3"
    _database(db)
    monkeypatch.setattr(new_company_research, "inspect_first_party_page", _identity_page)

    result = new_company_research.research_candidate(str(db), 1, persist=True, actor="research")
    assert result["identity_candidates"][0]["company_name"] == "New Firm Holdings"
    stored = new_company_research.list_identity_candidates(str(db), 1)
    assert len(stored) == 1
    assert stored[0]["review_status"] == "UNREVIEWED"
    assert stored[0]["qualification_usable"] == 0
    connection = sqlite3.connect(db)
    company_count = connection.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
    connection.close()
    assert company_count == 0


def test_analyst_approval_creates_company_shell_and_audits_without_qualifying(tmp_path, monkeypatch):
    db = tmp_path / "identity-approval.sqlite3"
    _database(db)
    monkeypatch.setattr(new_company_research, "inspect_first_party_page", _identity_page)
    new_company_research.research_candidate(str(db), 1, persist=True, actor="research")

    result = new_company_research.review_identity_candidate(
        str(db), 1, "APPROVE_COMPANY_IDENTITY", "analyst", "Verified legal entity and domain",
    )

    assert result["company_created"] is True
    assert result["qualification_effect"] == "NONE"
    connection = sqlite3.connect(db)
    company = connection.execute(
        "SELECT name,website FROM companies WHERE company_id=?",
        (result["created_company_id"],),
    ).fetchone()
    actions = [row[0] for row in connection.execute("SELECT action FROM audit_events")]
    connection.close()
    assert company == ("New Firm Holdings", "https://newfirm.io")
    connection = sqlite3.connect(db)
    opportunity = connection.execute(
        "SELECT pipeline,status,score FROM opportunities WHERE company_id=?",
        (result["created_company_id"],),
    ).fetchone()
    connection.close()
    assert opportunity == ("market_making_hft", "REVIEW_REQUIRED", 0.0)
    assert "company_identity_approved_from_jsonld" in actions
    assert "new_company_identity_candidate_reviewed" in actions
    connection = sqlite3.connect(db)
    signal = connection.execute(
        "SELECT company_id,review_state,reviewed_by FROM discovery_signals WHERE signal_id='sig1'"
    ).fetchone()
    connection.close()
    assert signal == (result["created_company_id"], "PROMOTED_TO_COMPANY", "analyst")
    assert new_company_research.list_identity_candidates(str(db), 1)[0]["review_decision"] == "APPROVE_COMPANY_IDENTITY"


def test_identity_rejection_does_not_create_company_and_review_is_one_time(tmp_path, monkeypatch):
    db = tmp_path / "identity-reject.sqlite3"
    _database(db)
    monkeypatch.setattr(new_company_research, "inspect_first_party_page", _identity_page)
    new_company_research.research_candidate(str(db), 1, persist=True, actor="research")

    result = new_company_research.review_identity_candidate(
        str(db), 1, "REJECT", "analyst", "Official organization claim not independently confirmed",
    )
    assert result["company_created"] is False
    connection = sqlite3.connect(db)
    assert connection.execute("SELECT COUNT(*) FROM companies").fetchone()[0] == 0
    connection.close()
    with pytest.raises(ValueError, match="already received"):
        new_company_research.review_identity_candidate(
            str(db), 1, "APPROVE_COMPANY_IDENTITY", "analyst",
        )


def test_identity_approval_rejects_existing_company_domain(tmp_path, monkeypatch):
    db = tmp_path / "identity-duplicate.sqlite3"
    _database(db)
    connection = sqlite3.connect(db)
    connection.execute(
        "INSERT INTO companies(company_id,name,website,country,created_at) VALUES(?,?,?,?,?)",
        ("existing", "Existing New Firm", "https://newfirm.io", None, "2026-12-23T00:00:00Z"),
    )
    connection.commit()
    connection.close()
    monkeypatch.setattr(new_company_research, "inspect_first_party_page", _identity_page)
    new_company_research.research_candidate(str(db), 1, persist=True, actor="research")

    with pytest.raises(ValueError, match="already registered"):
        new_company_research.review_identity_candidate(
            str(db), 1, "APPROVE_COMPANY_IDENTITY", "analyst",
        )



def test_identity_candidate_cli_list_and_review(monkeypatch, tmp_path, capsys):
    db = tmp_path / "identity-cli.sqlite3"
    _database(db)
    monkeypatch.setattr(new_company_research, "inspect_first_party_page", _identity_page)
    new_company_research.research_candidate(str(db), 1, persist=True, actor="research")

    new_company_research.main(["--db", str(db), "--list-identities", "--candidate-filter", "1"])
    listed = json.loads(capsys.readouterr().out)
    assert listed["identity_candidates"][0]["company_name"] == "New Firm Holdings"

    new_company_research.main([
        "--db", str(db), "--review-identity", "1",
        "--decision", "APPROVE_COMPANY_IDENTITY", "--actor", "analyst",
    ])
    reviewed = json.loads(capsys.readouterr().out)
    assert reviewed["company_created"] is True



def test_recent_persisted_homepage_is_not_refetched_within_cooldown(tmp_path, monkeypatch):
    db = tmp_path / "research-cooldown.sqlite3"
    _database(db)
    calls = []

    def counted_page(website, page_url, purpose):
        calls.append(page_url)
        result = _page(website, page_url, purpose)
        # Keep this cooldown test relative to the test run date; a fixed
        # historical fixture eventually expires and makes CI time-dependent.
        result["retrieved_at"] = datetime.now(timezone.utc).isoformat()
        return result

    monkeypatch.setattr(new_company_research, "inspect_first_party_page", counted_page)
    first = new_company_research.research_candidate(str(db), 1, persist=True, actor="test")
    second = new_company_research.research_candidate(str(db), 1, persist=True, actor="test")

    assert first["status"] == "FETCHED_UNREVIEWED"
    assert second["status"] == "SKIPPED_RECENTLY_RESEARCHED"
    assert second["identity_candidates_available"] == 0
    assert len(calls) == 1


def test_force_refresh_bypasses_new_company_homepage_cooldown(tmp_path, monkeypatch):
    db = tmp_path / "research-force-refresh.sqlite3"
    _database(db)
    calls = []

    def counted_page(website, page_url, purpose):
        calls.append(page_url)
        return _page(website, page_url, purpose)

    monkeypatch.setattr(new_company_research, "inspect_first_party_page", counted_page)
    new_company_research.research_candidate(str(db), 1, persist=True, actor="test")
    refreshed = new_company_research.research_candidate(
        str(db), 1, persist=True, actor="test", force_refresh=True,
    )

    assert refreshed["status"] == "FETCHED_UNREVIEWED"
    assert len(calls) == 2


def test_refresh_cooldown_configuration_is_bounded(tmp_path):
    db = tmp_path / "research-cooldown-config.sqlite3"
    _database(db)
    with pytest.raises(ValueError, match="refresh_after_days"):
        new_company_research.research_candidate(str(db), 1, refresh_after_days=0)



def test_authenticated_automated_analyst_registers_verified_identity_without_qualifying(tmp_path, monkeypatch):
    from bd_master.qualification.automated_analyst import verify_automated_decision_signature

    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", "test-only-secret-material-that-is-at-least-32-bytes-long")
    db = tmp_path / "automated-identity-registration.sqlite3"
    _database(db)
    monkeypatch.setattr(new_company_research, "inspect_first_party_page", _identity_page)
    new_company_research.research_candidate(str(db), 1, persist=True, actor="research")
    identity = new_company_research.list_identity_candidates(str(db), 1)[0]

    result = new_company_research.automatically_register_identity_candidate(
        str(db), identity["identity_candidate_id"],
    )

    assert result["status"] == "COMPANY_REGISTERED_FOR_RESEARCH"
    assert result["analyst"] == "bd-master-automated-analyst"
    assert result["qualification_eligible"] is False
    assert new_company_research.automatically_register_identity_candidate(
        str(db), identity["identity_candidate_id"],
    )["status"] == "ALREADY_DECIDED"

    connection = sqlite3.connect(db)
    company = connection.execute(
        "SELECT name,website FROM companies WHERE company_id=?",
        (result["company_id"],),
    ).fetchone()
    opportunity = connection.execute(
        "SELECT pipeline,status,score FROM opportunities WHERE company_id=?",
        (result["company_id"],),
    ).fetchone()
    signal = connection.execute(
        "SELECT company_id,review_state,reviewed_by FROM discovery_signals WHERE signal_id='sig1'"
    ).fetchone()
    audit = connection.execute(
        "SELECT details_json,actor FROM audit_events WHERE action='company_identity_automatically_registered'"
    ).fetchone()
    connection.close()

    assert company == ("New Firm Holdings", "https://newfirm.io")
    assert opportunity == ("market_making_hft", "REVIEW_REQUIRED", 0.0)
    assert signal == (result["company_id"], "PROMOTED_TO_COMPANY", "bd-master-automated-analyst")
    details = json.loads(audit[0])
    assert audit[1] == "bd-master-automated-analyst"
    assert verify_automated_decision_signature(details["signed_analyst_decision"])
    assert new_company_research.list_identity_candidates(str(db), 1)[0]["review_decision"] == "APPROVE_COMPANY_IDENTITY"


def test_automated_identity_registration_fails_closed_without_service_credential(tmp_path, monkeypatch):
    from bd_master.qualification.automated_analyst import AnalystAuthenticationError

    monkeypatch.delenv("BD_MASTER_ANALYST_KEY", raising=False)
    db = tmp_path / "automated-identity-no-key.sqlite3"
    _database(db)
    monkeypatch.setattr(new_company_research, "inspect_first_party_page", _identity_page)
    new_company_research.research_candidate(str(db), 1, persist=True, actor="research")
    identity = new_company_research.list_identity_candidates(str(db), 1)[0]

    with pytest.raises(AnalystAuthenticationError, match="BD_MASTER_ANALYST_KEY"):
        new_company_research.automatically_register_identity_candidate(
            str(db), identity["identity_candidate_id"],
        )

    connection = sqlite3.connect(db)
    assert connection.execute("SELECT COUNT(*) FROM companies").fetchone()[0] == 0
    connection.close()


def test_research_candidate_fetches_and_persists_bounded_buyer_intent_pages(tmp_path, monkeypatch):
    db = tmp_path / "related-research.sqlite3"
    _database(db)
    homepage = _identity_page("https://newfirm.io", "https://newfirm.io", "company")
    homepage["links"] = [{"href": "/procurement", "label": "Procurement and RFPs"}]
    related = {
        "purpose": "buying_mandates",
        "source_url": "https://newfirm.io/procurement",
        "page_title": "Procurement",
        "text": "New Firm Holdings seeks external liquidity and payment partners.",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "structured_data": [json.dumps({
            "@type": "Organization", "name": "New Firm Holdings",
            "url": "https://newfirm.io/",
        })],
    }
    monkeypatch.setattr(new_company_research, "inspect_first_party_page", lambda *args, **kwargs: homepage)
    calls = []
    def fetch_related(website, **kwargs):
        calls.append((website, kwargs))
        return {
            "record_type": "FIRST_PARTY_RESEARCH_PAGE_BATCH",
            "pages": {"buying_mandates": [{
                "status": "FETCHED_UNREVIEWED", "observation": related,
            }]},
            "candidate_pages_attempted": 1,
            "candidate_pages_fetched": 1,
            "qualification_effect": "NONE",
        }
    monkeypatch.setattr(new_company_research, "fetch_discovered_research_pages", fetch_related)

    result = new_company_research.research_candidate(str(db), 1, persist=True, actor="research")

    assert calls and calls[0][0] == "https://newfirm.io"
    assert "buying_mandates" in calls[0][1]["include_categories"]
    assert result["related_pages_researched"] == 1
    assert result["related_pages_persisted"] == 1
    assert result["identity_candidates_persisted"] == 2
    assert result["qualification_effect"] == "NONE"
    assert result["qualification_usable"] is False

    with sqlite3.connect(db) as connection:
        observations = connection.execute(
            "SELECT source_url,review_status,qualification_usable FROM new_company_domain_observations ORDER BY source_url"
        ).fetchall()
        related_events = connection.execute(
            "SELECT COUNT(*) FROM audit_events WHERE action='new_company_related_page_observation_saved'"
        ).fetchone()[0]
        company_count = connection.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
    assert observations == [
        ("https://newfirm.io", "UNREVIEWED", 0),
        ("https://newfirm.io/procurement", "UNREVIEWED", 0),
    ]
    assert related_events == 1
    assert company_count == 0
