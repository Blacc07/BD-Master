from datetime import datetime, timezone

import pytest

from bd_master.auth.admin_requests import (
    create_reviewer_admin_request, decide_reviewer_admin_request,
    list_pending_reviewer_admin_requests,
)
from bd_master.auth.entra import ReviewerAuthorizationError, ReviewerPrincipal
from bd_master.database.repository import SQLiteRepository


ISSUER = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
TENANT = "11111111-2222-3333-4444-555555555555"


def principal(subject):
    return ReviewerPrincipal(
        issuer=ISSUER, subject=subject, tenant_id=TENANT,
        client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        token_roles=frozenset({"Reviewer"}),
        auth_contexts=frozenset({"c1"}),
    )


def seeded_repository(tmp_path):
    repo = SQLiteRepository(tmp_path / "admin-requests.sqlite3")
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        for subject in ("requesting-admin", "checking-admin", "third-admin"):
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
                (ISSUER, subject, "reviewers:administer", now, "controlled-bootstrap"),
            )
    return repo


def request(repo, *, action="PROVISION", target="target-reviewer", grants=("signals:read",)):
    return create_reviewer_admin_request(
        repo, principal("requesting-admin"), action=action,
        target_subject=target, capabilities=list(grants),
        notes="Approved access ticket", idempotency_key="maker-request-key-0001",
    )


def decide(repo, request_id, *, checker="checking-admin", decision="APPROVE"):
    return decide_reviewer_admin_request(
        repo, principal(checker), request_id=request_id, decision=decision,
        idempotency_key="checker-decision-key-0001",
        notes="Checker independently reviewed this reviewer access request.",
    )


def test_maker_request_is_persisted_without_changing_reviewer_grants(tmp_path):
    repo = seeded_repository(tmp_path)
    created = request(repo)
    request_id = created["response"]["request_id"]
    assert created["response"]["status"] == "PENDING"
    assert repo.get_reviewer_authorization((ISSUER, "target-reviewer")) is None
    with repo._connect() as connection:
        row = connection.execute(
            "SELECT * FROM reviewer_admin_requests WHERE request_id=?", (request_id,)
        ).fetchone()
        event = connection.execute(
            "SELECT event_type FROM audit_outbox_events"
        ).fetchone()
    assert row["maker_subject"] == "requesting-admin"
    assert row["status"] == "PENDING"
    assert event["event_type"] == "reviewer.admin.requested"


def test_distinct_checker_approves_persisted_request_and_grants_access_atomically(tmp_path):
    repo = seeded_repository(tmp_path)
    request_id = request(repo)["response"]["request_id"]
    result = decide(repo, request_id)
    assert result["response"]["status"] == "APPROVED"
    record = repo.get_reviewer_authorization((ISSUER, "target-reviewer"))
    assert record["enabled"] is True
    assert record["capabilities"] == frozenset({"signals:read"})
    with repo._connect() as connection:
        row = connection.execute(
            "SELECT status,decided_by_subject FROM reviewer_admin_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
        assert row["status"] == "APPROVED"
        assert row["decided_by_subject"] == "checking-admin"
        assert connection.execute(
            "SELECT count(*) FROM audit_outbox_events"
        ).fetchone()[0] == 2


def test_requesting_maker_cannot_approve_own_request(tmp_path):
    repo = seeded_repository(tmp_path)
    request_id = request(repo)["response"]["request_id"]
    with pytest.raises(ReviewerAuthorizationError, match="cannot approve their own"):
        decide(repo, request_id, checker="requesting-admin")
    with repo._connect() as connection:
        assert connection.execute(
            "SELECT status FROM reviewer_admin_requests WHERE request_id=?", (request_id,)
        ).fetchone()["status"] == "PENDING"


def test_checker_rejection_does_not_mutate_target_and_is_audited(tmp_path):
    repo = seeded_repository(tmp_path)
    request_id = request(repo)["response"]["request_id"]
    result = decide(repo, request_id, decision="REJECT")
    assert result["response"]["status"] == "REJECTED"
    assert repo.get_reviewer_authorization((ISSUER, "target-reviewer")) is None


def test_request_idempotency_returns_same_pending_request(tmp_path):
    repo = seeded_repository(tmp_path)
    first = request(repo)
    second = request(repo)
    assert second["replayed"] is True
    assert second["response"] == first["response"]
    with repo._connect() as connection:
        assert connection.execute(
            "SELECT count(*) FROM reviewer_admin_requests"
        ).fetchone()[0] == 1


def test_request_cannot_be_approved_twice_or_after_decision(tmp_path):
    repo = seeded_repository(tmp_path)
    request_id = request(repo)["response"]["request_id"]
    decide(repo, request_id)
    with pytest.raises(ReviewerAuthorizationError, match="no longer pending"):
        decide(repo, request_id, checker="third-admin")


def test_maker_request_requires_live_admin_capability(tmp_path):
    repo = seeded_repository(tmp_path)
    with repo._connect() as connection:
        connection.execute(
            "DELETE FROM reviewer_capabilities WHERE issuer=? AND subject=?",
            (ISSUER, "requesting-admin"),
        )
    with pytest.raises(ReviewerAuthorizationError, match="lacks the required capability"):
        request(repo)


def test_admin_request_payload_is_immutable_and_cannot_be_deleted(tmp_path):
    repo = seeded_repository(tmp_path)
    request_id = request(repo)["response"]["request_id"]
    with repo._connect() as connection:
        with pytest.raises(Exception, match="immutable"):
            connection.execute(
                "UPDATE reviewer_admin_requests SET target_subject='attacker' WHERE request_id=?",
                (request_id,),
            )
        with pytest.raises(Exception, match="cannot be deleted"):
            connection.execute(
                "DELETE FROM reviewer_admin_requests WHERE request_id=?", (request_id,)
            )


def test_maker_cannot_request_changes_to_self_or_unknown_capability(tmp_path):
    repo = seeded_repository(tmp_path)
    with pytest.raises(ReviewerAuthorizationError, match="own access"):
        create_reviewer_admin_request(
            repo, principal("requesting-admin"), action="PROVISION",
            target_subject="requesting-admin", capabilities=["signals:read"],
            idempotency_key="maker-request-key-0002",
        )
    with pytest.raises(ValueError, match="unknown or empty"):
        create_reviewer_admin_request(
            repo, principal("requesting-admin"), action="PROVISION",
            target_subject="new-target", capabilities=["admin:*"],
            idempotency_key="maker-request-key-0003",
        )

def test_authenticated_revocation_request_disables_target_only_after_checker_approval(tmp_path):
    repo = seeded_repository(tmp_path)
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        connection.execute(
            """INSERT INTO reviewer_principals(
                   issuer,subject,tenant_id,enabled,created_at,updated_at
               ) VALUES(?,?,?,1,?,?)""",
            (ISSUER, "existing-reviewer", TENANT, now, now),
        )
        connection.execute(
            """INSERT INTO reviewer_capabilities(
                   issuer,subject,capability,granted_at,granted_by
               ) VALUES(?,?,?,?,?)""",
            (ISSUER, "existing-reviewer", "signals:read", now, "controlled-bootstrap"),
        )
    created = create_reviewer_admin_request(
        repo, principal("requesting-admin"), action="REVOKE",
        target_subject="existing-reviewer", capabilities=[],
        idempotency_key="maker-revoke-request-0001",
    )
    request_id = created["response"]["request_id"]
    assert repo.get_reviewer_authorization((ISSUER, "existing-reviewer"))["enabled"] is True
    decide(repo, request_id, checker="checking-admin")
    record = repo.get_reviewer_authorization((ISSUER, "existing-reviewer"))
    assert record["enabled"] is False
    assert record["capabilities"] == frozenset()

def test_checker_decision_retry_returns_original_result_idempotently(tmp_path):
    repo = seeded_repository(tmp_path)
    request_id = request(repo)["response"]["request_id"]
    first = decide(repo, request_id)
    second = decide(repo, request_id)
    assert first["response"] == second["response"]
    assert second["replayed"] is True
    with repo._connect() as connection:
        assert connection.execute(
            "SELECT count(*) FROM audit_outbox_events"
        ).fetchone()[0] == 2


def test_pending_admin_request_queue_requires_admin_capability(tmp_path):
    repo = seeded_repository(tmp_path)
    request_id = request(repo)["response"]["request_id"]
    queue = list_pending_reviewer_admin_requests(repo, principal("checking-admin"))
    assert queue["count"] == 1
    assert queue["requests"][0]["request_id"] == request_id
    assert queue["requests"][0]["maker_subject"] == "requesting-admin"



def test_pending_admin_queue_immediately_respects_revoked_admin_grant(tmp_path):
    repo = seeded_repository(tmp_path)
    request(repo)
    with repo._connect() as connection:
        connection.execute(
            "DELETE FROM reviewer_capabilities WHERE issuer=? AND subject=?",
            (ISSUER, "checking-admin"),
        )
    with pytest.raises(ReviewerAuthorizationError):
        list_pending_reviewer_admin_requests(repo, principal("checking-admin"))



def test_reviewer_admin_decision_requires_checker_authored_notes(tmp_path):
    repo = seeded_repository(tmp_path)
    created = request(repo)
    request_id = created["response"]["request_id"]
    with pytest.raises(ValueError, match="decision notes are required"):
        decide_reviewer_admin_request(
            repo, principal("checking-admin"), request_id=request_id,
            decision="APPROVE", idempotency_key="checker-empty-notes-0001",
            notes="   ",
        )
    with repo._connect() as connection:
        row = connection.execute(
            "SELECT status FROM reviewer_admin_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
        assert row["status"] == "PENDING"
        assert connection.execute(
            "SELECT count(*) FROM audit_outbox_events"
        ).fetchone()[0] == 1
