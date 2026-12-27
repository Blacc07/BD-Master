"""Two-person, one-time bootstrap for the first reviewer administrators."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from uuid import uuid4

from bd_master.auth.entra import ReviewerAuthorizationError, ReviewerPrincipal
from bd_master.database.repository import SQLiteRepository


_INITIAL_CAPABILITIES = ("reviewers:administer", "signals:read", "audit:read")


def bootstrap_initial_reviewers(
    repository: SQLiteRepository,
    first: ReviewerPrincipal,
    second: ReviewerPrincipal,
) -> dict:
    """Provision exactly two distinct Entra-authenticated bootstrap admins once.

    The caller must authenticate both principals cryptographically before
    calling this function. Direct database/host access is the bootstrap trust
    boundary; no caller-supplied subject or role is accepted.
    """
    if not isinstance(first, ReviewerPrincipal) or not isinstance(second, ReviewerPrincipal):
        raise ReviewerAuthorizationError("Two authenticated Entra reviewer principals are required")
    if first.principal_id == second.principal_id:
        raise ReviewerAuthorizationError("Bootstrap requires two distinct human administrators")
    if (first.tenant_id != second.tenant_id or first.issuer != second.issuer
            or first.issuer != f"https://login.microsoftonline.com/{first.tenant_id}/v2.0"):
        raise ReviewerAuthorizationError("Bootstrap principals must belong to the same configured Entra tenant")
    now = datetime.now(timezone.utc).isoformat()
    with repository._connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        principal_count = connection.execute("SELECT count(*) FROM reviewer_principals").fetchone()[0]
        capability_count = connection.execute("SELECT count(*) FROM reviewer_capabilities").fetchone()[0]
        if principal_count or capability_count:
            raise ReviewerAuthorizationError("Initial reviewer bootstrap is already closed")
        for principal, peer in ((first, second), (second, first)):
            connection.execute(
                """INSERT INTO reviewer_principals(
                       issuer,subject,tenant_id,enabled,created_at,updated_at
                   ) VALUES(?,?,?,1,?,?)""",
                (principal.issuer, principal.subject, principal.tenant_id, now, now),
            )
            granted_by = json.dumps(list(peer.principal_id), separators=(",", ":"))
            for capability in _INITIAL_CAPABILITIES:
                connection.execute(
                    """INSERT INTO reviewer_capabilities(
                           issuer,subject,capability,granted_at,granted_by
                       ) VALUES(?,?,?,?,?)""",
                    (principal.issuer, principal.subject, capability, now, granted_by),
                )
            repository._insert_audit_outbox_event(
                connection, event_id=str(uuid4()),
                event_type="reviewer.bootstrap.completed",
                actor_issuer=principal.issuer, actor_subject=principal.subject,
                entity_type="reviewer_principal", entity_id=principal.subject,
                payload={
                    "bootstrap": "two_person_console",
                    "peer_subject": peer.subject,
                    "capabilities": list(_INITIAL_CAPABILITIES),
                    "client_id": principal.client_id,
                    "auth_contexts": sorted(principal.auth_contexts),
                    "token_fingerprint": principal.token_fingerprint,
                },
                occurred_at=now,
            )
    return {
        "status": "BOOTSTRAPPED",
        "reviewers": [
            {"issuer": item.issuer, "subject": item.subject, "tenant_id": item.tenant_id,
             "capabilities": list(_INITIAL_CAPABILITIES)}
            for item in (first, second)
        ],
    }
