"""Atomic reviewer transaction boundary for protected state changes.

This is a service-layer primitive, not an HTTP server. Production routes must
call it with fixed operation names and connection-aware mutation callbacks.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from bd_master.auth.entra import ReviewerAuthorizationError, ReviewerPrincipal
from bd_master.auth.policy import (
    authorize_independent_reviewer_operation,
    authorize_reviewer_operation,
)
from bd_master.database.repository import SQLiteRepository


def execute_protected_review_transaction(
    repository: SQLiteRepository,
    principal: ReviewerPrincipal,
    operation: str,
    *,
    idempotency_key: str,
    request_payload: Mapping[str, object],
    event_type: str,
    entity_type: str,
    entity_id: str,
    audit_payload: Mapping[str, object],
    mutation: Callable[[Any], Mapping[str, object]],
    maker_principal_id: tuple[str, str] | None = None,
) -> dict:
    """Authorize, deduplicate, mutate, audit and publish response atomically.

    The mutation callback must use only the supplied SQLite connection. The
    operation name is resolved through the fixed allowlist; capability names
    supplied by callers are never accepted. Any error rolls back the mutation,
    audit event and idempotency reservation together.
    """
    if not isinstance(principal, ReviewerPrincipal):
        raise ReviewerAuthorizationError("An authenticated reviewer principal is required")
    if not callable(mutation):
        raise ValueError("A connection-aware review mutation is required")
    if not isinstance(request_payload, Mapping) or not isinstance(audit_payload, Mapping):
        raise ValueError("Review request and audit payloads must be mappings")
    for name, value in (
        ("idempotency key", idempotency_key),
        ("audit event type", event_type),
        ("entity type", entity_type),
        ("entity ID", entity_id),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"A non-empty {name} is required")

    now = datetime.now(timezone.utc).isoformat()
    with repository._connect() as connection:
        connection.execute("BEGIN IMMEDIATE")

        def lookup(principal_id: tuple[str, str]):
            row = connection.execute(
                """SELECT issuer,subject,tenant_id,enabled,updated_at
                   FROM reviewer_principals WHERE issuer=? AND subject=?""",
                principal_id,
            ).fetchone()
            if row is None:
                return None
            grants = connection.execute(
                """SELECT capability FROM reviewer_capabilities
                   WHERE issuer=? AND subject=? ORDER BY capability""",
                principal_id,
            ).fetchall()
            return {
                "issuer": row["issuer"],
                "subject": row["subject"],
                "tenant_id": row["tenant_id"],
                "enabled": row["enabled"] == 1,
                "updated_at": row["updated_at"],
                "capabilities": frozenset(item["capability"] for item in grants),
            }

        if maker_principal_id is None:
            authorize_reviewer_operation(principal, operation, lookup)
        else:
            authorize_independent_reviewer_operation(
                principal, operation, maker_principal_id, lookup,
            )

        reservation = repository.reserve_review_idempotency(
            connection,
            issuer=principal.issuer,
            subject=principal.subject,
            idempotency_key=idempotency_key,
            request_payload={"operation": operation, "payload": request_payload},
            now=now,
        )
        if reservation["replayed"]:
            return {
                "replayed": True,
                "response": reservation["response"],
                "request_sha256": reservation["request_sha256"],
            }

        response = mutation(connection)
        if not isinstance(response, Mapping):
            raise ValueError("Review mutation must return a response mapping")
        response_dict = dict(response)
        repository._insert_audit_outbox_event(
            connection,
            event_id=str(uuid4()),
            event_type=event_type,
            actor_issuer=principal.issuer,
            actor_subject=principal.subject,
            entity_type=entity_type,
            entity_id=entity_id,
            payload={
                "operation": operation,
                "request_sha256": reservation["request_sha256"],
                "details": dict(audit_payload),
                "maker_principal_id": list(maker_principal_id) if maker_principal_id else None,
                "authentication": {
                    "client_id": principal.client_id,
                    "auth_contexts": sorted(principal.auth_contexts),
                    "token_fingerprint": principal.token_fingerprint,
                },
            },
            occurred_at=now,
        )
        repository.complete_review_idempotency(
            connection,
            issuer=principal.issuer,
            subject=principal.subject,
            idempotency_key=idempotency_key,
            response=response_dict,
            completed_at=now,
        )
        return {
            "replayed": False,
            "response": response_dict,
            "request_sha256": reservation["request_sha256"],
        }
