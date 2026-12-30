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
                first_observed_at TEXT NOT NULL,
                last_observed_at TEXT NOT NULL,
                review_status TEXT NOT NULL DEFAULT 'UNREVIEWED'
                    CHECK(review_status IN ('UNREVIEWED','IN_REVIEW','DISMISSED')),
                qualification_usable INTEGER NOT NULL DEFAULT 0 CHECK(qualification_usable=0),
                UNIQUE(chain_id, token_address)
            )
        """)
        connection.execute("BEGIN")
        for row in candidates:
            if not isinstance(row, dict):
                skipped += 1
                continue
            chain, address = row.get("chain_id"), row.get("token_address")
            if not isinstance(chain, str) or not chain.strip() or not isinstance(address, str) or not address.strip():
                skipped += 1
                continue
            chain, address = chain.strip().lower(), address.strip().lower()
            existing = connection.execute(
                "SELECT * FROM token_discovery_candidates WHERE chain_id=? AND token_address=?",
                (chain, address),
            ).fetchone()
            signals = row.get("signals") if isinstance(row.get("signals"), list) else []
            urls = row.get("source_urls") if isinstance(row.get("source_urls"), list) else []
            metrics = row.get("market_observations") if isinstance(row.get("market_observations"), dict) else {}
            if existing is None:
                connection.execute("""
                    INSERT INTO token_discovery_candidates(
                        chain_id,token_address,token_name,token_symbol,project_url,
                        signals_json,source_urls_json,market_observations_json,
                        first_observed_at,last_observed_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?)
                """, (chain,address,row.get("token_name"),row.get("token_symbol"),row.get("project_url"),
                      json.dumps(sorted(set(signals))),json.dumps(sorted(set(urls))),
                      json.dumps(metrics,sort_keys=True),observed_at,observed_at))
                inserted += 1
            else:
                merged_signals = sorted(set(json.loads(existing["signals_json"])) | set(signals))
                merged_urls = sorted(set(json.loads(existing["source_urls_json"])) | set(urls))
                merged_metrics = json.loads(existing["market_observations_json"])
                merged_metrics.update(metrics)
                connection.execute("""
                    UPDATE token_discovery_candidates
                    SET token_name=COALESCE(?,token_name),
                        token_symbol=COALESCE(?,token_symbol),
                        project_url=COALESCE(?,project_url),
                        signals_json=?,source_urls_json=?,market_observations_json=?,
                        last_observed_at=?
                    WHERE token_candidate_id=?
                """, (row.get("token_name"),row.get("token_symbol"),row.get("project_url"),
                      json.dumps(merged_signals),json.dumps(merged_urls),
                      json.dumps(merged_metrics,sort_keys=True),observed_at,existing["token_candidate_id"]))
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
                       first_observed_at,last_observed_at,review_status,qualification_usable
                FROM token_discovery_candidates
                ORDER BY last_observed_at DESC,token_candidate_id DESC LIMIT ?
            """, (limit,)).fetchall()
        except sqlite3.OperationalError:
            rows = []
        candidates = []
        for row in rows:
            item = dict(row)
            for field, key in (("signals_json","signals"),("source_urls_json","source_urls"),
                               ("market_observations_json","market_observations")):
                item[key] = json.loads(item.pop(field))
            candidates.append(item)
        return {"count": len(candidates), "candidates": candidates,
                "qualification_usable": False}
    finally:
        connection.close()
