"""Persist public token discoveries as review-only research candidates."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def persist_token_candidates(database_path: str | Path, candidates: list[dict], *, observed_at: str) -> dict:
    """Idempotently store token observations without creating companies or evidence."""
    if not isinstance(candidates, list):
        raise ValueError("candidates must be a list")
    try:
        observed = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("observed_at must be timezone-aware ISO-8601") from exc
    if observed.tzinfo is None or observed.utcoffset() is None:
        raise ValueError("observed_at must include a timezone")
    observed_at = observed.astimezone(timezone.utc).isoformat()
    connection = sqlite3.connect(str(database_path))
    connection.row_factory = sqlite3.Row
    inserted = updated = skipped = 0
    try:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS token_discovery_candidates (
                token_candidate_id INTEGER PRIMARY KEY AUTOINCREMENT,
                chain_id TEXT NOT NULL,
                token_address TEXT NOT NULL,
                token_name TEXT,
                token_symbol TEXT,
                project_url TEXT,
                signals_json TEXT NOT NULL,
                source_urls_json TEXT NOT NULL,
                market_observations_json TEXT NOT NULL,
                market_gap_assessment_json TEXT NOT NULL DEFAULT '{}',
                first_observed_at TEXT NOT NULL,
                last_observed_at TEXT NOT NULL,
                review_status TEXT NOT NULL DEFAULT 'UNREVIEWED'
                    CHECK(review_status IN ('UNREVIEWED','IN_REVIEW','DISMISSED')),
                qualification_usable INTEGER NOT NULL DEFAULT 0 CHECK(qualification_usable=0),
                UNIQUE(chain_id, token_address)
            )
        """)
        columns = {row[1] for row in connection.execute("PRAGMA table_info(token_discovery_candidates)")}
        if "market_gap_assessment_json" not in columns:
            connection.execute("ALTER TABLE token_discovery_candidates ADD COLUMN market_gap_assessment_json TEXT NOT NULL DEFAULT '{}'")
        connection.execute("BEGIN")
        for row in candidates:
            if not isinstance(row, dict):
                skipped += 1
                continue
            chain, address = row.get("chain_id"), row.get("token_address")
            if not isinstance(chain, str) or not chain.strip() or not isinstance(address, str) or not address.strip():
                skipped += 1
                continue
            chain = chain.strip().lower()
            address = address.strip()
            # EVM addresses are case-insensitive; preserve case-sensitive encodings
            # (for example Solana base58) to avoid merging distinct token accounts.
            if chain in {"ethereum", "base", "arbitrum", "optimism", "polygon", "avalanche", "bsc", "fantom", "linea", "zksync", "blast", "mantle"} or address.startswith("0x"):
                address = address.lower()
            existing = connection.execute(
                "SELECT * FROM token_discovery_candidates WHERE chain_id=? AND token_address=?",
                (chain, address),
            ).fetchone()
            signals = sorted({value.strip() for value in row.get("signals", []) if isinstance(value, str) and value.strip()}) if isinstance(row.get("signals"), list) else []
            urls = sorted({value.strip() for value in row.get("source_urls", []) if isinstance(value, str) and value.strip()}) if isinstance(row.get("source_urls"), list) else []
            raw_metrics = row.get("market_observations") if isinstance(row.get("market_observations"), dict) else {}
            raw_gap = row.get("market_gap_assessment") if isinstance(row.get("market_gap_assessment"), dict) else {}
            # Keep only JSON-serializable scalar/list/object values; reject NaN/Infinity.
            try:
                metrics = json.loads(json.dumps(raw_metrics, allow_nan=False))
            except (TypeError, ValueError):
                metrics = {}
            try:
                gap_assessment = json.loads(json.dumps(raw_gap, allow_nan=False))
            except (TypeError, ValueError):
                gap_assessment = {}
            if gap_assessment and (gap_assessment.get("review_status") != "UNREVIEWED"
                    or gap_assessment.get("qualification_usable") is not False
                    or gap_assessment.get("qualification_effect") != "NONE"):
                raise ValueError("Market-gap assessments must remain unreviewed and non-qualifying")
            def _optional_text(field: str, maximum: int) -> str | None:
                value = row.get(field)
                return value.strip()[:maximum] if isinstance(value, str) and value.strip() else None
            token_name = _optional_text("token_name", 160)
            token_symbol = _optional_text("token_symbol", 40)
            project_url = _optional_text("project_url", 2048)
            if existing is None:
                connection.execute("""
                    INSERT INTO token_discovery_candidates(
                        chain_id,token_address,token_name,token_symbol,project_url,
                        signals_json,source_urls_json,market_observations_json,
                        market_gap_assessment_json,first_observed_at,last_observed_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                """, (chain,address,token_name,token_symbol,project_url,
                      json.dumps(sorted(set(signals))),json.dumps(sorted(set(urls))),
                      json.dumps(metrics,sort_keys=True),json.dumps(gap_assessment,sort_keys=True),observed_at,observed_at))
                inserted += 1
            else:
                merged_signals = sorted(set(json.loads(existing["signals_json"])) | set(signals))
                merged_urls = sorted(set(json.loads(existing["source_urls_json"])) | set(urls))
                merged_metrics = json.loads(existing["market_observations_json"])
                merged_metrics.update({key: value for key, value in metrics.items() if value is not None})
                connection.execute("""
                    UPDATE token_discovery_candidates
                    SET token_name=COALESCE(?,token_name),
                        token_symbol=COALESCE(?,token_symbol),
                        project_url=COALESCE(?,project_url),
                        signals_json=?,source_urls_json=?,market_observations_json=?,
                        market_gap_assessment_json=?,last_observed_at=?
                    WHERE token_candidate_id=?
                """, (token_name,token_symbol,project_url,
                      json.dumps(merged_signals),json.dumps(merged_urls),
                      json.dumps(merged_metrics,sort_keys=True),json.dumps(gap_assessment,sort_keys=True),observed_at,existing["token_candidate_id"]))
                updated += 1
        connection.commit()
        return {"inserted": inserted, "updated": updated, "skipped": skipped,
                "qualification_usable": False, "companies_created": 0, "outreach_sent": False}
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def list_token_candidates(database_path: str | Path, *, limit: int = 100) -> dict:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise ValueError("limit must be an integer from 1 to 1000")
    connection = sqlite3.connect(str(database_path))
    connection.row_factory = sqlite3.Row
    try:
        try:
            rows = connection.execute("""
                SELECT token_candidate_id,chain_id,token_address,token_name,token_symbol,
                       project_url,signals_json,source_urls_json,market_observations_json,
                       market_gap_assessment_json,first_observed_at,last_observed_at,review_status,qualification_usable
                FROM token_discovery_candidates
                ORDER BY last_observed_at DESC,token_candidate_id DESC LIMIT ?
            """, (limit,)).fetchall()
        except sqlite3.OperationalError:
            rows = []
        candidates = []
        for row in rows:
            item = dict(row)
            for field, key in (("signals_json","signals"),("source_urls_json","source_urls"),
                               ("market_observations_json","market_observations"),
                               ("market_gap_assessment_json","market_gap_assessment")):
                item[key] = json.loads(item.pop(field))
            candidates.append(item)
        return {"count": len(candidates), "candidates": candidates,
                "qualification_usable": False}
    finally:
        connection.close()



def set_token_candidate_review_status(
    database_path: str | Path,
    candidate_id: int,
    target_status: str,
    *,
    actor: str | None = None,
    notes: str | None = None,
    changed_at: str | None = None,
) -> dict:
    """Change a token candidate's human-review state and append an audit event."""
    allowed = {"UNREVIEWED", "IN_REVIEW", "DISMISSED"}
    if isinstance(candidate_id, bool) or not isinstance(candidate_id, int) or candidate_id < 1:
        raise ValueError("candidate_id must be a positive integer")
    if target_status not in allowed:
        raise ValueError(f"target_status must be one of {sorted(allowed)}")
    actor_value = actor.strip()[:120] if isinstance(actor, str) and actor.strip() else "operator"
    notes_value = notes.strip()[:2000] if isinstance(notes, str) and notes.strip() else None
    timestamp = changed_at or datetime.now(timezone.utc).isoformat()
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("changed_at must be timezone-aware ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("changed_at must include a timezone")
    timestamp = parsed.astimezone(timezone.utc).isoformat()

    connection = sqlite3.connect(str(database_path))
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS token_candidate_review_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                token_candidate_id INTEGER NOT NULL,
                previous_status TEXT NOT NULL,
                target_status TEXT NOT NULL,
                actor TEXT NOT NULL,
                notes TEXT,
                changed_at TEXT NOT NULL
            )
        """)
        candidate = connection.execute(
            "SELECT review_status, qualification_usable FROM token_discovery_candidates WHERE token_candidate_id=?",
            (candidate_id,),
        ).fetchone()
        if candidate is None:
            raise ValueError(f"token candidate {candidate_id} does not exist")
        if candidate["qualification_usable"] != 0:
            raise ValueError("token candidates must remain non-qualifying")
        previous = candidate["review_status"]
        if previous != target_status:
            connection.execute(
                "UPDATE token_discovery_candidates SET review_status=? WHERE token_candidate_id=?",
                (target_status, candidate_id),
            )
            connection.execute("""
                INSERT INTO token_candidate_review_events(
                    token_candidate_id,previous_status,target_status,actor,notes,changed_at
                ) VALUES(?,?,?,?,?,?)
            """, (candidate_id, previous, target_status, actor_value, notes_value, timestamp))
        connection.commit()
        return {"token_candidate_id": candidate_id, "previous_status": previous,
                "review_status": target_status, "changed": previous != target_status,
                "qualification_usable": False, "companies_created": 0, "outreach_sent": False}
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def list_token_candidate_review_events(database_path: str | Path, candidate_id: int) -> list[dict]:
    """Return append-only review history for one token candidate."""
    connection = sqlite3.connect(str(database_path))
    connection.row_factory = sqlite3.Row
    try:
        try:
            rows = connection.execute("""
                SELECT event_id,token_candidate_id,previous_status,target_status,actor,notes,changed_at
                FROM token_candidate_review_events
                WHERE token_candidate_id=? ORDER BY event_id
            """, (candidate_id,)).fetchall()
        except sqlite3.OperationalError:
            return []
        return [dict(row) for row in rows]
    finally:
        connection.close()



def link_token_candidate_to_company(
    database_path: str | Path,
    candidate_id: int,
    company_id: str,
    *,
    actor: str,
    notes: str = "",
    linked_at: str | None = None,
    automated: bool = False,
) -> dict:
    """Link a reviewed token to an existing company only after exact HTTPS domain corroboration.

    This is an attribution/research link only: it never creates a company,
    opportunity, qualification evidence, or outreach.
    """
    from urllib.parse import urlparse

    if isinstance(candidate_id, bool) or not isinstance(candidate_id, int) or candidate_id < 1:
        raise ValueError("candidate_id must be a positive integer")
    if not isinstance(company_id, str) or not company_id.strip():
        raise ValueError("company_id is required")
    if not isinstance(actor, str) or not actor.strip():
        raise ValueError("actor is required")
    if not isinstance(notes, str):
        raise ValueError("notes must be text")
    if not isinstance(automated, bool):
        raise ValueError("automated must be a boolean")
    if automated:
        from bd_master.qualification.automated_analyst import ANALYST_PRINCIPAL, authenticate_automated_analyst
        authenticate_automated_analyst()
        actor = ANALYST_PRINCIPAL
    timestamp = linked_at or datetime.now(timezone.utc).isoformat()
    try:
        parsed_time = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("linked_at must be timezone-aware ISO-8601") from exc
    if parsed_time.tzinfo is None or parsed_time.utcoffset() is None:
        raise ValueError("linked_at must include a timezone")
    timestamp = parsed_time.astimezone(timezone.utc).isoformat()

    def verified_host(value: str | None) -> str:
        parsed = urlparse(value or "")
        try:
            valid_port = parsed.port in (None, 443)
        except ValueError:
            valid_port = False
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                or parsed.password or not valid_port):
            raise ValueError("Project and company websites must be credential-free HTTPS URLs")
        return parsed.hostname.lower().removeprefix("www.").rstrip(".")

    connection = sqlite3.connect(str(database_path))
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("BEGIN IMMEDIATE")
        candidate = connection.execute("""
            SELECT token_candidate_id,project_url,review_status,qualification_usable
            FROM token_discovery_candidates WHERE token_candidate_id=?
        """, (candidate_id,)).fetchone()
        if candidate is None:
            raise ValueError(f"token candidate {candidate_id} does not exist")
        allowed_states = {"IN_REVIEW", "UNREVIEWED"} if automated else {"IN_REVIEW"}
        if candidate["review_status"] not in allowed_states:
            raise ValueError("Token candidate must be IN_REVIEW, or UNREVIEWED in authenticated autonomous mode")
        if candidate["qualification_usable"] != 0:
            raise ValueError("Token candidates must remain non-qualifying")
        company = connection.execute(
            "SELECT company_id,website FROM companies WHERE company_id=?",
            (company_id.strip(),),
        ).fetchone()
        if company is None:
            raise ValueError(f"company {company_id} does not exist")
        project_host = verified_host(candidate["project_url"])
        company_host = verified_host(company["website"])
        if project_host != company_host:
            raise ValueError("Token project URL and registered company website domains do not match")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS token_candidate_company_links (
                link_id INTEGER PRIMARY KEY AUTOINCREMENT,
                token_candidate_id INTEGER NOT NULL UNIQUE,
                company_id TEXT NOT NULL,
                verified_domain TEXT NOT NULL,
                actor TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                linked_at TEXT NOT NULL,
                qualification_effect TEXT NOT NULL DEFAULT 'NONE'
                    CHECK(qualification_effect='NONE')
            )
        """)
        connection.execute("""
            CREATE TRIGGER IF NOT EXISTS trg_token_candidate_company_links_no_update
            BEFORE UPDATE ON token_candidate_company_links
            BEGIN SELECT RAISE(ABORT, 'token company attribution links are immutable'); END;
        """)
        connection.execute("""
            CREATE TRIGGER IF NOT EXISTS trg_token_candidate_company_links_no_delete
            BEFORE DELETE ON token_candidate_company_links
            BEGIN SELECT RAISE(ABORT, 'token company attribution links are immutable'); END;
        """)
        existing = connection.execute(
            "SELECT company_id FROM token_candidate_company_links WHERE token_candidate_id=?",
            (candidate_id,),
        ).fetchone()
        if existing:
            if existing["company_id"] == company_id.strip():
                connection.commit()
                return {"token_candidate_id": candidate_id, "company_id": company_id.strip(),
                        "verified_domain": project_host, "status": "ALREADY_LINKED",
                        "qualification_effect": "NONE", "companies_created": 0, "outreach_sent": False}
            raise ValueError("Token candidate is already linked to a different company")
        connection.execute("""
            INSERT INTO token_candidate_company_links(
                token_candidate_id,company_id,verified_domain,actor,notes,linked_at
            ) VALUES(?,?,?,?,?,?)
        """, (candidate_id, company_id.strip(), project_host, actor.strip()[:120],
              notes.strip()[:2000], timestamp))
        connection.execute("""
            INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
            VALUES(?,?,?,?,?)
        """, (company_id.strip(), "token_candidate_attributed_to_existing_company",
              actor.strip()[:120], json.dumps({
                  "token_candidate_id": candidate_id,
                  "verified_domain": project_host,
                  "qualification_effect": "NONE",
                  "source": "authenticated_automated_exact_domain_match" if automated else "manual_reviewed_exact_domain_match",
              }, sort_keys=True), timestamp))
        connection.commit()
        return {"token_candidate_id": candidate_id, "company_id": company_id.strip(),
                "verified_domain": project_host, "status": "LINKED",
                "qualification_effect": "NONE", "companies_created": 0, "outreach_sent": False}
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def list_token_candidate_company_links(database_path: str | Path) -> list[dict]:
    connection = sqlite3.connect(str(database_path))
    connection.row_factory = sqlite3.Row
    try:
        try:
            rows = connection.execute("""
                SELECT link_id,token_candidate_id,company_id,verified_domain,actor,notes,linked_at,
                       qualification_effect
                FROM token_candidate_company_links ORDER BY link_id
            """).fetchall()
        except sqlite3.OperationalError:
            return []
        return [dict(row) for row in rows]
    finally:
        connection.close()
