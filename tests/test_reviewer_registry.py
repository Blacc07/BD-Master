import sqlite3
from datetime import datetime, timezone

import pytest

from bd_master.auth.entra import (
    ReviewerAuthorizationError,
    ReviewerPrincipal,
    authorize_reviewer,
)
from bd_master.database.repository import SQLiteRepository


ISSUER = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
SUBJECT = "opaque-stable-subject"
TENANT = "11111111-2222-3333-4444-555555555555"


def seed_principal(repo, *, enabled=True, capabilities=("review:signals",)):
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        connection.execute(
            """INSERT INTO reviewer_principals(
                   issuer,subject,tenant_id,enabled,created_at,updated_at
               ) VALUES(?,?,?,?,?,?)""",
            (ISSUER, SUBJECT, TENANT, int(enabled), now, now),
        )
        for capability in capabilities:
            connection.execute(
                """INSERT INTO reviewer_capabilities(
                       issuer,subject,capability,granted_at,granted_by
                   ) VALUES(?,?,?,?,?)""",
                (ISSUER, SUBJECT, capability, now, "security-admin"),
            )


def principal():
    return ReviewerPrincipal(
        issuer=ISSUER,
        subject=SUBJECT,
        tenant_id=TENANT,
        client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        token_roles=frozenset({"Reviewer"}),
        auth_contexts=frozenset({"c1"}),
    )


def test_registry_returns_current_enabled_capabilities_by_stable_identity(tmp_path):
    repo = SQLiteRepository(tmp_path / "reviewers.sqlite3")
    seed_principal(repo)

    record = repo.get_reviewer_authorization((ISSUER, SUBJECT))

    assert record["issuer"] == ISSUER
    assert record["subject"] == SUBJECT
    assert record["tenant_id"] == TENANT
    assert record["enabled"] is True
    assert record["capabilities"] == frozenset({"review:signals"})
    assert record["updated_at"]


def test_registry_returns_none_for_unprovisioned_principal(tmp_path):
    repo = SQLiteRepository(tmp_path / "reviewers.sqlite3")
    assert repo.get_reviewer_authorization((ISSUER, SUBJECT)) is None


def test_registry_reports_disabled_principal_and_empty_capabilities(tmp_path):
    repo = SQLiteRepository(tmp_path / "reviewers.sqlite3")
    seed_principal(repo, enabled=False, capabilities=())

    record = repo.get_reviewer_authorization((ISSUER, SUBJECT))

    assert record["enabled"] is False
    assert record["capabilities"] == frozenset()


@pytest.mark.parametrize("identity", [
    None,
    "issuer:subject",
    ("issuer",),
    ("issuer", "subject", "extra"),
    (" ", "subject"),
    ("issuer", ""),
    (1, "subject"),
])
def test_registry_rejects_malformed_identity_key(tmp_path, identity):
    repo = SQLiteRepository(tmp_path / "reviewers.sqlite3")
    with pytest.raises(ValueError, match="issuer and subject"):
        repo.get_reviewer_authorization(identity)


def test_registry_lookup_integrates_with_fail_closed_authorization(tmp_path):
    repo = SQLiteRepository(tmp_path / "reviewers.sqlite3")
    seed_principal(repo)

    record = authorize_reviewer(
        principal(), "review:signals", repo.get_reviewer_authorization
    )

    assert record["capabilities"] == frozenset({"review:signals"})
    with pytest.raises(ReviewerAuthorizationError, match="lacks the required capability"):
        authorize_reviewer(
            principal(), "promote:company", repo.get_reviewer_authorization
        )


def test_registry_revocation_takes_effect_on_next_lookup(tmp_path):
    repo = SQLiteRepository(tmp_path / "reviewers.sqlite3")
    seed_principal(repo)
    authorize_reviewer(principal(), "review:signals", repo.get_reviewer_authorization)

    with repo._connect() as connection:
        connection.execute(
            "DELETE FROM reviewer_capabilities WHERE issuer=? AND subject=? AND capability=?",
            (ISSUER, SUBJECT, "review:signals"),
        )

    with pytest.raises(ReviewerAuthorizationError, match="lacks the required capability"):
        authorize_reviewer(
            principal(), "review:signals", repo.get_reviewer_authorization
        )


def test_registry_rejects_invalid_database_assignments(tmp_path):
    repo = SQLiteRepository(tmp_path / "reviewers.sqlite3")
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """INSERT INTO reviewer_principals(
                       issuer,subject,tenant_id,enabled,created_at,updated_at
                   ) VALUES(?,?,?,?,?,?)""",
                (ISSUER, SUBJECT, TENANT, 2, now, now),
            )
        connection.execute(
            """INSERT INTO reviewer_principals(
                   issuer,subject,tenant_id,enabled,created_at,updated_at
               ) VALUES(?,?,?,?,?,?)""",
            (ISSUER, SUBJECT, TENANT, 1, now, now),
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """INSERT INTO reviewer_capabilities(
                       issuer,subject,capability,granted_at,granted_by
                   ) VALUES(?,?,?,?,?)""",
                (ISSUER, SUBJECT, " ", now, "security-admin"),
            )

def test_registry_tenant_mismatch_fails_closed(tmp_path):
    repo = SQLiteRepository(tmp_path / "reviewers.sqlite3")
    seed_principal(repo)
    with repo._connect() as connection:
        connection.execute(
            "UPDATE reviewer_principals SET tenant_id=? WHERE issuer=? AND subject=?",
            ("99999999-2222-3333-4444-555555555555", ISSUER, SUBJECT),
        )

    with pytest.raises(ReviewerAuthorizationError, match="tenant does not match"):
        authorize_reviewer(
            principal(), "review:signals", repo.get_reviewer_authorization
        )

def test_audit_outbox_event_and_delivery_are_created_together(tmp_path):
    repo = SQLiteRepository(tmp_path / "audit-outbox.sqlite3")
    now = datetime.now(timezone.utc).isoformat()
    event_id = str(uuid.uuid4())
    payload = {"capability": "review:signals", "decision": "APPROVE"}

    with repo._connect() as connection:
        repo._insert_audit_outbox_event(
            connection,
            event_id=event_id,
            event_type="review.decision",
            actor_issuer=ISSUER,
            actor_subject=SUBJECT,
            entity_type="company",
            entity_id="company-123",
            payload=payload,
            occurred_at=now,
        )

    with repo._connect() as connection:
        event = connection.execute(
            "SELECT * FROM audit_outbox_events WHERE outbox_event_id=?",
            (event_id,),
        ).fetchone()
        delivery = connection.execute(
            "SELECT * FROM audit_outbox_delivery WHERE outbox_event_id=?",
            (event_id,),
        ).fetchone()

    assert json.loads(event["payload_json"]) == payload
    assert event["payload_sha256"] == hashlib.sha256(
        event["payload_json"].encode("utf-8")
    ).hexdigest()
    assert delivery["state"] == "PENDING"
    assert delivery["attempt_count"] == 0


def test_audit_outbox_event_is_immutable_but_delivery_can_advance(tmp_path):
    repo = SQLiteRepository(tmp_path / "audit-outbox-immutable.sqlite3")
    now = datetime.now(timezone.utc).isoformat()
    event_id = str(uuid.uuid4())
    with repo._connect() as connection:
        repo._insert_audit_outbox_event(
            connection, event_id=event_id, event_type="review.decision",
            actor_issuer=ISSUER, actor_subject=SUBJECT, entity_type="company",
            entity_id="company-123", payload={"decision": "REJECT"},
            occurred_at=now,
        )
    with repo._connect() as connection:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute(
                "UPDATE audit_outbox_events SET event_type='tampered' WHERE outbox_event_id=?",
                (event_id,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute(
                "DELETE FROM audit_outbox_events WHERE outbox_event_id=?",
                (event_id,),
            )
        connection.execute(
            """UPDATE audit_outbox_delivery
               SET state='IN_FLIGHT',attempt_count=1,lease_owner='worker-1',
                   lease_expires_at=?,updated_at=?
               WHERE outbox_event_id=?""",
            (now, now, event_id),
        )
    with repo._connect() as connection:
        state = connection.execute(
            "SELECT state FROM audit_outbox_delivery WHERE outbox_event_id=?",
            (event_id,),
        ).fetchone()["state"]
    assert state == "IN_FLIGHT"


def test_audit_outbox_insert_rolls_back_with_calling_transaction(tmp_path):
    repo = SQLiteRepository(tmp_path / "audit-outbox-rollback.sqlite3")
    now = datetime.now(timezone.utc).isoformat()
    event_id = str(uuid.uuid4())
    with pytest.raises(RuntimeError):
        with repo._connect() as connection:
            repo._insert_audit_outbox_event(
                connection, event_id=event_id, event_type="review.decision",
                actor_issuer=ISSUER, actor_subject=SUBJECT, entity_type="company",
                entity_id="company-123", payload={"decision": "APPROVE"},
                occurred_at=now,
            )
            raise RuntimeError("simulate protected state mutation failure")
    with repo._connect() as connection:
        assert connection.execute(
            "SELECT 1 FROM audit_outbox_events WHERE outbox_event_id=?",
            (event_id,),
        ).fetchone() is None
        assert connection.execute(
            "SELECT 1 FROM audit_outbox_delivery WHERE outbox_event_id=?",
            (event_id,),
        ).fetchone() is None


def test_audit_outbox_rejects_non_json_payload_values(tmp_path):
    repo = SQLiteRepository(tmp_path / "audit-outbox-invalid.sqlite3")
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        with pytest.raises(ValueError):
            repo._insert_audit_outbox_event(
                connection, event_id=str(uuid.uuid4()), event_type="review.decision",
                actor_issuer=ISSUER, actor_subject=SUBJECT, entity_type="company",
                entity_id="company-123", payload={"invalid": float("nan")},
                occurred_at=now,
            )

