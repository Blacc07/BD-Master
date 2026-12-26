from datetime import datetime, timezone

import pytest

from bd_master.auth.entra import ReviewerAuthorizationError, ReviewerPrincipal
from bd_master.auth.provisioning import provision_reviewer, revoke_reviewer
from bd_master.database.repository import SQLiteRepository


ISSUER = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
TENANT = "11111111-2222-3333-4444-555555555555"
ACTOR_SUBJECT = "admin-checker-subject"


def actor():
    return ReviewerPrincipal(
        issuer=ISSUER,
        subject=ACTOR_SUBJECT,
        tenant_id=TENANT,
        client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        token_roles=frozenset({"Reviewer"}),
        auth_contexts=frozenset({"c1"}),
    )


def repository(tmp_path):
    repo = SQLiteRepository(tmp_path / "reviewer-admin.sqlite3")
    now = datetime.now(timezone.utc).isoformat()
    with repo._connect() as connection:
        connection.execute(
            """INSERT INTO reviewer_principals(
                   issuer,subject,tenant_id,enabled,created_at,updated_at
               ) VALUES(?,?,?,?,?,?)""",
            (ISSUER, ACTOR_SUBJECT, TENANT, 1, now, now),
        )
        connection.execute(
            """INSERT INTO reviewer_capabilities(
                   issuer,subject,capability,granted_at,granted_by
               ) VALUES(?,?,?,?,?)""",
            (ISSUER, ACTOR_SUBJECT, "reviewers:administer", now, "bootstrap"),
        )
        for requester in ("requesting-admin", "different-requester"):
            connection.execute(
                """INSERT INTO reviewer_principals(
                       issuer,subject,tenant_id,enabled,created_at,updated_at
                   ) VALUES(?,?,?,?,?,?)""",
                (ISSUER, requester, TENANT, 1, now, now),
            )
            connection.execute(
                """INSERT INTO reviewer_capabilities(
                       issuer,subject,capability,granted_at,granted_by
                   ) VALUES(?,?,?,?,?)""",
                (ISSUER, requester, "reviewers:administer", now, "bootstrap"),
            )
    return repo


def test_provision_reviewer_requires_admin_checker_and_creates_capabilities(tmp_path):
    repo = repository(tmp_path)
    result = provision_reviewer(
        repo, actor(),
        maker_principal_id=(ISSUER, "requesting-admin"),
        target_subject="new-reviewer-subject",
        capabilities={"signals:read", "signals:review"},
        idempotency_key="reviewer-provision-key-0001",
        notes="Approved access request",
    )

    assert result["replayed"] is False
    assert result["response"]["enabled"] is True
    record = repo.get_reviewer_authorization((ISSUER, "new-reviewer-subject"))
    assert record["enabled"] is True
    assert record["capabilities"] == frozenset({"signals:read", "signals:review"})


def test_provision_reviewer_replay_does_not_reapply_grants(tmp_path):
    repo = repository(tmp_path)
    kwargs = {
        "maker_principal_id": (ISSUER, "requesting-admin"),
        "target_subject": "new-reviewer-subject",
        "capabilities": {"signals:read"},
        "idempotency_key": "reviewer-provision-key-0002",
    }
    first = provision_reviewer(repo, actor(), **kwargs)
    second = provision_reviewer(repo, actor(), **kwargs)
    assert first["response"] == second["response"]
    assert second["replayed"] is True


def test_provision_reviewer_rejects_unknown_capability(tmp_path):
    repo = repository(tmp_path)
    with pytest.raises(ValueError, match="unknown or empty grant"):
        provision_reviewer(
            repo, actor(),
            maker_principal_id=(ISSUER, "requesting-admin"),
            target_subject="new-reviewer-subject",
            capabilities={"admin:*"},
            idempotency_key="reviewer-provision-key-0003",
        )


def test_provision_reviewer_requires_three_distinct_identities(tmp_path):
    repo = repository(tmp_path)
    with pytest.raises(ReviewerAuthorizationError, match="cannot provision or revoke themselves"):
        provision_reviewer(
            repo, actor(),
            maker_principal_id=(ISSUER, "requesting-admin"),
            target_subject=ACTOR_SUBJECT,
            capabilities={"signals:read"},
            idempotency_key="reviewer-provision-key-0004",
        )
    with pytest.raises(ReviewerAuthorizationError, match="distinct requester and checker"):
        provision_reviewer(
            repo, actor(),
            maker_principal_id=actor().principal_id,
            target_subject="new-reviewer-subject",
            capabilities={"signals:read"},
            idempotency_key="reviewer-provision-key-0005",
        )


def test_provision_reviewer_rejects_requester_from_another_tenant(tmp_path):
    repo = repository(tmp_path)
    with pytest.raises(ReviewerAuthorizationError, match="configured tenant"):
        provision_reviewer(
            repo, actor(),
            maker_principal_id=("https://other-tenant.example/issuer", "requester"),
            target_subject="new-reviewer-subject",
            capabilities={"signals:read"},
            idempotency_key="reviewer-provision-key-0006",
        )


def test_revoke_reviewer_disables_principal_and_removes_grants(tmp_path):
    repo = repository(tmp_path)
    provision_reviewer(
        repo, actor(),
        maker_principal_id=(ISSUER, "requesting-admin"),
        target_subject="target-to-revoke",
        capabilities={"signals:read", "signals:review"},
        idempotency_key="reviewer-provision-key-0007",
    )

    result = revoke_reviewer(
        repo, actor(),
        maker_principal_id=(ISSUER, "different-requester"),
        target_subject="target-to-revoke",
        idempotency_key="reviewer-revoke-key-0001",
        notes="Access no longer required",
    )

    assert result["response"]["enabled"] is False
    record = repo.get_reviewer_authorization((ISSUER, "target-to-revoke"))
    assert record["enabled"] is False
    assert record["capabilities"] == frozenset()


def test_revoke_reviewer_cannot_revoke_unknown_or_cross_tenant_principal(tmp_path):
    repo = repository(tmp_path)
    with pytest.raises(KeyError, match="not provisioned"):
        revoke_reviewer(
            repo, actor(),
            maker_principal_id=(ISSUER, "requesting-admin"),
            target_subject="missing-reviewer",
            idempotency_key="reviewer-revoke-key-0002",
        )

def test_revoke_reviewer_rejects_target_bound_to_different_tenant(tmp_path):
    repo = repository(tmp_path)
    provision_reviewer(
        repo, actor(),
        maker_principal_id=(ISSUER, "requesting-admin"),
        target_subject="target-cross-tenant",
        capabilities={"signals:read"},
        idempotency_key="reviewer-provision-key-0008",
    )
    with repo._connect() as connection:
        connection.execute(
            "UPDATE reviewer_principals SET tenant_id=? WHERE issuer=? AND subject=?",
            ("99999999-2222-3333-4444-555555555555", ISSUER, "target-cross-tenant"),
        )

    with pytest.raises(ValueError, match="different tenant"):
        revoke_reviewer(
            repo, actor(),
            maker_principal_id=(ISSUER, "requesting-admin"),
            target_subject="target-cross-tenant",
            idempotency_key="reviewer-revoke-key-0003",
        )

