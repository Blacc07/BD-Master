"""Persist public decision-maker candidates without promoting them to verified contacts.

This store is deliberately separate from the qualification evidence and legacy
contacts tables. Every row remains UNREVIEWED and has no qualification effect.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse


def save_public_contact_candidates(
    database_path: str | Path,
    company_id: str,
    candidates: list[dict],
    *,
    source_url: str,
    retrieved_at: str,
    actor: str = "people_research",
) -> int:
    """Idempotently persist explicitly sourced people candidates as unreviewed."""
    if not isinstance(actor, str) or not actor.strip():
        raise ValueError("An actor label is required")
    parsed = urlparse(source_url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError("People source must be a credential-free standard-port HTTPS URL")
    try:
        observed = datetime.fromisoformat(retrieved_at.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ValueError("retrieved_at must be an ISO-8601 timestamp") from exc
    if observed.tzinfo is None or observed.utcoffset() is None:
        raise ValueError("retrieved_at must include a timezone")

    prepared = []
    for item in candidates:
        if not isinstance(item, dict):
            raise ValueError("Each person candidate must be an object")
        name, role = item.get("full_name"), item.get("role")
        email = item.get("email")
        if not isinstance(name, str) or not name.strip() or not isinstance(role, str) or not role.strip():
            raise ValueError("Candidate name and role must be explicit")
        if item.get("source_url") != source_url:
            raise ValueError("Candidate source URL must match the fetched official page")
        if item.get("source_type") != "SCHEMA_ORG_PERSON_JSON_LD":
            raise ValueError("Unsupported people candidate source type")
        if email is not None and (not isinstance(email, str) or len(email) > 254 or "@" not in email or any(c.isspace() for c in email)):
            raise ValueError("Candidate email must be explicitly supplied and syntactically bounded")
        prepared.append((name.strip(), role.strip(), email, item))

    connection = sqlite3.connect(str(database_path))
    connection.row_factory = sqlite3.Row
    inserted = 0
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS public_contact_candidates (
                candidate_id INTEGER PRIMARY KEY AUTOINCREMENT,
                company_id TEXT NOT NULL REFERENCES companies(company_id),
                full_name TEXT NOT NULL,
                role TEXT NOT NULL,
                email TEXT,
                source_url TEXT NOT NULL,
                source_type TEXT NOT NULL CHECK(source_type='SCHEMA_ORG_PERSON_JSON_LD'),
                retrieved_at TEXT NOT NULL,
                review_status TEXT NOT NULL DEFAULT 'UNREVIEWED' CHECK(review_status='UNREVIEWED'),
                qualification_effect TEXT NOT NULL DEFAULT 'NONE' CHECK(qualification_effect='NONE'),
                candidate_json TEXT NOT NULL,
                UNIQUE(company_id,full_name,role,source_url)
            )
        """)
        if connection.execute("SELECT 1 FROM companies WHERE company_id=?", (company_id,)).fetchone() is None:
            raise KeyError(f"Unknown company: {company_id}")
        for name, role, email, item in prepared:
            cursor = connection.execute("""
                INSERT OR IGNORE INTO public_contact_candidates(
                    company_id,full_name,role,email,source_url,source_type,retrieved_at,
                    review_status,qualification_effect,candidate_json
                ) VALUES(?,?,?,?,?,? ,?,'UNREVIEWED','NONE',?)
            """, (
                company_id, name, role, email, source_url,
                "SCHEMA_ORG_PERSON_JSON_LD", observed.isoformat(),
                json.dumps(item, sort_keys=True),
            ))
            if cursor.rowcount:
                inserted += 1
                connection.execute("""
                    INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                    VALUES(?,?,?,?,?)
                """, (
                    company_id, "public_contact_candidate_saved", actor,
                    json.dumps({
                        "full_name": name, "role": role, "source_url": source_url,
                        "review_status": "UNREVIEWED", "qualification_effect": "NONE",
                    }, sort_keys=True),
                    datetime.now(timezone.utc).isoformat(),
                ))
        connection.commit()
        return inserted
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def list_public_contact_candidates(database_path: str | Path, company_id: str) -> list[dict]:
    """List persisted candidates; this never promotes them to verified contacts."""
    connection = sqlite3.connect(str(database_path))
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute("""
            SELECT candidate_id,company_id,full_name,role,email,source_url,source_type,
                   retrieved_at,review_status,qualification_effect
            FROM public_contact_candidates
            WHERE company_id=? ORDER BY full_name,role,candidate_id
        """, (company_id,)).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()
