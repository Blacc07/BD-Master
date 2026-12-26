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
        with pytest.raises(Exception):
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

