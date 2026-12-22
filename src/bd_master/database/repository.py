"""SQLite persistence for companies, pipeline opportunities, evidence, and audit events."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from bd_master.models import AuditEvent, Company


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
