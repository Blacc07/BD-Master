"""Maker-checker reviewer provisioning and revocation service operations."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from datetime import datetime, timezone

from bd_master.auth.entra import ReviewerAuthorizationError, ReviewerPrincipal
from bd_master.auth.policy import REVIEW_OPERATION_CAPABILITIES
from bd_master.auth.transactions import execute_protected_review_transaction
from bd_master.database.repository import SQLiteRepository


ALLOWED_REVIEWER_CAPABILITIES = frozenset(REVIEW_OPERATION_CAPABILITIES.values())


def _validate_admin_request(
    actor: ReviewerPrincipal,
    maker_principal_id: tuple[str, str],
    target_subject: str,
) -> None:
    if not isinstance(actor, ReviewerPrincipal):
        raise ReviewerAuthorizationError("An authenticated reviewer administrator is required")
    if (not isinstance(maker_principal_id, tuple) or len(maker_principal_id) != 2
            or any(not isinstance(value, str) or not value.strip()
                   for value in maker_principal_id)):
        raise ReviewerAuthorizationError("A stable requesting administrator identity is required")
    target = (actor.issuer, target_subject)
    if (not isinstance(target_subject, str) or not target_subject.strip()
            or target_subject != target_subject.strip() or len(target_subject) > 512
            or any(ord(char) < 32 for char in target_subject)):
        raise ValueError("Target reviewer subject is invalid")
    if actor.principal_id == target or maker_principal_id == target:
        raise ReviewerAuthorizationError("Reviewer administrators cannot provision or revoke themselves or the requester")
    if maker_principal_id == actor.principal_id:
        raise ReviewerAuthorizationError("Reviewer administration requires a distinct requester and checker")
    if maker_principal_id[0] != actor.issuer:
        raise ReviewerAuthorizationError("Reviewer administration requester must belong to the configured tenant")


def provision_reviewer(
    repository: SQLiteRepository,
    actor: ReviewerPrincipal,
    *,
    maker_principal_id: tuple[str, str],
    target_subject: str,
    capabilities: Iterable[str],
    idempotency_key: str,
    notes: str = "",
) -> dict:
    """Provision or update a same-tenant reviewer with a separately approved grant."""
    _validate_admin_request(actor, maker_principal_id, target_subject)
    if not isinstance(notes, str) or len(notes) > 2000:
        raise ValueError("Reviewer administration notes must be bounded text")
    if isinstance(capabilities, (str, bytes)):
        raise ValueError("Reviewer capabilities must be a collection of named grants")
    try:
        grants = frozenset(capabilities)
    except TypeError as exc:
        raise ValueError("Reviewer capabilities must be iterable") from exc
    if not grants or any(
        not isinstance(item, str) or item not in ALLOWED_REVIEWER_CAPABILITIES
        for item in grants
    ):
        raise ValueError("Reviewer capabilities contain an unknown or empty grant")

    now = datetime.now(timezone.utc).isoformat()
    target_id = (actor.issuer, target_subject)
    grant_list = sorted(grants)
    granted_by = json.dumps(list(actor.principal_id), separators=(",", ":"))
    request = {
        "action": "provision",
        "target_issuer": actor.issuer,
        "target_subject": target_subject,
        "tenant_id": actor.tenant_id,
        "capabilities": grant_list,
        "notes": notes.strip(),
    }
    target_hash = hashlib.sha256(
        (actor.issuer + "\0" + target_subject).encode("utf-8")
    ).hexdigest()

    def mutation(connection):
        existing = connection.execute(
            "SELECT tenant_id FROM reviewer_principals WHERE issuer=? AND subject=?",
            target_id,
        ).fetchone()
        if existing is not None and existing["tenant_id"] != actor.tenant_id:
            raise ValueError("Existing reviewer principal is bound to a different tenant")
        connection.execute(
            """INSERT INTO reviewer_principals(
                   issuer,subject,tenant_id,enabled,created_at,updated_at
               ) VALUES(?,?,?,1,?,?)
               ON CONFLICT(issuer,subject) DO UPDATE SET
                   enabled=1,updated_at=excluded.updated_at""",
            (actor.issuer, target_subject, actor.tenant_id, now, now),
        )
        connection.execute(
            "DELETE FROM reviewer_capabilities WHERE issuer=? AND subject=?",
            target_id,
        )
        for capability in grant_list:
            connection.execute(
                """INSERT INTO reviewer_capabilities(
                       issuer,subject,capability,granted_at,granted_by
                   ) VALUES(?,?,?,?,?)""",
                (actor.issuer, target_subject, capability, now, granted_by),
            )
        return {
            "target_issuer": actor.issuer,
            "target_subject": target_subject,
            "enabled": True,
            "capabilities": grant_list,
        }

    return execute_protected_review_transaction(
        repository, actor, "reviewer.administer",
        idempotency_key=idempotency_key,
        request_payload=request,
        event_type="reviewer.provisioned",
        entity_type="reviewer",
        entity_id=target_hash,
        audit_payload={"action": "provision", **request},
        mutation=mutation,
        maker_principal_id=maker_principal_id,
    )


def revoke_reviewer(
    repository: SQLiteRepository,
    actor: ReviewerPrincipal,
    *,
    maker_principal_id: tuple[str, str],
    target_subject: str,
    idempotency_key: str,
    notes: str = "",
) -> dict:
    """Disable a reviewer and remove grants after independent administrative approval."""
    _validate_admin_request(actor, maker_principal_id, target_subject)
    if not isinstance(notes, str) or len(notes) > 2000:
        raise ValueError("Reviewer administration notes must be bounded text")
    now = datetime.now(timezone.utc).isoformat()
    target_id = (actor.issuer, target_subject)
    request = {
        "action": "revoke",
        "target_issuer": actor.issuer,
        "target_subject": target_subject,
        "tenant_id": actor.tenant_id,
        "notes": notes.strip(),
    }
    target_hash = hashlib.sha256(
        (actor.issuer + "\0" + target_subject).encode("utf-8")
    ).hexdigest()

    def mutation(connection):
        row = connection.execute(
            "SELECT tenant_id FROM reviewer_principals WHERE issuer=? AND subject=?",
            target_id,
        ).fetchone()
        if row is None:
            raise KeyError("Target reviewer principal is not provisioned")
        if row["tenant_id"] != actor.tenant_id:
            raise ValueError("Target reviewer principal belongs to a different tenant")
        connection.execute(
            """UPDATE reviewer_principals SET enabled=0,updated_at=?
               WHERE issuer=? AND subject=?""",
            (now, *target_id),
        )
        connection.execute(
            "DELETE FROM reviewer_capabilities WHERE issuer=? AND subject=?",
            target_id,
        )
        return {
            "target_issuer": actor.issuer,
            "target_subject": target_subject,
            "enabled": False,
            "capabilities": [],
        }

    return execute_protected_review_transaction(
        repository, actor, "reviewer.administer",
        idempotency_key=idempotency_key,
        request_payload=request,
        event_type="reviewer.revoked",
        entity_type="reviewer",
        entity_id=target_hash,
        audit_payload={"action": "revoke", **request},
        mutation=mutation,
        maker_principal_id=maker_principal_id,
    )
