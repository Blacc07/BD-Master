"""Safely research unregistered domains and review structured company identities.

Homepage content and JSON-LD identity claims remain unreviewed observations.
Only the explicit analyst identity-approval function can create a company shell;
it never adds qualification evidence or submits leads.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from uuid import uuid4
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from bd_master.research.first_party import (
    fetch_discovered_research_pages, inspect_first_party_page,
)
from bd_master.qualification.automated_analyst import (
    ANALYST_PRINCIPAL, sign_automated_decision, verify_automated_decision_signature,
)



_ORGANIZATION_TYPES = {
    "organization", "corporation", "financialservice", "localbusiness",
    "professionalservice", "store", "bankorcreditunion",
}


def extract_organization_identity_candidates(page: dict, candidate_domain: str) -> list[dict]:
    """Extract explicit same-domain Schema.org organization records as review-only candidates."""
    if not isinstance(page, dict) or not isinstance(candidate_domain, str):
        raise ValueError("A page observation and candidate domain are required")
    expected = candidate_domain.lower().removeprefix("www.").rstrip(".")
    found: dict[tuple[str, str], dict] = {}

    def visit(value, depth=0):
        if depth > 8:
            return
        if isinstance(value, list):
            for item in value[:100]:
                visit(item, depth + 1)
            return
        if not isinstance(value, dict):
            return
        raw_type = value.get("@type", [])
        types = raw_type if isinstance(raw_type, list) else [raw_type]
        normalized_types = {
            str(item).rsplit("/", 1)[-1].casefold()
            for item in types if isinstance(item, str)
        }
        if normalized_types & _ORGANIZATION_TYPES:
            name = value.get("name")
            website = value.get("url")
            legal_name = value.get("legalName")
            if isinstance(name, str) and name.strip() and isinstance(website, str):
                parsed = urlparse(website.strip())
                host = (parsed.hostname or "").lower().removeprefix("www.").rstrip(".")
                if (parsed.scheme == "https" and host == expected
                        and not parsed.username and not parsed.password
                        and parsed.port in (None, 443)):
                    key = (name.strip().casefold(), host)
                    found.setdefault(key, {
                        "company_name": name.strip()[:300],
                        "legal_name": legal_name.strip()[:300]
                            if isinstance(legal_name, str) and legal_name.strip() else None,
                        "organization_types": sorted(normalized_types & _ORGANIZATION_TYPES),
                        "official_website": f"https://{expected}",
                        "source_url": page.get("source_url"),
                        "retrieved_at": page.get("retrieved_at"),
                        "source_type": "SCHEMA_ORG_ORGANIZATION_JSON_LD",
                        "review_status": "UNREVIEWED",
                        "qualification_usable": False,
                        "qualification_effect": "NONE",
                    })
        # JSON-LD graphs and nested @graph/mainEntity records are common.
        for key in ("@graph", "mainEntity", "mainEntityOfPage", "publisher", "about"):
            if key in value:
                visit(value[key], depth + 1)

    for raw in page.get("structured_data", [])[:20]:
        if not isinstance(raw, str) or len(raw) > 200_000:
            continue
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            continue
        visit(parsed)
    return list(found.values())


def _ensure_identity_tables(connection) -> None:
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS new_company_identity_candidates (
            identity_candidate_id INTEGER PRIMARY KEY AUTOINCREMENT,
            candidate_id INTEGER NOT NULL REFERENCES new_company_candidates(candidate_id),
            company_name TEXT NOT NULL,
            legal_name TEXT,
            organization_types_json TEXT NOT NULL,
            official_website TEXT NOT NULL,
            source_url TEXT NOT NULL,
            retrieved_at TEXT NOT NULL,
            source_type TEXT NOT NULL CHECK(source_type='SCHEMA_ORG_ORGANIZATION_JSON_LD'),
            candidate_json TEXT NOT NULL,
            review_status TEXT NOT NULL DEFAULT 'UNREVIEWED' CHECK(review_status='UNREVIEWED'),
            qualification_usable INTEGER NOT NULL DEFAULT 0 CHECK(qualification_usable=0),
            created_at TEXT NOT NULL,
            UNIQUE(candidate_id,company_name,official_website,source_url,retrieved_at)
        );
        CREATE TABLE IF NOT EXISTS new_company_identity_reviews (
            review_id INTEGER PRIMARY KEY AUTOINCREMENT,
            identity_candidate_id INTEGER NOT NULL UNIQUE
                REFERENCES new_company_identity_candidates(identity_candidate_id),
            decision TEXT NOT NULL CHECK(decision IN ('APPROVE_COMPANY_IDENTITY','REJECT')),
            reviewed_by TEXT NOT NULL,
            reviewed_at TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            created_company_id TEXT UNIQUE
        );
        CREATE INDEX IF NOT EXISTS idx_new_company_identity_candidate
            ON new_company_identity_candidates(candidate_id,identity_candidate_id);
        CREATE TRIGGER IF NOT EXISTS trg_new_company_identity_reviews_no_update
        BEFORE UPDATE ON new_company_identity_reviews
        BEGIN
            SELECT RAISE(ABORT, 'company identity decisions are immutable');
        END;
        CREATE TRIGGER IF NOT EXISTS trg_new_company_identity_reviews_no_delete
        BEFORE DELETE ON new_company_identity_reviews
        BEGIN
            SELECT RAISE(ABORT, 'company identity decisions are immutable');
        END;
    """)


def list_identity_candidates(database_path: str, candidate_id: int | None = None) -> list[dict]:
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    try:
        _ensure_identity_tables(connection)
        query = """
            SELECT i.identity_candidate_id,i.candidate_id,i.company_name,i.legal_name,
                   i.organization_types_json,i.official_website,i.source_url,i.retrieved_at,
                   i.review_status,i.qualification_usable,r.decision AS review_decision,
                   r.reviewed_by,r.reviewed_at,r.notes,r.created_company_id
            FROM new_company_identity_candidates i
            LEFT JOIN new_company_identity_reviews r
              ON r.identity_candidate_id=i.identity_candidate_id
        """
        params = ()
        if candidate_id is not None:
            query += " WHERE i.candidate_id=?"
            params = (candidate_id,)
        query += " ORDER BY i.identity_candidate_id"
        return [
            {**dict(row), "organization_types": json.loads(row["organization_types_json"])}
            for row in connection.execute(query, params).fetchall()
        ]
    finally:
        connection.close()


def review_identity_candidate(
    database_path: str, identity_candidate_id: int, decision: str,
    actor: str, notes: str = "",
) -> dict:
    """Record one explicit analyst decision; approval creates a company shell only."""
    if isinstance(identity_candidate_id, bool) or not isinstance(identity_candidate_id, int) or identity_candidate_id < 1:
        raise ValueError("identity_candidate_id must be a positive integer")
    if decision not in {"APPROVE_COMPANY_IDENTITY", "REJECT"}:
        raise ValueError("Decision must be APPROVE_COMPANY_IDENTITY or REJECT")
    if not isinstance(actor, str) or not actor.strip():
        raise ValueError("An actor label is required")
    if not isinstance(notes, str):
        raise ValueError("Review notes must be text")
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    created_company_id = None
    reviewed_at = datetime.now(timezone.utc).isoformat()
    try:
        _ensure_identity_tables(connection)
        with connection:
            row = connection.execute("""
                SELECT i.*,c.candidate_domain,c.signal_id,c.pipeline
                FROM new_company_identity_candidates i
                JOIN new_company_candidates c ON c.candidate_id=i.candidate_id
                WHERE i.identity_candidate_id=?
            """, (identity_candidate_id,)).fetchone()
            if row is None:
                raise KeyError(f"Unknown company identity candidate: {identity_candidate_id}")
            existing = connection.execute(
                "SELECT review_id FROM new_company_identity_reviews WHERE identity_candidate_id=?",
                (identity_candidate_id,),
            ).fetchone()
            if existing:
                raise ValueError("Company identity candidate has already received an analyst decision")
            if row["review_status"] != "UNREVIEWED" or row["qualification_usable"] != 0:
                raise ValueError("Only unreviewed, non-qualifying identity candidates can be reviewed")
            if decision == "APPROVE_COMPANY_IDENTITY":
                website = urlparse(row["official_website"])
                host = (website.hostname or "").lower().removeprefix("www.").rstrip(".")
                if (website.scheme != "https" or host != row["candidate_domain"]
                        or website.username or website.password or website.port not in (None, 443)):
                    raise ValueError("Identity candidate website does not match the discovered domain")
                existing_companies = connection.execute(
                    "SELECT company_id,website FROM companies"
                ).fetchall()
                for existing_company in existing_companies:
                    existing_url = urlparse(existing_company["website"])
                    existing_host = (existing_url.hostname or "").lower().removeprefix("www.").rstrip(".")
                    if existing_host == host:
                        raise ValueError(
                            f"Company domain is already registered: {existing_company['company_id']}"
                        )
                signal = connection.execute(
                    "SELECT review_state,company_id FROM discovery_signals WHERE signal_id=?",
                    (row["signal_id"],),
                ).fetchone()
                if signal is None:
                    raise ValueError("The source discovery signal no longer exists")
                if signal["company_id"] is not None or signal["review_state"] not in {"NEW", "IN_REVIEW"}:
                    raise ValueError("The source discovery signal is already linked, promoted or dismissed")
                created_company_id = str(uuid4())
                connection.execute("""
                    INSERT INTO companies(company_id,name,website,country,created_at)
                    VALUES(?,?,?,NULL,?)
                """, (created_company_id, row["company_name"], row["official_website"], reviewed_at))
                connection.execute("""
                    INSERT INTO opportunities(company_id,pipeline,status,score,reasons_json)
                    VALUES(?,?,'REVIEW_REQUIRED',0,?)
                """, (
                    created_company_id, row["pipeline"],
                    json.dumps([
                        "Company identity explicitly approved from official-site structured data.",
                        "Pipeline hard gates, commercial evidence and metrics still require research.",
                    ]),
                ))
                connection.execute("""
                    UPDATE discovery_signals
                    SET company_id=?,review_state='PROMOTED_TO_COMPANY',
                        reviewed_by=?,reviewed_at=?,review_notes=?
                    WHERE signal_id=? AND company_id IS NULL
                """, (
                    created_company_id, actor.strip(), reviewed_at,
                    "Company identity explicitly approved from official-site JSON-LD candidate",
                    row["signal_id"],
                ))
                if connection.execute(
                    "SELECT changes()"
                ).fetchone()[0] != 1:
                    raise ValueError("Source discovery signal could not be linked atomically")
                connection.execute("""
                    INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                    VALUES(?,?,?,?,?)
                """, (
                    created_company_id, "company_identity_approved_from_jsonld", actor.strip(),
                    json.dumps({
                        "identity_candidate_id": identity_candidate_id,
                        "candidate_id": row["candidate_id"],
                        "source_url": row["source_url"],
                        "source_type": row["source_type"],
                        "review_decision": decision,
                        "qualification_effect": "NONE",
                        "source_signal_id": row["signal_id"],
                    }, sort_keys=True), reviewed_at,
                ))
            cursor = connection.execute("""
                INSERT INTO new_company_identity_reviews(
                    identity_candidate_id,decision,reviewed_by,reviewed_at,notes,created_company_id
                ) VALUES(?,?,?,?,?,?)
            """, (identity_candidate_id, decision, actor.strip(), reviewed_at, notes.strip(), created_company_id))
            connection.execute("""
                INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                VALUES(?,?,?,?,?)
            """, (
                str(row["candidate_id"]), "new_company_identity_candidate_reviewed", actor.strip(),
                json.dumps({
                    "identity_candidate_id": identity_candidate_id,
                    "review_id": cursor.lastrowid,
                    "decision": decision,
                    "created_company_id": created_company_id,
                }, sort_keys=True), reviewed_at,
            ))
        return {
            "identity_candidate_id": identity_candidate_id,
            "decision": decision,
            "created_company_id": created_company_id,
            "company_created": created_company_id is not None,
            "qualification_effect": "NONE",
        }
    finally:
        connection.close()



def automatically_register_identity_candidate(
    database_path: str, identity_candidate_id: int,
) -> dict:
    """Register a company shell only after a fresh, signed first-party identity decision."""
    if isinstance(identity_candidate_id, bool) or not isinstance(identity_candidate_id, int) or identity_candidate_id < 1:
        raise ValueError("identity_candidate_id must be a positive integer")
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    created_company_id = None
    now_dt = datetime.now(timezone.utc)
    now = now_dt.isoformat()
    try:
        _ensure_identity_tables(connection)
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("""
            SELECT i.*,c.candidate_domain,c.signal_id,c.pipeline,c.status AS candidate_status,
                   c.review_status AS candidate_review_status,
                   c.qualification_usable AS candidate_qualification_usable
            FROM new_company_identity_candidates i
            JOIN new_company_candidates c ON c.candidate_id=i.candidate_id
            WHERE i.identity_candidate_id=?
        """, (identity_candidate_id,)).fetchone()
        if row is None:
            raise KeyError(f"Unknown company identity candidate: {identity_candidate_id}")
        previous = connection.execute(
            "SELECT review_id,decision,reviewed_by,created_company_id FROM new_company_identity_reviews WHERE identity_candidate_id=?",
            (identity_candidate_id,),
        ).fetchone()
        if previous is not None:
            connection.commit()
            return {
                "identity_candidate_id": identity_candidate_id,
                "decision": previous["decision"],
                "analyst": previous["reviewed_by"],
                "company_id": previous["created_company_id"],
                "status": "ALREADY_DECIDED",
            }
        if (row["review_status"] != "UNREVIEWED" or row["qualification_usable"] != 0
                or row["candidate_status"] != "DOMAIN_MENTION_CANDIDATE"
                or row["candidate_review_status"] != "UNREVIEWED"
                or row["candidate_qualification_usable"] != 0):
            raise ValueError("Only unreviewed, non-qualifying company identity candidates can be registered")
        if row["source_type"] != "SCHEMA_ORG_ORGANIZATION_JSON_LD":
            raise ValueError("Unsupported company identity source type")
        website = urlparse(row["official_website"])
        source = urlparse(row["source_url"])
        try:
            valid_ports = website.port in (None, 443) and source.port in (None, 443)
        except ValueError:
            valid_ports = False
        website_host = (website.hostname or "").lower().removeprefix("www.").rstrip(".")
        source_host = (source.hostname or "").lower().removeprefix("www.").rstrip(".")
        if (website.scheme != "https" or source.scheme != "https" or not valid_ports
                or website.username or website.password or source.username or source.password
                or website_host != row["candidate_domain"]
                or (source_host != website_host and not source_host.endswith("." + website_host))):
            raise ValueError("Identity source and official website must match the discovered HTTPS domain")
        try:
            retrieved = datetime.fromisoformat(row["retrieved_at"].replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("Identity observation timestamp must be timezone-aware ISO-8601") from exc
        if retrieved.tzinfo is None or retrieved.utcoffset() is None:
            raise ValueError("Identity observation timestamp must include a timezone")
        retrieved = retrieved.astimezone(timezone.utc)
        if retrieved > now_dt + timedelta(minutes=5) or now_dt - retrieved > timedelta(days=90):
            raise ValueError("Automated identity registration requires a fresh observation no older than 90 days")
        organization_types = json.loads(row["organization_types_json"])
        if not isinstance(organization_types, list) or not organization_types:
            raise ValueError("Explicit Schema.org organization types are required")
        company_name = row["company_name"].strip()
        if len(company_name) < 3:
            raise ValueError("Company name is too short for automated registration")
        existing = connection.execute("SELECT company_id,website FROM companies").fetchall()
        for item in existing:
            host = (urlparse(item["website"]).hostname or "").lower().removeprefix("www.").rstrip(".")
            if host == website_host:
                raise ValueError(f"Company domain is already registered: {item['company_id']}")
        signal = connection.execute(
            "SELECT review_state,company_id FROM discovery_signals WHERE signal_id=?",
            (row["signal_id"],),
        ).fetchone()
        if signal is None or signal["company_id"] is not None or signal["review_state"] not in {"NEW", "IN_REVIEW"}:
            raise ValueError("Source discovery signal is already linked, promoted, dismissed, or unavailable")

        decision = {
            "decision_type": "AUTOMATED_COMPANY_IDENTITY_REGISTRATION",
            "identity_candidate_id": identity_candidate_id,
            "candidate_id": int(row["candidate_id"]),
            "signal_id": row["signal_id"],
            "pipeline": row["pipeline"],
            "company_name": company_name,
            "official_website": row["official_website"],
            "source_url": row["source_url"],
            "retrieved_at": retrieved.isoformat(),
            "organization_types": organization_types,
            "status": "APPROVED_COMPANY_IDENTITY",
            "submission_eligible": False,
            "opportunity_score": 0.0,
            "evidence_confidence": 0.0,
            "evaluated_at": now,
            "evidence": [{
                "source_url": row["source_url"],
                "claim": "company_identity_and_first_party_presence",
                "excerpt": company_name,
            }],
        }
        signed = sign_automated_decision(decision)
        if not verify_automated_decision_signature(signed):
            raise ValueError("Automated analyst identity signature verification failed")

        created_company_id = str(uuid4())
        connection.execute("""
            INSERT INTO companies(company_id,name,website,country,created_at)
            VALUES(?,?,?,NULL,?)
        """, (created_company_id, company_name, row["official_website"], now))
        connection.execute("""
            INSERT INTO opportunities(company_id,pipeline,status,score,reasons_json)
            VALUES(?,?,'REVIEW_REQUIRED',0,?)
        """, (
            created_company_id, row["pipeline"],
            json.dumps([
                "Company identity was registered by the authenticated automated analyst from fresh same-domain Schema.org Organization data.",
                "This creates a research target only; pipeline evidence and commercial qualification gates remain unsatisfied until verified.",
            ]),
        ))
        connection.execute("""
            UPDATE discovery_signals
            SET company_id=?,review_state='PROMOTED_TO_COMPANY',
                reviewed_by=?,reviewed_at=?,review_notes=?
            WHERE signal_id=? AND company_id IS NULL
        """, (
            created_company_id, ANALYST_PRINCIPAL, now,
            "Automated signed company identity registration; not a qualification decision",
            row["signal_id"],
        ))
        if connection.execute("SELECT changes()").fetchone()[0] != 1:
            raise ValueError("Source discovery signal could not be linked atomically")
        connection.execute("""
            INSERT INTO new_company_identity_reviews(
                identity_candidate_id,decision,reviewed_by,reviewed_at,notes,created_company_id
            ) VALUES(?,'APPROVE_COMPANY_IDENTITY',?,?,?,?)
        """, (
            identity_candidate_id, ANALYST_PRINCIPAL, now,
            "Automated analyst decision; signed payload is retained in the immutable audit event.",
            created_company_id,
        ))
        connection.execute("""
            INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
            VALUES(?,?,?,?,?)
        """, (
            created_company_id, "company_identity_automatically_registered",
            ANALYST_PRINCIPAL,
            json.dumps({
                "identity_candidate_id": identity_candidate_id,
                "candidate_id": int(row["candidate_id"]),
                "source_signal_id": row["signal_id"],
                "source_url": row["source_url"],
                "official_website": row["official_website"],
                "qualification_effect": "NONE",
                "signed_analyst_decision": signed,
            }, sort_keys=True),
            now,
        ))
        connection.commit()
        return {
            "identity_candidate_id": identity_candidate_id,
            "company_id": created_company_id,
            "company_name": company_name,
            "official_website": row["official_website"],
            "analyst": ANALYST_PRINCIPAL,
            "status": "COMPANY_REGISTERED_FOR_RESEARCH",
            "qualification_eligible": False,
        }
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def research_candidate(database_path: str, candidate_id: int, *, persist: bool = False,
                      actor: str = "new_company_research", refresh_after_days: int = 7,
                      force_refresh: bool = False) -> dict:
    if isinstance(candidate_id, bool) or not isinstance(candidate_id, int) or candidate_id < 1:
        raise ValueError("candidate_id must be a positive integer")
    if not isinstance(actor, str) or not actor.strip():
        raise ValueError("An actor label is required")
    if isinstance(refresh_after_days, bool) or not isinstance(refresh_after_days, int) or not 1 <= refresh_after_days <= 90:
        raise ValueError("refresh_after_days must be an integer from 1 to 90")
    if not isinstance(force_refresh, bool):
        raise ValueError("force_refresh must be a boolean")

    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    try:
        candidate = connection.execute("""
            SELECT candidate_id,signal_id,pipeline,source_url,candidate_domain,status,
                   review_status,qualification_usable
            FROM new_company_candidates WHERE candidate_id=?
        """, (candidate_id,)).fetchone()
    except sqlite3.OperationalError as exc:
        connection.close()
        raise ValueError("No persisted new-company candidates exist in this database") from exc
    if candidate is None:
        connection.close()
        raise KeyError(f"Unknown new-company candidate: {candidate_id}")
    if candidate["status"] != "DOMAIN_MENTION_CANDIDATE":
        connection.close()
        raise ValueError("Candidate is not eligible for bounded homepage research")
    if candidate["review_status"] != "UNREVIEWED" or candidate["qualification_usable"] != 0:
        connection.close()
        raise ValueError("Only unreviewed, non-qualifying candidates can be researched")

    domain = candidate["candidate_domain"]
    if not force_refresh:
        try:
            recent = connection.execute("""
                SELECT source_url,page_title,retrieved_at,observation_json
                FROM new_company_domain_observations
                WHERE candidate_id=?
                ORDER BY retrieved_at DESC LIMIT 1
            """, (candidate_id,)).fetchone()
        except sqlite3.OperationalError:
            recent = None
        if recent:
            try:
                retrieved = datetime.fromisoformat(recent["retrieved_at"].replace("Z", "+00:00"))
                if retrieved.tzinfo is not None and retrieved.utcoffset() is not None:
                    age = datetime.now(timezone.utc) - retrieved.astimezone(timezone.utc)
                    if age < timedelta(days=refresh_after_days) and age >= timedelta(minutes=-5):
                        stored_observation = json.loads(recent["observation_json"])
                        identity_count = connection.execute(
                            "SELECT COUNT(*) FROM new_company_identity_candidates WHERE candidate_id=?",
                            (candidate_id,),
                        ).fetchone()[0]
                        connection.close()
                        return {
                            "candidate_id": candidate_id,
                            "candidate_domain": domain,
                            "status": "SKIPPED_RECENTLY_RESEARCHED",
                            "last_retrieved_at": recent["retrieved_at"],
                            "last_source_url": recent["source_url"],
                            "last_page_title": recent["page_title"],
                            "refresh_after_days": refresh_after_days,
                            "age_hours": round(age.total_seconds() / 3600, 2),
                            "identity_candidates_available": identity_count,
                            "qualification_effect": "NONE",
                        }
            except (ValueError, TypeError, json.JSONDecodeError, sqlite3.OperationalError):
                pass
    parsed = urlparse("https://" + domain)
    if parsed.scheme != "https" or parsed.hostname != domain or parsed.port:
        connection.close()
        raise ValueError("Candidate domain is not a valid HTTPS hostname")
    website = "https://" + domain
    try:
        page = inspect_first_party_page(website, website, purpose="company")
    except Exception as exc:
        connection.close()
        return {
            "candidate_id": candidate_id,
            "candidate_domain": domain,
            "status": "FETCH_FAILED",
            "error": f"{type(exc).__name__}: {exc}",
            "persisted": False,
            "qualification_effect": "NONE",
        }

    related_page_research = None
    related_page_observations = []
    if page.get("links"):
        try:
            related_page_research = fetch_discovered_research_pages(
                website,
                max_per_category=1,
                include_categories=[
                    "market_activity", "payment_infrastructure", "buying_mandates",
                ],
                category_limits={"buying_mandates": 2},
            )
            for category, records in related_page_research.get("pages", {}).items():
                for record in records:
                    related = record.get("observation")
                    if record.get("status") == "FETCHED_UNREVIEWED" and isinstance(related, dict):
                        related_page_observations.append({
                            **related,
                            "research_category": category,
                            "candidate_id": candidate_id,
                            "signal_id": candidate["signal_id"],
                            "pipeline": candidate["pipeline"],
                            "candidate_domain": domain,
                            "status": "FETCHED_UNREVIEWED",
                            "review_status": "UNREVIEWED",
                            "qualification_usable": False,
                            "qualification_effect": "NONE",
                        })
        except Exception as exc:
            # A secondary page-index failure must not discard a successful
            # homepage observation or be mistaken for a negative company signal.
            related_page_research = {
                "record_type": "FIRST_PARTY_RESEARCH_PAGE_BATCH",
                "status": "DISCOVERY_FAILED",
                "error_type": type(exc).__name__,
                "pages": {},
                "persisted": False,
                "qualification_effect": "NONE",
            }

    identity_candidates_by_key = {}
    for observed_page in [page, *related_page_observations]:
        for identity in extract_organization_identity_candidates(observed_page, domain):
            key = (
                identity["company_name"].casefold(), identity["official_website"],
                identity["source_url"], identity["retrieved_at"],
            )
            identity_candidates_by_key.setdefault(key, identity)
    identity_candidates = list(identity_candidates_by_key.values())

    observation = {
        "candidate_id": candidate_id,
        "signal_id": candidate["signal_id"],
        "pipeline": candidate["pipeline"],
        "candidate_domain": domain,
        "source_url": page["source_url"],
        "page_title": page["page_title"],
        "text_excerpt": page["text"][:2000],
        "retrieved_at": page["retrieved_at"],
        "status": "FETCHED_UNREVIEWED",
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "qualification_effect": "NONE",
        "related_page_research": related_page_research,
        "related_page_count": len(related_page_observations),
        "related_page_observations": related_page_observations,
        "identity_candidates": identity_candidates,
        "warnings": [
            "A reachable homepage does not prove that the article's domain mention identifies the company.",
            "Related pages are selected from same-site homepage links and remain unreviewed observations.",
            "JSON-LD organization records are first-party assertions, not independent verification.",
            "Company identity candidates remain unreviewed and cannot qualify a lead.",
        ],
    }
    inserted = False
    identity_inserted = 0
    if persist:
        now = datetime.now(timezone.utc).isoformat()
        with connection:
            _ensure_identity_tables(connection)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS new_company_domain_observations (
                    observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    candidate_id INTEGER NOT NULL REFERENCES new_company_candidates(candidate_id),
                    source_url TEXT NOT NULL,
                    page_title TEXT NOT NULL,
                    retrieved_at TEXT NOT NULL,
                    observation_json TEXT NOT NULL,
                    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED' CHECK(review_status='UNREVIEWED'),
                    qualification_usable INTEGER NOT NULL DEFAULT 0 CHECK(qualification_usable=0),
                    created_at TEXT NOT NULL,
                    UNIQUE(candidate_id,source_url,retrieved_at)
                )
            """)
            related_pages_persisted = 0
            pages_to_persist = [("homepage", page, observation)] + [
                ("related", related, related) for related in related_page_observations
            ]
            for page_kind, observed_page, page_payload in pages_to_persist:
                cursor = connection.execute("""
                    INSERT OR IGNORE INTO new_company_domain_observations(
                        candidate_id,source_url,page_title,retrieved_at,observation_json,
                        review_status,qualification_usable,created_at
                    ) VALUES(?,?,?,?,?,'UNREVIEWED',0,?)
                """, (
                    candidate_id, observed_page["source_url"], observed_page["page_title"],
                    observed_page["retrieved_at"], json.dumps(page_payload, sort_keys=True), now,
                ))
                if cursor.rowcount:
                    if page_kind == "homepage":
                        inserted = True
                        action = "new_company_homepage_observation_saved"
                    else:
                        related_pages_persisted += 1
                        action = "new_company_related_page_observation_saved"
                    connection.execute("""
                        INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                        VALUES(?,?,?,?,?)
                    """, (
                        candidate["signal_id"], action, actor,
                        json.dumps({
                            "candidate_id": candidate_id,
                            "candidate_domain": domain,
                            "source_url": observed_page["source_url"],
                            "research_category": page_payload.get("research_category", "homepage"),
                            "qualification_usable": False,
                        }, sort_keys=True), now,
                    ))
            for identity in observation["identity_candidates"]:
                cursor = connection.execute("""
                    INSERT OR IGNORE INTO new_company_identity_candidates(
                        candidate_id,company_name,legal_name,organization_types_json,
                        official_website,source_url,retrieved_at,source_type,candidate_json,
                        review_status,qualification_usable,created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,'UNREVIEWED',0,?)
                """, (
                    candidate_id, identity["company_name"], identity["legal_name"],
                    json.dumps(identity["organization_types"], sort_keys=True),
                    identity["official_website"], identity["source_url"],
                    identity["retrieved_at"], identity["source_type"],
                    json.dumps(identity, sort_keys=True), now,
                ))
                if cursor.rowcount:
                    identity_inserted += 1
                    connection.execute("""
                        INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                        VALUES(?,?,?,?,?)
                    """, (
                        candidate["signal_id"], "new_company_identity_candidate_saved", actor,
                        json.dumps({
                            "candidate_id": candidate_id,
                            "identity_candidate_id": cursor.lastrowid,
                            "company_name": identity["company_name"],
                            "official_website": identity["official_website"],
                            "source_url": identity["source_url"],
                            "qualification_usable": False,
                        }, sort_keys=True), now,
                    ))
    connection.close()
    return {
        **observation,
        "persisted": persist,
        "newly_persisted": inserted,
        "related_pages_researched": len(related_page_observations),
        "related_pages_persisted": related_pages_persisted if persist else 0,
        "identity_candidates_persisted": identity_inserted,
        "qualification_effect": "NONE",
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Inspect a new-company candidate and review explicit organization identity"
    )
    parser.add_argument("candidate_id", type=int, nargs="?", help="Persisted domain candidate ID to research")
    parser.add_argument("--db", default="bd_master.sqlite3")
    parser.add_argument("--persist", action="store_true", help="Save the page observation and JSON-LD identity candidates")
    parser.add_argument("--actor", default="new_company_research")
    parser.add_argument("--refresh-after-days", type=int, default=7)
    parser.add_argument("--force-refresh", action="store_true", help="Bypass the recent-research cooldown")
    parser.add_argument("--list-identities", action="store_true", help="List extracted identity candidates")
    parser.add_argument("--candidate-filter", type=int, help="Filter identity candidates by domain candidate ID")
    parser.add_argument("--review-identity", type=int, help="Identity candidate ID to review")
    parser.add_argument(
        "--decision", choices=["APPROVE_COMPANY_IDENTITY", "REJECT"],
        help="Explicit analyst decision for --review-identity",
    )
    parser.add_argument("--notes", default="")
    args = parser.parse_args(argv)
    if args.list_identities:
        result = {
            "identity_candidates": list_identity_candidates(args.db, args.candidate_filter),
        }
    elif args.review_identity is not None:
        if not args.decision:
            parser.error("--decision is required with --review-identity")
        result = review_identity_candidate(
            args.db, args.review_identity, args.decision, args.actor, args.notes,
        )
    else:
        if args.candidate_id is None:
            parser.error("candidate_id is required unless --list-identities or --review-identity is used")
        result = research_candidate(
            args.db, args.candidate_id, persist=args.persist, actor=args.actor,
        )
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
