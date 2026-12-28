import json
import sqlite3
from datetime import datetime, timezone

import pytest

from bd_master.auth.entra import ReviewerAuthorizationError, ReviewerPrincipal
from bd_master.auth.transactions import execute_protected_review_transaction
from bd_master.database.repository import IdempotencyConflictError, SQLiteRepository


ISSUER = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
SUBJECT = "reviewer-subject"
TENANT = "11111111-2222-3333-4444-555555555555"


def principal(subject=SUBJECT):
    return ReviewerPrincipal(
        issuer=ISSUER,
        subject=subject,
        tenant_id=TENANT,
        client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        token_roles=frozenset({"Reviewer"}),
        auth_contexts=frozenset({"c1"}),
        token_fingerprint="f" * 64,
    )


def repository(tmp_path, capabilities=("companies:promote",)):
    repo = SQLiteRepository(tmp_path / "review-transaction.sqlite3")
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        connection.execute(
            """INSERT INTO reviewer_principals(
                   issuer,subject,tenant_id,enabled,created_at,updated_at
               ) VALUES(?,?,?,?,?,?)""",
            (ISSUER, SUBJECT, TENANT, 1, now, now),
        )
        for capability in capabilities:
            connection.execute(
                """INSERT INTO reviewer_capabilities(
                       issuer,subject,capability,granted_at,granted_by
                   ) VALUES(?,?,?,?,?)""",
                (ISSUER, SUBJECT, capability, now, "security-admin"),
            )
        connection.execute(
            """INSERT INTO reviewer_principals(
                   issuer,subject,tenant_id,enabled,created_at,updated_at
               ) VALUES(?,?,?,?,?,?)""",
            (ISSUER, "different-maker", TENANT, 1, now, now),
        )
        for capability in capabilities:
            connection.execute(
                """INSERT INTO reviewer_capabilities(
                       issuer,subject,capability,granted_at,granted_by
                   ) VALUES(?,?,?,?,?)""",
                (ISSUER, "different-maker", capability, now, "security-admin"),
            )
    return repo


def execute(repo, *, key="review-transaction-key-0001", mutation=None,
            request=None, maker=(ISSUER, "different-maker")):
    def default_mutation(connection):
        connection.execute(
            """INSERT INTO companies(company_id,name,website,created_at)
               VALUES('company-1','Example','https://example.com',?)""",
            (datetime.now(timezone.utc).isoformat(),),
        )
        return {"company_id": "company-1", "status": "REVIEW_REQUIRED"}

    return execute_protected_review_transaction(
        repo, principal(), "signal.promote",
        idempotency_key=key,
        request_payload=request or {"signal_id": "signal-1", "decision": "PROMOTE"},
        event_type="signal.reviewed",
        entity_type="signal",
        entity_id="signal-1",
        audit_payload={"decision": "DISMISS"},
        mutation=mutation or default_mutation,
        maker_principal_id=maker,
    )


def test_protected_transaction_commits_mutation_audit_and_idempotency_together(tmp_path):
    repo = repository(tmp_path)
    result = execute(repo)

    assert result["replayed"] is False
    assert result["response"]["company_id"] == "company-1"
    with repo._connect() as connection:
        assert connection.execute("SELECT 1 FROM companies WHERE company_id='company-1'").fetchone()
        event = connection.execute("SELECT * FROM audit_outbox_events").fetchone()
        delivery = connection.execute("SELECT * FROM audit_outbox_delivery").fetchone()
        idem = connection.execute("SELECT * FROM review_idempotency_results").fetchone()
    assert event["event_type"] == "signal.reviewed"
    assert event["actor_issuer"] == ISSUER
    assert event["actor_subject"] == SUBJECT
    event_payload = json.loads(event["payload_json"])
    assert event_payload["operation"] == "signal.promote"
    assert event_payload["authentication"] == {
        "client_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        "auth_contexts": ["c1"],
        "token_fingerprint": "f" * 64,
    }
    assert delivery["state"] == "PENDING"
    assert json.loads(idem["response_json"]) == result["response"]


def test_protected_transaction_replay_returns_original_response_without_mutating_again(tmp_path):
    repo = repository(tmp_path)
    first = execute(repo)

    def must_not_run(connection):
        raise AssertionError("replayed request must not invoke mutation")

    second = execute(repo, mutation=must_not_run)

    assert second["replayed"] is True
    assert second["response"] == first["response"]
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM companies").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 1


def test_protected_transaction_rejects_idempotency_key_payload_reuse(tmp_path):
    repo = repository(tmp_path)
    execute(repo)
    with pytest.raises(IdempotencyConflictError, match="different request"):
        execute(repo, request={"signal_id": "signal-2", "decision": "APPROVE"})


def test_protected_transaction_rolls_back_mutation_outbox_and_idempotency_on_error(tmp_path):
    repo = repository(tmp_path)

    def failing_mutation(connection):
        connection.execute(
            """INSERT INTO companies(company_id,name,website,created_at)
               VALUES('company-failed','Example','https://example.com',?)""",
            (datetime.now(timezone.utc).isoformat(),),
        )
        raise RuntimeError("simulated review mutation failure")

    with pytest.raises(RuntimeError, match="simulated"):
        execute(repo, mutation=failing_mutation)

    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM companies").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM review_idempotency_requests").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM review_idempotency_results").fetchone()[0] == 0


def test_protected_transaction_fails_closed_without_live_capability(tmp_path):
    repo = repository(tmp_path, capabilities=())
    invoked = False

    def mutation(connection):
        nonlocal invoked
        invoked = True
        return {"ok": True}

    with pytest.raises(ReviewerAuthorizationError, match="lacks the required operation capability"):
        execute(repo, mutation=mutation)
    assert invoked is False
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM audit_outbox_events").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM review_idempotency_requests").fetchone()[0] == 0


def test_protected_transaction_maker_checker_blocks_self_approval(tmp_path):
    repo = repository(tmp_path)
    with pytest.raises(ReviewerAuthorizationError, match="cannot approve their own"):
        execute(repo, maker=(ISSUER, SUBJECT))


def test_protected_transaction_maker_checker_allows_distinct_maker(tmp_path):
    repo = repository(tmp_path)
    result = execute(repo, maker=(ISSUER, "different-maker"))
    assert result["replayed"] is False
    with repo._connect() as connection:
        event = connection.execute("SELECT payload_json FROM audit_outbox_events").fetchone()
    assert json.loads(event["payload_json"])["maker_principal_id"] == [ISSUER, "different-maker"]

def test_protected_sensitive_operation_cannot_skip_maker_checker(tmp_path):
    repo = repository(tmp_path, capabilities=("evidence:review",))
    invoked = False

    def mutation(connection):
        nonlocal invoked
        invoked = True
        return {"approved": True}

    with pytest.raises(ReviewerAuthorizationError, match="requires maker-checker"):
        execute_protected_review_transaction(
            repo, principal(), "first_party_verification.review",
            idempotency_key="review-sensitive-operation-0001",
            request_payload={"assessment_id": 7, "decision": "APPROVE_AS_EVIDENCE"},
            event_type="first_party_verification.reviewed",
            entity_type="assessment",
            entity_id="7",
            audit_payload={"decision": "APPROVE_AS_EVIDENCE"},
            mutation=mutation,
        )
    assert invoked is False

def test_repository_connection_context_closes_connection(tmp_path):
    repository = SQLiteRepository(tmp_path / "connection-lifecycle.sqlite3")
    connection = repository._connect()

    with connection as active:
        assert active.execute("SELECT 1").fetchone()[0] == 1

    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        connection.execute("SELECT 1")

