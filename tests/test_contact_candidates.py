import sqlite3
from datetime import datetime, timezone

import pytest

from bd_master.research.contact_candidates import (
    list_public_contact_candidates,
    save_public_contact_candidates,
)


def database(path):
    connection = sqlite3.connect(path)
    connection.executescript("""
        CREATE TABLE companies (
            company_id TEXT PRIMARY KEY, name TEXT NOT NULL, website TEXT NOT NULL,
            country TEXT, created_at TEXT NOT NULL
        );
        CREATE TABLE audit_events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT, entity_id TEXT NOT NULL,
            action TEXT NOT NULL, actor TEXT NOT NULL, details_json TEXT NOT NULL,
            occurred_at TEXT NOT NULL
        );
        INSERT INTO companies VALUES ('co-1','Example Co','https://example.com',NULL,'2026-01-01T00:00:00+00:00');
    """)
    connection.commit()
    connection.close()


def candidate():
    return {
        "full_name": "Ada Example",
        "role": "Chief Technology Officer",
        "email": "ada@example.com",
        "source_url": "https://example.com/team",
        "source_type": "SCHEMA_ORG_PERSON_JSON_LD",
        "review_status": "UNREVIEWED",
        "qualification_effect": "NONE",
    }


def test_candidates_persist_unreviewed_with_provenance_and_audit(tmp_path):
    path = tmp_path / "bd.sqlite3"
    database(path)
    observed = datetime.now(timezone.utc).isoformat()
    inserted = save_public_contact_candidates(
        path, "co-1", [candidate()], source_url="https://example.com/team",
        retrieved_at=observed,
    )
    assert inserted == 1
    rows = list_public_contact_candidates(path, "co-1")
    assert len(rows) == 1
    assert rows[0]["full_name"] == "Ada Example"
    assert rows[0]["email"] == "ada@example.com"
    assert rows[0]["review_status"] == "UNREVIEWED"
    assert rows[0]["qualification_effect"] == "NONE"
    connection = sqlite3.connect(path)
    event = connection.execute("SELECT action FROM audit_events").fetchone()
    connection.close()
    assert event[0] == "public_contact_candidate_saved"


def test_duplicate_candidate_is_idempotent(tmp_path):
    path = tmp_path / "bd.sqlite3"
    database(path)
    kwargs = dict(source_url="https://example.com/team", retrieved_at=datetime.now(timezone.utc).isoformat())
    assert save_public_contact_candidates(path, "co-1", [candidate()], **kwargs) == 1
    assert save_public_contact_candidates(path, "co-1", [candidate()], **kwargs) == 0
    assert len(list_public_contact_candidates(path, "co-1")) == 1


def test_candidate_cannot_claim_another_source_url(tmp_path):
    path = tmp_path / "bd.sqlite3"
    database(path)
    item = candidate()
    item["source_url"] = "https://other.example/team"
    with pytest.raises(ValueError, match="match"):
        save_public_contact_candidates(
            path, "co-1", [item], source_url="https://example.com/team",
            retrieved_at=datetime.now(timezone.utc).isoformat(),
        )


def test_non_https_source_is_rejected(tmp_path):
    path = tmp_path / "bd.sqlite3"
    database(path)
    with pytest.raises(ValueError, match="HTTPS"):
        save_public_contact_candidates(
            path, "co-1", [candidate()], source_url="http://example.com/team",
            retrieved_at=datetime.now(timezone.utc).isoformat(),
        )


def test_unknown_company_is_rejected(tmp_path):
    path = tmp_path / "bd.sqlite3"
    database(path)
    with pytest.raises(KeyError, match="Unknown company"):
        save_public_contact_candidates(
            path, "missing", [candidate()], source_url="https://example.com/team",
            retrieved_at=datetime.now(timezone.utc).isoformat(),
        )
