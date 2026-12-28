"""Authenticated maker-authored and independently approved reviewer admin requests."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from uuid import uuid4

from bd_master.auth.entra import (
    ReviewerAuthorizationError, ReviewerPrincipal, authorize_reviewer,
)
from bd_master.auth.policy import REVIEW_OPERATION_CAPABILITIES
from bd_master.auth.transactions import execute_protected_review_transaction
from bd_master.database.repository import SQLiteRepository


ADMIN_CAPABILITY = "reviewers:administer"
ALLOWED_CAPABILITIES = frozenset(REVIEW_OPERATION_CAPABILITIES.values())


def _registry_lookup(connection, principal_id):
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
        "issuer": row["issuer"], "subject": row["subject"],
        "tenant_id": row["tenant_id"], "enabled": row["enabled"] == 1,
        "updated_at": row["updated_at"],
        "capabilities": frozenset(item["capability"] for item in grants),
    }


def create_reviewer_admin_request(
    repository: SQLiteRepository,
    maker: ReviewerPrincipal,
    *,
    action: str,
    target_subject: str,
    capabilities: tuple[str, ...] | list[str] = (),
    notes: str = "",
    idempotency_key: str,
) -> dict:
    """Persist a proposal from the authenticated maker; does not mutate grants."""
    if not isinstance(maker, ReviewerPrincipal):
        raise ReviewerAuthorizationError("An authenticated maker principal is required")
    if action not in {"PROVISION", "REVOKE"}:
        raise ValueError("Reviewer administration action is invalid")
    if (not isinstance(target_subject, str) or not target_subject.strip()
            or target_subject != target_subject.strip() or len(target_subject) > 512
            or any(ord(char) < 32 for char in target_subject)):
        raise ValueError("Target reviewer subject is invalid")
    if maker.subject == target_subject:
        raise ReviewerAuthorizationError("An administrator cannot request changes to their own access")
    if not isinstance(notes, str) or len(notes) > 2000:
        raise ValueError("Reviewer administration notes must be bounded text")
    if not isinstance(capabilities, (tuple, list)):
        raise ValueError("Reviewer capabilities must be a list or tuple")
    grants = sorted(set(capabilities))
    if action == "PROVISION":
        if not grants or any(not isinstance(item, str) or item not in ALLOWED_CAPABILITIES for item in grants):
            raise ValueError("Reviewer capabilities contain an unknown or empty grant")
    elif grants:
        raise ValueError("Revocation requests cannot include capability grants")

    now = datetime.now(timezone.utc).isoformat()
    request_id = str(uuid4())
    payload = {
        "action": action, "target_subject": target_subject,
        "tenant_id": maker.tenant_id, "capabilities": grants,
        "notes": notes.strip(),
    }
    with repository._connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        lookup = lambda principal_id: _registry_lookup(connection, principal_id)
        authorize_reviewer(maker, ADMIN_CAPABILITY, lookup)
        reservation = repository.reserve_review_idempotency(
            connection, issuer=maker.issuer, subject=maker.subject,
            idempotency_key=idempotency_key,
            request_payload={"operation": "reviewer.admin.request", "payload": payload},
            now=now,
        )
        if reservation["replayed"]:
            prior = reservation["response"]
            prior_row = connection.execute(
                "SELECT status FROM reviewer_admin_requests WHERE request_id=?",
                (prior.get("request_id"),),
            ).fetchone()
            if prior_row is None:
                raise RuntimeError("Idempotent reviewer request record is missing")
            return {
                "replayed": True,
                "response": {"request_id": prior["request_id"], "status": prior_row["status"]},
            }
        connection.execute(
            """INSERT INTO reviewer_admin_requests(
                   request_id,maker_issuer,maker_subject,tenant_id,action,
                   target_subject,capabilities_json,notes,status,created_at
               ) VALUES(?,?,?,?,?,?,?,?,'PENDING',?)""",
            (request_id, maker.issuer, maker.subject, maker.tenant_id, action,
             target_subject, json.dumps(grants, separators=(",", ":")), notes.strip(), now),
        )
        response = {"request_id": request_id, "status": "PENDING"}
        repository._insert_audit_outbox_event(
            connection, event_id=str(uuid4()), event_type="reviewer.admin.requested",
            actor_issuer=maker.issuer, actor_subject=maker.subject,
            entity_type="reviewer_admin_request", entity_id=request_id,
            payload={
                "request": payload,
                "authentication": {
                    "client_id": maker.client_id,
                    "auth_contexts": sorted(maker.auth_contexts),
                    "token_fingerprint": maker.token_fingerprint,
                },
            }, occurred_at=now,
        )
        repository.complete_review_idempotency(
            connection, issuer=maker.issuer, subject=maker.subject,
            idempotency_key=idempotency_key, response=response, completed_at=now,
        )
        return {"replayed": False, "response": response}


def decide_reviewer_admin_request(
    repository: SQLiteRepository,
    checker: ReviewerPrincipal,
    *,
    request_id: str,
    decision: str,
    idempotency_key: str,
    notes: str = "",
) -> dict:
    """Approve/reject a pending maker request with a distinct authenticated checker."""
    if not isinstance(checker, ReviewerPrincipal):
        raise ReviewerAuthorizationError("An authenticated checker principal is required")
    if not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 64:
        raise ValueError("Reviewer administration request ID is invalid")
    if decision not in {"APPROVE", "REJECT"}:
        raise ValueError("Reviewer administration decision is invalid")
    if not isinstance(notes, str) or len(notes.strip()) < 10 or len(notes) > 2000:
        raise ValueError("Reviewer administration decision notes must contain 10-2000 characters")

    with repository._connect() as connection:
        row = connection.execute(
            """SELECT * FROM reviewer_admin_requests WHERE request_id=?""",
            (request_id,),
        ).fetchone()
    if row is None:
        raise KeyError("Reviewer administration request was not found")
    maker_id = (row["maker_issuer"], row["maker_subject"])
    if maker_id == checker.principal_id:
        raise ReviewerAuthorizationError("The requesting maker cannot approve their own request")
    if row["tenant_id"] != checker.tenant_id or row["maker_issuer"] != checker.issuer:
        raise ReviewerAuthorizationError("Reviewer administration request belongs to another tenant")

    target_subject = row["target_subject"]
    action = row["action"]
    grants = json.loads(row["capabilities_json"])
    now = datetime.now(timezone.utc).isoformat()
    request_payload = {
        "request_id": request_id, "decision": decision,
        "maker_issuer": maker_id[0], "maker_subject": maker_id[1],
        "action": action, "target_subject": target_subject,
        "capabilities": grants, "decision_notes": notes.strip(),
    }
    entity_hash = hashlib.sha256(request_id.encode("utf-8")).hexdigest()

    def mutation(connection):
        current = connection.execute(
            "SELECT * FROM reviewer_admin_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
        if (current is None or current["status"] != "PENDING"
                or current["maker_issuer"] != maker_id[0]
                or current["maker_subject"] != maker_id[1]
                or current["action"] != action
                or current["target_subject"] != target_subject
                or current["tenant_id"] != checker.tenant_id):
            raise ReviewerAuthorizationError("Reviewer administration request changed or is no longer pending")

        if decision == "APPROVE":
            target_id = (checker.issuer, target_subject)
            if target_id == checker.principal_id or target_id == maker_id:
                raise ReviewerAuthorizationError("Requester and checker cannot be the target reviewer")
            existing = connection.execute(
                "SELECT tenant_id FROM reviewer_principals WHERE issuer=? AND subject=?",
                target_id,
            ).fetchone()
            if existing is not None and existing["tenant_id"] != checker.tenant_id:
                raise ReviewerAuthorizationError("Target reviewer is bound to a different tenant")
            if action == "PROVISION":
                connection.execute(
                    """INSERT INTO reviewer_principals(
                           issuer,subject,tenant_id,enabled,created_at,updated_at
                       ) VALUES(?,?,?,1,?,?)
                       ON CONFLICT(issuer,subject) DO UPDATE SET
                           enabled=1,updated_at=excluded.updated_at""",
                    (checker.issuer, target_subject, checker.tenant_id, now, now),
                )
                connection.execute(
                    "DELETE FROM reviewer_capabilities WHERE issuer=? AND subject=?",
                    target_id,
                )
                granted_by = json.dumps(list(checker.principal_id), separators=(",", ":"))
                for capability in grants:
                    if capability not in ALLOWED_CAPABILITIES:
                        raise ReviewerAuthorizationError("Pending request contains an unrecognized capability")
                    connection.execute(
                        """INSERT INTO reviewer_capabilities(
                               issuer,subject,capability,granted_at,granted_by
                           ) VALUES(?,?,?,?,?)""",
                        (checker.issuer, target_subject, capability, now, granted_by),
                    )
            else:
                if existing is None:
                    raise KeyError("Target reviewer principal is not provisioned")
                connection.execute(
                    """UPDATE reviewer_principals SET enabled=0,updated_at=?
                       WHERE issuer=? AND subject=?""",
                    (now, *target_id),
                )
                connection.execute(
                    "DELETE FROM reviewer_capabilities WHERE issuer=? AND subject=?",
                    target_id,
                )

        connection.execute(
            """UPDATE reviewer_admin_requests
               SET status=?,decided_at=?,decided_by_issuer=?,decided_by_subject=?
               WHERE request_id=? AND status='PENDING'""",
            ("APPROVED" if decision == "APPROVE" else "REJECTED",
             now, checker.issuer, checker.subject, request_id),
        )
        return {
            "request_id": request_id,
            "status": "APPROVED" if decision == "APPROVE" else "REJECTED",
            "target_subject": target_subject,
            "action": action,
        }

    return execute_protected_review_transaction(
        repository, checker, "reviewer.administer",
        idempotency_key=idempotency_key,
        request_payload=request_payload,
        event_type="reviewer.admin.decided",
        entity_type="reviewer_admin_request",
        entity_id=entity_hash,
        audit_payload={"request": request_payload},
        mutation=mutation,
        maker_principal_id=maker_id,
    )


def list_pending_reviewer_admin_requests(
    repository: SQLiteRepository,
    reviewer: ReviewerPrincipal,
    *,
    limit: int = 50,
) -> dict:
    """List pending administrator requests for an authorized reviewer administrator."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("Reviewer administration page size must be between 1 and 100")
    with repository._connect() as connection:
        # Authorization and queue retrieval share one read snapshot; a grant
        # revocation cannot race a previously completed out-of-transaction check.
        connection.execute("BEGIN")
        authorize_reviewer(
            reviewer, ADMIN_CAPABILITY,
            lambda principal_id: _registry_lookup(connection, principal_id),
        )
        rows = connection.execute(
            """SELECT request_id,maker_subject,tenant_id,action,target_subject,
                      capabilities_json,notes,status,created_at
               FROM reviewer_admin_requests
               WHERE tenant_id=? AND status='PENDING'
               ORDER BY created_at,request_id LIMIT ?""",
            (reviewer.tenant_id, limit),
        ).fetchall()
    return {
        "requests": [
            {
                "request_id": row["request_id"],
                "maker_subject": row["maker_subject"],
                "action": row["action"],
                "target_subject": row["target_subject"],
                "capabilities": json.loads(row["capabilities_json"]),
                "notes": row["notes"],
                "status": row["status"],
                "created_at": row["created_at"],
            }
            for row in rows
        ],
        "count": len(rows),
        "limit": limit,
    }
