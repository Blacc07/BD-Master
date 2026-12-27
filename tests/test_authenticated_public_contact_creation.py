from datetime import datetime, timezone

import pytest

from bd_master.auth.entra import ReviewerAuthorizationError, ReviewerPrincipal
from bd_master.auth.review_requests import create_review_action_request, decide_review_action_request
from bd_master.database.repository import SQLiteRepository


ISSUER = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
TENANT = "11111111-2222-3333-4444-555555555555"


def principal(subject):
    return ReviewerPrincipal(
        issuer=ISSUER, subject=subject, tenant_id=TENANT,
        client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        token_roles=frozenset({"Reviewer"}), auth_contexts=frozenset({"c1"}),
    )


def seeded_repository(tmp_path):
    repo = SQLiteRepository(tmp_path / "contact-create.sqlite3")
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        for subject in ("contact-maker", "contact-checker"):
            connection.execute(
                """INSERT INTO reviewer_principals(
                       issuer,subject,tenant_id,enabled,created_at,updated_at
                   ) VALUES(?,?,?,1,?,?)""",
                (ISSUER, subject, TENANT, now, now),
            )
            connection.execute(
                """INSERT INTO reviewer_capabilities(
                       issuer,subject,capability,granted_at,granted_by
                   ) VALUES(?,?,?,?,?)""",
                (ISSUER, subject, "contacts:review", now, "security-admin"),
            )
        connection.execute(
            "INSERT INTO companies(company_id,name,website,created_at) VALUES(?,?,?,?)",
            ("company-1", "Example Co", "https://example.com", now),
        )
    return repo


def request_contact(repo, *, email="alex@example.com", key="contact-create-maker-0001"):
    return create_review_action_request(
        repo, principal("contact-maker"), operation="contact.create",
        payload={
            "company_id": "company-1",
            "full_name": "Alex Example",
            "role": "Head of Trading",
            "source_url": "https://example.com/team",
            "publicly_listed": True,
            "email": email,
            "notes": "Maker proposes a publicly listed professional contact for independent review.",
        },
        notes="Submit this explicitly published company contact for checker approval.",
        idempotency_key=key,
    )


def test_direct_contact_creation_requires_checker_and_is_atomic(tmp_path):
    repo = seeded_repository(tmp_path)
    request = request_contact(repo)
    request_id = request["response"]["request_id"]
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM contacts").fetchone()[0] == 0

    result = decide_review_action_request(
        repo, principal("contact-checker"), request_id=request_id,
        decision="APPROVE", notes="Verified the person and role on the cited public company page.",
        idempotency_key="contact-create-checker-0001",
    )
    assert result["response"]["inserted"] is True
    assert result["response"]["created_by"] == "contact-checker"
    assert result["response"]["qualification_effect"] == "NONE"
    with repo._connect() as connection:
        contact = connection.execute("SELECT * FROM contacts").fetchone()
        request_row = connection.execute(
            "SELECT status,decided_by_subject FROM review_action_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
        events = connection.execute(
            "SELECT event_type,actor_subject FROM audit_outbox_events"
        ).fetchall()
    assert contact["full_name"] == "Alex Example"
    assert contact["publicly_listed"] == 1
    assert request_row["status"] == "APPROVED"
    assert request_row["decided_by_subject"] == "contact-checker"
    assert len(events) == 2
    assert {event["event_type"] for event in events} == {
        "review_action.requested", "public_contact.created",
    }
    created_event = next(event for event in events if event["event_type"] == "public_contact.created")
    assert created_event["actor_subject"] == "contact-checker"


def test_contact_creation_rejects_self_approval(tmp_path):
    repo = seeded_repository(tmp_path)
    request = request_contact(repo)
    with pytest.raises(ReviewerAuthorizationError, match="cannot approve their own"):
        decide_review_action_request(
            repo, principal("contact-maker"),
            request_id=request["response"]["request_id"], decision="APPROVE",
            notes="Attempted self approval.", idempotency_key="contact-create-self-approval",
        )
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM contacts").fetchone()[0] == 0


def test_contact_creation_rejects_non_public_contact_and_unsafe_source(tmp_path):
    repo = seeded_repository(tmp_path)
    payload = {
        "company_id": "company-1", "full_name": "Alex Example",
        "role": "Head of Trading", "source_url": "https://example.com/team",
        "publicly_listed": False,
        "notes": "Propose a contact for independent review.",
    }
    with pytest.raises(ValueError, match="publicly listed"):
        create_review_action_request(
            repo, principal("contact-maker"), operation="contact.create",
            payload=payload, idempotency_key="contact-private-request",
        )
    payload["publicly_listed"] = True
    payload["source_url"] = "http://example.com/team"
    with pytest.raises(ValueError, match="HTTPS"):
        create_review_action_request(
            repo, principal("contact-maker"), operation="contact.create",
            payload=payload, idempotency_key="contact-unsafe-url-request",
        )
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM review_action_requests").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM contacts").fetchone()[0] == 0
