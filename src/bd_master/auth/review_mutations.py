"""Authenticated service entry points for human review mutations.

These functions are the only supported route-facing mutation API. The older
SQLiteRepository actor-string methods remain for migration compatibility and
must not be exposed by an HTTP/API layer; they are tracked for conversion in
docs/reviewer-mutation-inventory.md.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from bd_master.auth.entra import ReviewerPrincipal
from bd_master.auth.transactions import execute_protected_review_transaction
from bd_master.database.repository import SQLiteRepository
from bd_master.discovery.review import validate_transition


def review_discovery_signal(
    repository: SQLiteRepository,
    principal: ReviewerPrincipal,
    *,
    signal_id: str,
    target_state: str,
    notes: str | None,
    idempotency_key: str,
) -> dict:
    """Apply a signal-state transition under live reviewer authorization.

    Actor identity is taken exclusively from the verified Entra principal.
    Authorization, idempotency reservation, state mutation and audit-outbox
    insertion share one SQLite transaction.
    """
    if not isinstance(signal_id, str) or not signal_id.strip():
        raise ValueError("A discovery signal ID is required")
    if notes is not None and not isinstance(notes, str):
        raise ValueError("Review notes must be text")
    request = {
        "signal_id": signal_id,
        "target_state": target_state,
        "notes": notes,
    }

    def mutation(connection: Any) -> dict:
        row = connection.execute(
            "SELECT review_state FROM discovery_signals WHERE signal_id=?",
            (signal_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Unknown discovery signal: {signal_id}")
        current, target = validate_transition(row["review_state"], target_state)
        now = datetime.now(timezone.utc).isoformat()
        connection.execute(
            """UPDATE discovery_signals
               SET review_state=?,review_notes=?,reviewed_by=?,reviewed_at=?
               WHERE signal_id=?""",
            (target.value, notes, principal.subject, now, signal_id),
        )
        return {
            "signal_id": signal_id,
            "from": current.value,
            "to": target.value,
            "reviewed_at": now,
        }

    return execute_protected_review_transaction(
        repository,
        principal,
        "signal.review",
        idempotency_key=idempotency_key,
        request_payload=request,
        event_type="discovery_signal.reviewed",
        entity_type="discovery_signal",
        entity_id=signal_id,
        audit_payload=request,
        mutation=mutation,
    )
