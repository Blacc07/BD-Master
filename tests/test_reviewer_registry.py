import hashlib
import json
import sqlite3
import uuid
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

def create_outbox_event(repo, event_id):
    now = "2026-12-26T10:00:00+00:00"
    with repo._connect() as connection:
        repo._insert_audit_outbox_event(
            connection, event_id=event_id, event_type="review.decision",
            actor_issuer=ISSUER, actor_subject=SUBJECT, entity_type="company",
            entity_id="company-123", payload={"decision": "APPROVE"},
            occurred_at=now,
        )


def test_audit_outbox_claim_is_exclusive_until_lease_expiry(tmp_path):
    repo = SQLiteRepository(tmp_path / "audit-outbox-lease.sqlite3")
    event_id = str(uuid.uuid4())
    create_outbox_event(repo, event_id)

    first = repo.claim_audit_outbox_batch(
        worker_id="worker-a", now="2026-12-26T10:01:00+00:00",
        lease_expires_at="2026-12-26T10:05:00+00:00",
    )
    second = repo.claim_audit_outbox_batch(
        worker_id="worker-b", now="2026-12-26T10:02:00+00:00",
        lease_expires_at="2026-12-26T10:06:00+00:00",
    )

    assert [item["outbox_event_id"] for item in first] == [event_id]
    assert second == []


def test_audit_outbox_expired_lease_can_be_reclaimed_and_old_worker_cannot_ack(tmp_path):
    repo = SQLiteRepository(tmp_path / "audit-outbox-expiry.sqlite3")
    event_id = str(uuid.uuid4())
    create_outbox_event(repo, event_id)
    repo.claim_audit_outbox_batch(
        worker_id="worker-a", now="2026-12-26T10:01:00+00:00",
        lease_expires_at="2026-12-26T10:05:00+00:00",
    )

    reclaimed = repo.claim_audit_outbox_batch(
        worker_id="worker-b", now="2026-12-26T10:05:00+00:00",
        lease_expires_at="2026-12-26T10:09:00+00:00",
    )

    assert [item["outbox_event_id"] for item in reclaimed] == [event_id]
    assert not repo.acknowledge_audit_outbox_event(
        event_id=event_id, worker_id="worker-a",
        sink_receipt="receipt-a", now="2026-12-26T10:06:00+00:00",
    )
    assert repo.acknowledge_audit_outbox_event(
        event_id=event_id, worker_id="worker-b",
        sink_receipt="receipt-b", now="2026-12-26T10:06:00+00:00",
    )


def test_audit_outbox_retry_releases_only_current_worker_lease(tmp_path):
    repo = SQLiteRepository(tmp_path / "audit-outbox-retry.sqlite3")
    event_id = str(uuid.uuid4())
    create_outbox_event(repo, event_id)
    repo.claim_audit_outbox_batch(
        worker_id="worker-a", now="2026-12-26T10:01:00+00:00",
        lease_expires_at="2026-12-26T10:05:00+00:00",
    )

    assert not repo.retry_audit_outbox_event(
        event_id=event_id, worker_id="worker-b",
        available_at="2026-12-26T10:10:00+00:00",
        now="2026-12-26T10:02:00+00:00", error_code="SINK_TIMEOUT",
    )
    assert repo.retry_audit_outbox_event(
        event_id=event_id, worker_id="worker-a",
        available_at="2026-12-26T10:10:00+00:00",
        now="2026-12-26T10:02:00+00:00", error_code="SINK_TIMEOUT",
    )
    assert repo.claim_audit_outbox_batch(
        worker_id="worker-b", now="2026-12-26T10:09:00+00:00",
        lease_expires_at="2026-12-26T10:12:00+00:00",
    ) == []
    assert len(repo.claim_audit_outbox_batch(
        worker_id="worker-b", now="2026-12-26T10:10:00+00:00",
        lease_expires_at="2026-12-26T10:12:00+00:00",
    )) == 1

def test_reviewer_operation_policy_uses_fixed_capability_mapping(tmp_path):
    from bd_master.auth.policy import (
        REVIEW_OPERATION_CAPABILITIES,
        authorize_reviewer_operation,
    )

    repo = SQLiteRepository(tmp_path / "reviewer-operation-policy.sqlite3")
    seed_principal(repo, capabilities=("signals:review",))

    record = authorize_reviewer_operation(
        principal(), "signal.review", repo.get_reviewer_authorization
    )

    assert record["capabilities"] == frozenset({"signals:review"})
    assert REVIEW_OPERATION_CAPABILITIES["signal.review"] == "signals:review"
    with pytest.raises(ReviewerAuthorizationError, match="lacks the required capability"):
        authorize_reviewer_operation(
            principal(), "signal.promote", repo.get_reviewer_authorization
        )
    with pytest.raises(ReviewerAuthorizationError, match="operation is not recognized"):
        authorize_reviewer_operation(
            principal(), "signals:review", repo.get_reviewer_authorization
        )


def test_reviewer_operation_policy_rejects_request_controlled_unknown_operation(tmp_path):
    from bd_master.auth.policy import authorize_reviewer_operation

    repo = SQLiteRepository(tmp_path / "reviewer-operation-unknown.sqlite3")
    seed_principal(repo, capabilities=("reviewers:administer",))
    with pytest.raises(ReviewerAuthorizationError, match="operation is not recognized"):
        authorize_reviewer_operation(
            principal(), "reviewers:administer", repo.get_reviewer_authorization
        )

def test_audit_outbox_retry_requires_unexpired_current_lease(tmp_path):
    repo = SQLiteRepository(tmp_path / "audit-outbox-expired-retry.sqlite3")
    event_id = str(uuid.uuid4())
    create_outbox_event(repo, event_id)
    repo.claim_audit_outbox_batch(
        worker_id="worker-a", now="2026-12-26T10:01:00+00:00",
        lease_expires_at="2026-12-26T10:05:00+00:00",
    )

    assert not repo.retry_audit_outbox_event(
        event_id=event_id, worker_id="worker-a",
        available_at="2026-12-26T10:10:00+00:00",
        now="2026-12-26T10:05:00+00:00", error_code="SINK_TIMEOUT",
    )


def test_audit_outbox_dead_letter_requires_attempt_limit_and_live_lease(tmp_path):
    repo = SQLiteRepository(tmp_path / "audit-outbox-dead-letter.sqlite3")
    event_id = str(uuid.uuid4())
    create_outbox_event(repo, event_id)
    repo.claim_audit_outbox_batch(
        worker_id="worker-a", now="2026-12-26T10:01:00+00:00",
        lease_expires_at="2026-12-26T10:05:00+00:00",
    )

    assert not repo.dead_letter_audit_outbox_event(
        event_id=event_id, worker_id="worker-a",
        now="2026-12-26T10:02:00+00:00", error_code="SINK_FAILURE",
        max_attempts=2,
    )
    assert repo.dead_letter_audit_outbox_event(
        event_id=event_id, worker_id="worker-a",
        now="2026-12-26T10:02:00+00:00", error_code="SINK_FAILURE",
        max_attempts=1,
    )
    assert repo.claim_audit_outbox_batch(
        worker_id="worker-b", now="2026-12-26T10:03:00+00:00",
        lease_expires_at="2026-12-26T10:06:00+00:00",
    ) == []

def test_reviewer_operation_policy_enforces_maker_checker_separation(tmp_path):
    from bd_master.auth.policy import authorize_independent_reviewer_operation

    repo = SQLiteRepository(tmp_path / "reviewer-maker-checker.sqlite3")
    seed_principal(repo, capabilities=("evidence:review",))
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        connection.execute(
            """INSERT INTO reviewer_principals(
                   issuer,subject,tenant_id,enabled,created_at,updated_at
               ) VALUES(?,?,?,?,?,?)""",
            (ISSUER, "different-maker", TENANT, 1, now, now),
        )
        connection.execute(
            """INSERT INTO reviewer_capabilities(
                   issuer,subject,capability,granted_at,granted_by
               ) VALUES(?,?,?,?,?)""",
            (ISSUER, "different-maker", "evidence:review", now, "security-admin"),
        )

    with pytest.raises(ReviewerAuthorizationError, match="cannot approve their own action"):
        authorize_independent_reviewer_operation(
            principal(), "first_party_verification.review",
            principal().principal_id, repo.get_reviewer_authorization,
        )

    record = authorize_independent_reviewer_operation(
        principal(), "first_party_verification.review",
        (ISSUER, "different-maker"),
        repo.get_reviewer_authorization,
    )
    assert record["enabled"] is True


def test_reviewer_operation_policy_requires_valid_maker_identity(tmp_path):
    from bd_master.auth.policy import authorize_independent_reviewer_operation

    repo = SQLiteRepository(tmp_path / "reviewer-maker-checker-invalid.sqlite3")
    with pytest.raises(ReviewerAuthorizationError, match="stable maker identity"):
        authorize_independent_reviewer_operation(
            principal(), "first_party_verification.review",
            ("issuer", " "), repo.get_reviewer_authorization,
        )

def test_audit_outbox_delivery_cannot_be_deleted_or_reopened_after_ack(tmp_path):
    repo = SQLiteRepository(tmp_path / "audit-outbox-terminal.sqlite3")
    event_id = str(uuid.uuid4())
    create_outbox_event(repo, event_id)
    repo.claim_audit_outbox_batch(
        worker_id="worker-a", now="2026-12-26T10:01:00+00:00",
        lease_expires_at="2026-12-26T10:05:00+00:00",
    )
    assert repo.acknowledge_audit_outbox_event(
        event_id=event_id, worker_id="worker-a",
        sink_receipt="immutable-receipt", now="2026-12-26T10:02:00+00:00",
    )

    with repo._connect() as connection:
        with pytest.raises(sqlite3.IntegrityError, match="state transition"):
            connection.execute(
                """UPDATE audit_outbox_delivery SET state='RETRY',
                       acknowledged_at=NULL,sink_receipt=NULL
                   WHERE outbox_event_id=?""",
                (event_id,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="cannot be deleted"):
            connection.execute(
                "DELETE FROM audit_outbox_delivery WHERE outbox_event_id=?",
                (event_id,),
            )

def test_audit_outbox_bounds_payload_size_and_sink_receipt(tmp_path):
    repo = SQLiteRepository(tmp_path / "audit-outbox-bounds.sqlite3")
    now = "2026-12-26T10:00:00+00:00"
    with repo._connect() as connection:
        with pytest.raises(ValueError, match="64 KiB"):
            repo._insert_audit_outbox_event(
                connection, event_id=str(uuid.uuid4()), event_type="review.decision",
                actor_issuer=ISSUER, actor_subject=SUBJECT, entity_type="company",
                entity_id="company-123", payload={"large": "x" * 65536},
                occurred_at=now,
            )

    event_id = str(uuid.uuid4())
    create_outbox_event(repo, event_id)
    repo.claim_audit_outbox_batch(
        worker_id="worker-a", now="2026-12-26T10:01:00+00:00",
        lease_expires_at="2026-12-26T10:05:00+00:00",
    )
    with pytest.raises(ValueError, match="bounded"):
        repo.acknowledge_audit_outbox_event(
            event_id=event_id, worker_id="worker-a",
            sink_receipt="r" * 513, now="2026-12-26T10:02:00+00:00",
        )

def test_review_idempotency_returns_original_result_for_same_principal_and_payload(tmp_path):
    from bd_master.database.repository import SQLiteRepository

    repo = SQLiteRepository(tmp_path / "review-idempotency.sqlite3")
    key = "idempotency-key-0001"
    request = {"operation": "signal.review", "signal_id": "signal-1", "decision": "DISMISS"}
    with repo._connect() as connection:
        reserved = repo.reserve_review_idempotency(
            connection, issuer=ISSUER, subject=SUBJECT,
            idempotency_key=key, request_payload=request,
            now="2026-12-26T10:00:00+00:00",
        )
        assert reserved["replayed"] is False
        repo.complete_review_idempotency(
            connection, issuer=ISSUER, subject=SUBJECT,
            idempotency_key=key,
            response={"review_id": "review-123", "state": "DISMISSED"},
            completed_at="2026-12-26T10:00:01+00:00",
        )

    with repo._connect() as connection:
        replay = repo.reserve_review_idempotency(
            connection, issuer=ISSUER, subject=SUBJECT,
            idempotency_key=key, request_payload=request,
            now="2026-12-26T10:05:00+00:00",
        )

    assert replay["replayed"] is True
    assert replay["response"] == {"review_id": "review-123", "state": "DISMISSED"}
    assert replay["completed_at"] == "2026-12-26T10:00:01+00:00"


def test_review_idempotency_rejects_same_key_with_changed_request(tmp_path):
    from bd_master.database.repository import IdempotencyConflictError

    repo = SQLiteRepository(tmp_path / "review-idempotency-conflict.sqlite3")
    key = "idempotency-key-0002"
    with repo._connect() as connection:
        repo.reserve_review_idempotency(
            connection, issuer=ISSUER, subject=SUBJECT,
            idempotency_key=key, request_payload={"decision": "APPROVE"},
            now="2026-12-26T10:00:00+00:00",
        )
    with repo._connect() as connection:
        with pytest.raises(IdempotencyConflictError, match="different request"):
            repo.reserve_review_idempotency(
                connection, issuer=ISSUER, subject=SUBJECT,
                idempotency_key=key, request_payload={"decision": "REJECT"},
                now="2026-12-26T10:01:00+00:00",
            )


def test_review_idempotency_scope_includes_authenticated_principal(tmp_path):
    repo = SQLiteRepository(tmp_path / "review-idempotency-principal.sqlite3")
    key = "idempotency-key-0003"
    with repo._connect() as connection:
        first = repo.reserve_review_idempotency(
            connection, issuer=ISSUER, subject=SUBJECT,
            idempotency_key=key, request_payload={"operation": "signal.review"},
            now="2026-12-26T10:00:00+00:00",
        )
    with repo._connect() as connection:
        second = repo.reserve_review_idempotency(
            connection, issuer=ISSUER, subject="different-subject",
            idempotency_key=key, request_payload={"operation": "signal.review"},
            now="2026-12-26T10:00:00+00:00",
        )
    assert first["replayed"] is False
    assert second["replayed"] is False


def test_review_idempotency_request_and_result_are_immutable(tmp_path):
    repo = SQLiteRepository(tmp_path / "review-idempotency-immutable.sqlite3")
    key = "idempotency-key-0004"
    with repo._connect() as connection:
        repo.reserve_review_idempotency(
            connection, issuer=ISSUER, subject=SUBJECT,
            idempotency_key=key, request_payload={"operation": "signal.review"},
            now="2026-12-26T10:00:00+00:00",
        )
        repo.complete_review_idempotency(
            connection, issuer=ISSUER, subject=SUBJECT,
            idempotency_key=key, response={"result": "ok"},
            completed_at="2026-12-26T10:00:01+00:00",
        )
    with repo._connect() as connection:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute(
                """UPDATE review_idempotency_requests SET request_sha256=?
                   WHERE issuer=? AND subject=? AND idempotency_key=?""",
                ("0" * 64, ISSUER, SUBJECT, key),
            )
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute(
                """DELETE FROM review_idempotency_results
                   WHERE issuer=? AND subject=? AND idempotency_key=?""",
                (ISSUER, SUBJECT, key),
            )


def test_review_idempotency_reservation_rolls_back_with_parent_transaction(tmp_path):
    repo = SQLiteRepository(tmp_path / "review-idempotency-rollback.sqlite3")
    key = "idempotency-key-0005"
    with pytest.raises(RuntimeError):
        with repo._connect() as connection:
            repo.reserve_review_idempotency(
                connection, issuer=ISSUER, subject=SUBJECT,
                idempotency_key=key, request_payload={"operation": "signal.review"},
                now="2026-12-26T10:00:00+00:00",
            )
            raise RuntimeError("simulate failed protected operation")
    with repo._connect() as connection:
        assert connection.execute(
            """SELECT 1 FROM review_idempotency_requests
               WHERE issuer=? AND subject=? AND idempotency_key=?""",
            (ISSUER, SUBJECT, key),
        ).fetchone() is None

def test_audit_outbox_rejects_naive_or_non_future_lease_timestamps(tmp_path):
    repo = SQLiteRepository(tmp_path / "audit-outbox-time-validation.sqlite3")
    with pytest.raises(ValueError, match="timezone"):
        repo.claim_audit_outbox_batch(
            worker_id="worker-a", now="2026-12-26T10:00:00",
            lease_expires_at="2026-12-26T10:05:00+00:00",
        )
    with pytest.raises(ValueError, match="later than"):
        repo.claim_audit_outbox_batch(
            worker_id="worker-a", now="2026-12-26T10:00:00+00:00",
            lease_expires_at="2026-12-26T09:59:00+00:00",
        )


@pytest.mark.parametrize("key", [
    "short",
    "contains spaces-123",
    "control\\ncharacter-123",
    "unicode-ключ-123456",
])
def test_review_idempotency_rejects_unsafe_keys(tmp_path, key):
    repo = SQLiteRepository(tmp_path / "review-idempotency-key-validation.sqlite3")
    with repo._connect() as connection:
        with pytest.raises(ValueError, match="safe ASCII"):
            repo.reserve_review_idempotency(
                connection, issuer=ISSUER, subject=SUBJECT,
                idempotency_key=key, request_payload={"operation": "signal.review"},
                now="2026-12-26T10:00:00+00:00",
            )

