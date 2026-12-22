"""SQLite persistence for companies, discovery signals, opportunities, evidence, and audit events."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

from bd_master.discovery.review import SignalReviewState, validate_transition
from bd_master.models import AuditEvent, Company, DecisionStatus, Evidence, Opportunity


class SQLiteRepository:
    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _initialize(self) -> None:
        schema_path = Path(__file__).with_name("schema.sql")
        with self._connect() as connection:
            connection.executescript(schema_path.read_text(encoding="utf-8"))

    def save_signals(self, signals, actor: str = "discovery") -> int:
        """Insert signals idempotently; return the number of newly stored signals."""
        inserted = 0
        with self._connect() as connection:
            for signal in signals:
                cursor = connection.execute(
                    """INSERT OR IGNORE INTO discovery_signals(
                       signal_id,pipeline,source_name,feed_url,article_url,title,summary,
                       publisher,published_at,matched_terms_json,observed_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        signal.signal_id, signal.pipeline.value, signal.source_name,
                        signal.feed_url, signal.article_url, signal.title, signal.summary,
                        signal.publisher, signal.published_at,
                        json.dumps(list(signal.matched_terms)), signal.observed_at.isoformat(),
                    ),
                )
                if cursor.rowcount:
                    inserted += 1
                    connection.execute(
                        """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                           VALUES(?,?,?,?,?)""",
                        (signal.signal_id, "discovery_signal_saved", actor,
                         json.dumps({"pipeline": signal.pipeline.value, "article_url": signal.article_url}),
                         datetime.now(timezone.utc).isoformat()),
                    )
        return inserted

    def list_signals(self, review_state: str | None = None, pipeline: str | None = None) -> list[dict]:
        query = """SELECT signal_id,pipeline,source_name,feed_url,article_url,title,summary,
                   publisher,published_at,matched_terms_json,observed_at,review_state,
                   review_notes,company_id,reviewed_by,reviewed_at
                   FROM discovery_signals"""
        clauses: list[str] = []
        params: list[str] = []
        if review_state is not None:
            clauses.append("review_state=?")
            params.append(SignalReviewState(review_state).value)
        if pipeline is not None:
            clauses.append("pipeline=?")
            params.append(pipeline)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY observed_at DESC, signal_id"
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["matched_terms"] = json.loads(item.pop("matched_terms_json"))
            result.append(item)
        return result

    def update_signal_review(
        self, signal_id: str, target_state: str, actor: str, notes: str | None = None
    ) -> None:
        if not actor.strip():
            raise ValueError("A reviewer actor label is required")
        with self._connect() as connection:
            row = connection.execute(
                "SELECT review_state FROM discovery_signals WHERE signal_id=?", (signal_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Unknown discovery signal: {signal_id}")
            current, target = validate_transition(row["review_state"], target_state)
            now = datetime.now(timezone.utc).isoformat()
            connection.execute(
                """UPDATE discovery_signals SET review_state=?,review_notes=?,reviewed_by=?,reviewed_at=?
                   WHERE signal_id=?""",
                (target.value, notes, actor, now, signal_id),
            )
            connection.execute(
                """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                   VALUES(?,?,?,?,?)""",
                (signal_id, "signal_review_state_changed", actor,
                 json.dumps({"from": current.value, "to": target.value, "notes": notes}),
                 now),
            )

    def promote_signal(
        self,
        signal_id: str,
        company_name: str,
        website: str,
        first_party_evidence_url: str,
        first_party_evidence_excerpt: str,
        actor: str,
        country: str | None = None,
    ) -> str:
        """Create a REVIEW_REQUIRED company record from explicit human-verified details."""
        if not company_name.strip() or not first_party_evidence_excerpt.strip():
            raise ValueError("Company name and first-party evidence excerpt are required")
        if not actor.strip():
            raise ValueError("A reviewer actor label is required")
        website_parts = urlparse(website)
        evidence_parts = urlparse(first_party_evidence_url)
        if website_parts.scheme != "https" or not website_parts.hostname:
            raise ValueError("Company website must be an absolute HTTPS URL")
        if evidence_parts.scheme != "https" or not evidence_parts.hostname:
            raise ValueError("First-party evidence URL must be an absolute HTTPS URL")
        website_host = website_parts.hostname.lower().removeprefix("www.")
        evidence_host = evidence_parts.hostname.lower().removeprefix("www.")
        if evidence_host != website_host and not evidence_host.endswith("." + website_host):
            raise ValueError("First-party evidence must be hosted on the company's website domain")
        company_id = str(uuid4())
        now = datetime.now(timezone.utc)
        with self._connect() as connection:
            signal = connection.execute(
                "SELECT pipeline,review_state FROM discovery_signals WHERE signal_id=?", (signal_id,)
            ).fetchone()
            if signal is None:
                raise KeyError(f"Unknown discovery signal: {signal_id}")
            if signal["review_state"] != SignalReviewState.IN_REVIEW.value:
                raise ValueError("Signal must be IN_REVIEW before promotion")
            existing_companies = connection.execute(
                "SELECT company_id,website FROM companies"
            ).fetchall()
            for existing in existing_companies:
                existing_host = urlparse(existing["website"]).hostname
                if existing_host and existing_host.lower().removeprefix("www.") == website_host:
                    raise ValueError(f"Company website already exists as company_id {existing['company_id']}")
            connection.execute(
                "INSERT INTO companies(company_id,name,website,country,created_at) VALUES(?,?,?,?,?)",
                (company_id, company_name.strip(), website, country, now.isoformat()),
            )
            connection.execute(
                """INSERT INTO evidence(company_id,source_name,source_url,claim,excerpt,observed_at,confidence)
                   VALUES(?,?,?,?,?,?,?)""",
                (company_id, "Company first-party source", first_party_evidence_url,
                 "company_identity_and_first_party_presence", first_party_evidence_excerpt.strip(),
                 now.isoformat(), 0.5),
            )
            connection.execute(
                """INSERT INTO opportunities(company_id,pipeline,status,score,reasons_json)
                   VALUES(?,?,?,?,?)""",
                (company_id, signal["pipeline"], DecisionStatus.REVIEW_REQUIRED.value, 0.0,
                 json.dumps(["Promoted from a discovery signal; pipeline hard gates still require research"])),
            )
            connection.execute(
                """UPDATE discovery_signals SET review_state=?,company_id=?,reviewed_by=?,reviewed_at=?,
                   review_notes=? WHERE signal_id=?""",
                (SignalReviewState.PROMOTED_TO_COMPANY.value, company_id, actor, now.isoformat(),
                 "Human supplied company identity and first-party evidence", signal_id),
            )
            connection.execute(
                """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                   VALUES(?,?,?,?,?)""",
                (company_id, "company_promoted_from_signal", actor,
                 json.dumps({"signal_id": signal_id, "pipeline": signal["pipeline"],
                             "first_party_evidence_url": first_party_evidence_url}),
                 now.isoformat()),
            )
        return company_id

    def save_company(self, company: Company, actor: str = "system") -> None:
        """Idempotently upsert a company's current records and append an audit event."""
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO companies(company_id,name,website,country,created_at)
                   VALUES(?,?,?,?,?)
                   ON CONFLICT(company_id) DO UPDATE SET
                     name=excluded.name, website=excluded.website, country=excluded.country""",
                (company.company_id, company.name, company.website, company.country, company.created_at.isoformat()),
            )
            for item in company.evidence:
                connection.execute(
                    """INSERT OR IGNORE INTO evidence(company_id,source_name,source_url,claim,excerpt,observed_at,confidence)
                       VALUES(?,?,?,?,?,?,?)""",
                    (company.company_id, item.source_name, item.source_url, item.claim, item.excerpt,
                     item.observed_at.isoformat(), item.confidence),
                )
            for contact in company.contacts:
                connection.execute(
                    """INSERT OR IGNORE INTO contacts(company_id,full_name,role,source_url,publicly_listed,email)
                       VALUES(?,?,?,?,?,?)""",
                    (company.company_id, contact.full_name, contact.role, contact.source_url,
                     int(contact.publicly_listed), contact.email),
                )
            for opportunity in company.opportunities:
                connection.execute(
                    """INSERT INTO opportunities(company_id,pipeline,status,score,reasons_json)
                       VALUES(?,?,?,?,?)
                       ON CONFLICT(company_id,pipeline) DO UPDATE SET
                         status=excluded.status, score=excluded.score, reasons_json=excluded.reasons_json""",
                    (company.company_id, opportunity.pipeline.value, opportunity.status.value,
                     opportunity.score, json.dumps(opportunity.reasons)),
                )
            connection.execute(
                """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                   VALUES(?,?,?,?,datetime('now'))""",
                (company.company_id, "company_saved", actor,
                 json.dumps({"evidence_count": len(company.evidence),
                             "contact_count": len(company.contacts),
                             "opportunity_count": len(company.opportunities)})),
            )

    def record_event(self, event: AuditEvent) -> None:
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                   VALUES(?,?,?,?,?)""",
                (event.entity_id, event.action, event.actor,
                 json.dumps(event.details, sort_keys=True), event.occurred_at.isoformat()),
            )

    def list_companies(self) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT company_id,name,website,country,created_at FROM companies ORDER BY name"
            ).fetchall()
        return [dict(row) for row in rows]

    def list_audit_events(self, entity_id: str | None = None) -> list[dict]:
        query = "SELECT entity_id,action,actor,details_json,occurred_at FROM audit_events"
        params: tuple = ()
        if entity_id is not None:
            query += " WHERE entity_id=?"
            params = (entity_id,)
        query += " ORDER BY event_id"
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [dict(row) for row in rows]
