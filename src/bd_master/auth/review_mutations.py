"""Authenticated service entry points for human review mutations.

These functions are the only supported route-facing mutation API. The older
SQLiteRepository actor-string methods remain for migration compatibility and
must not be exposed by an HTTP/API layer; they are tracked for conversion in
docs/reviewer-mutation-inventory.md.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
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


def promote_discovery_signal(
    repository: SQLiteRepository,
    principal: ReviewerPrincipal,
    *,
    maker_principal_id: tuple[str, str],
    signal_id: str,
    company_name: str,
    website: str,
    first_party_evidence_url: str,
    first_party_evidence_excerpt: str,
    country: str | None,
    idempotency_key: str,
) -> dict:
    """Promote a signal with independent maker/checker authorization.

    The maker is the persisted identity from the approved review request. The
    checker is the verified principal supplied by the authentication layer.
    """
    from urllib.parse import urlparse
    from uuid import uuid4

    from bd_master.models import DecisionStatus, Pipeline
    from bd_master.discovery.review import SignalReviewState

    for label, value in (
        ("signal ID", signal_id),
        ("company name", company_name),
        ("first-party evidence excerpt", first_party_evidence_excerpt),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"A non-empty {label} is required")
    if country is not None and not isinstance(country, str):
        raise ValueError("Country must be text or None")
    website_parts = urlparse(website)
    evidence_parts = urlparse(first_party_evidence_url)
    try:
        valid_ports = website_parts.port in (None, 443) and evidence_parts.port in (None, 443)
    except ValueError:
        valid_ports = False
    if (website_parts.scheme != "https" or not website_parts.hostname
            or website_parts.username or website_parts.password
            or evidence_parts.scheme != "https" or not evidence_parts.hostname
            or evidence_parts.username or evidence_parts.password or not valid_ports):
        raise ValueError("Company website and evidence must be standard-port absolute HTTPS URLs")
    website_host = website_parts.hostname.lower().removeprefix("www.")
    evidence_host = evidence_parts.hostname.lower().removeprefix("www.")
    if evidence_host != website_host and not evidence_host.endswith("." + website_host):
        raise ValueError("First-party evidence must be hosted on the company's website domain")

    company_id = str(uuid4())
    request = {
        "signal_id": signal_id, "company_name": company_name.strip(),
        "website": website, "first_party_evidence_url": first_party_evidence_url,
        "first_party_evidence_excerpt": first_party_evidence_excerpt.strip(),
        "country": country,
    }

    def mutation(connection: Any) -> dict:
        signal = connection.execute(
            "SELECT pipeline,review_state FROM discovery_signals WHERE signal_id=?",
            (signal_id,),
        ).fetchone()
        if signal is None:
            raise KeyError(f"Unknown discovery signal: {signal_id}")
        if signal["review_state"] != SignalReviewState.IN_REVIEW.value:
            raise ValueError("Signal must be IN_REVIEW before promotion")
        existing = connection.execute("SELECT company_id,website FROM companies").fetchall()
        for row in existing:
            existing_host = urlparse(row["website"]).hostname
            if existing_host and existing_host.lower().removeprefix("www.") == website_host:
                raise ValueError(f"Company website already exists as company_id {row['company_id']}")
        now = datetime.now(timezone.utc).isoformat()
        connection.execute(
            "INSERT INTO companies(company_id,name,website,country,created_at) VALUES(?,?,?,?,?)",
            (company_id, company_name.strip(), website, country, now),
        )
        connection.execute(
            """INSERT INTO evidence(
                   company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
               ) VALUES(?,?,?,?,?,?,?,?)""",
            (company_id, signal["pipeline"], "Company first-party source",
             first_party_evidence_url, "company_identity_and_first_party_presence",
             first_party_evidence_excerpt.strip(), now, 0.5),
        )
        connection.execute(
            """INSERT INTO opportunities(company_id,pipeline,status,score,reasons_json)
               VALUES(?,?,?,?,?)""",
            (company_id, signal["pipeline"], DecisionStatus.REVIEW_REQUIRED.value, 0.0,
             json.dumps(["Promoted from a discovery signal; pipeline hard gates still require research"])),
        )
        connection.execute(
            """UPDATE discovery_signals SET review_state=?,company_id=?,reviewed_by=?,
                   reviewed_at=?,review_notes=? WHERE signal_id=?""",
            (SignalReviewState.PROMOTED_TO_COMPANY.value, company_id,
             principal.subject, now,
             "Promoted through authenticated maker-checker review", signal_id),
        )
        return {"company_id": company_id, "signal_id": signal_id,
                "status": DecisionStatus.REVIEW_REQUIRED.value}

    return execute_protected_review_transaction(
        repository, principal, "signal.promote",
        idempotency_key=idempotency_key, request_payload=request,
        event_type="company.promoted_from_signal", entity_type="discovery_signal",
        entity_id=signal_id, audit_payload=request, mutation=mutation,
        maker_principal_id=maker_principal_id,
    )
