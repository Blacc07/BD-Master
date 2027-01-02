"""Persistent FIFO basket for bounded token-project enrichment batches."""
from __future__ import annotations

import json
import sqlite3
from decimal import Decimal
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


def _json_default(value: Any) -> str:
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _timestamp(value: str | None = None) -> str:
    parsed = datetime.now(timezone.utc) if value is None else datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamps must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat()


def _connect(database_path: str | Path) -> sqlite3.Connection:
    connection = sqlite3.connect(str(database_path), timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout=30000")
    return connection


def _ensure_schema(connection: sqlite3.Connection) -> None:
    connection.execute("""
        CREATE TABLE IF NOT EXISTS token_project_enrichment_queue (
            queue_id INTEGER PRIMARY KEY AUTOINCREMENT,
            chain_id TEXT NOT NULL,
            token_address TEXT NOT NULL,
            candidate_json TEXT NOT NULL,
            discovered_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDING'
                CHECK(status IN ('PENDING','PROCESSING','ENRICHED')),
            attempt_count INTEGER NOT NULL DEFAULT 0,
            claimed_at TEXT,
            enriched_at TEXT,
            result_json TEXT NOT NULL DEFAULT '{}',
            UNIQUE(chain_id, token_address)
        )
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_token_project_enrichment_pending
        ON token_project_enrichment_queue(status, discovered_at, queue_id)
    """)


def _identity(candidate: dict[str, Any]) -> tuple[str, str] | None:
    chain, address = candidate.get("chain_id"), candidate.get("token_address")
    if not isinstance(chain, str) or not chain.strip():
        return None
    if not isinstance(address, str) or not address.strip():
        return None
    chain, address = chain.strip().lower(), address.strip()
    if address.startswith("0x"):
        address = address.lower()
    return chain, address


def _merge_candidate_metadata(existing: dict, incoming: dict) -> tuple[dict, bool]:
    """Merge newly observed token metadata and detect new first-party/contact routes."""
    merged = dict(existing)
    materially_enriched = False
    for key in ("token_name", "token_symbol", "description", "project_url", "official_website", "website"):
        old, new = merged.get(key), incoming.get(key)
        if (not isinstance(old, str) or not old.strip()) and isinstance(new, str) and new.strip():
            merged[key] = new.strip()
            if key in {"project_url", "official_website", "website"}:
                materially_enriched = True

    old_links = merged.get("links") if isinstance(merged.get("links"), list) else []
    new_links = incoming.get("links") if isinstance(incoming.get("links"), list) else []
    seen = {
        (str(item.get("type") or "").casefold(), str(item.get("url") or "").casefold(),
         str(item.get("handle") or "").casefold())
        for item in old_links if isinstance(item, dict)
    }
    links = list(old_links)
    for item in new_links:
        if not isinstance(item, dict):
            continue
        key = (str(item.get("type") or "").casefold(), str(item.get("url") or "").casefold(),
               str(item.get("handle") or "").casefold())
        if key in seen:
            continue
        seen.add(key)
        links.append(item)
        kind = key[0]
        if kind in {"website", "web", "official_website", "homepage", "telegram", "discord",
                    "twitter", "x", "linkedin"}:
            materially_enriched = True
    if links:
        merged["links"] = links[:30]

    for key in ("signals", "source_urls"):
        old_values = merged.get(key) if isinstance(merged.get(key), list) else []
        new_values = incoming.get(key) if isinstance(incoming.get(key), list) else []
        values, seen_values = [], set()
        for value in [*old_values, *new_values]:
            try:
                marker = json.dumps(
                    value, ensure_ascii=False, sort_keys=True,
                    allow_nan=False, default=_json_default,
                )
            except (TypeError, ValueError):
                continue
            if marker not in seen_values:
                seen_values.add(marker)
                values.append(value)
        merged[key] = values

    old_metrics = merged.get("market_observations")
    new_metrics = incoming.get("market_observations")
    if isinstance(old_metrics, dict) or isinstance(new_metrics, dict):
        metrics = dict(old_metrics) if isinstance(old_metrics, dict) else {}
        for key, value in (new_metrics.items() if isinstance(new_metrics, dict) else []):
            if metrics.get(key) is None and value is not None:
                metrics[key] = value
        merged["market_observations"] = metrics
    return merged, materially_enriched


def enqueue_token_candidates(
    database_path: str | Path,
    candidates: list[dict],
    *,
    discovered_at: str,
) -> dict:
    """Add newly discovered exact-chain/address projects without requeueing enriched ones."""
    if not isinstance(candidates, list):
        raise ValueError("candidates must be a list")
    observed = _timestamp(discovered_at)
    inserted = refreshed = requeued = skipped = 0
    connection = _connect(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        _ensure_schema(connection)
        for candidate in candidates:
            if not isinstance(candidate, dict):
                skipped += 1
                continue
            identity = _identity(candidate)
            if identity is None:
                skipped += 1
                continue
            try:
                encoded = json.dumps(candidate, ensure_ascii=False, sort_keys=True, allow_nan=False, default=_json_default)
            except (TypeError, ValueError):
                skipped += 1
                continue
            chain, address = identity
            cursor = connection.execute("""
                INSERT OR IGNORE INTO token_project_enrichment_queue(
                    chain_id,token_address,candidate_json,discovered_at,last_seen_at
                ) VALUES(?,?,?,?,?)
            """, (chain, address, encoded, observed, observed))
            if cursor.rowcount:
                inserted += 1
            else:
                existing_row = connection.execute("""
                    SELECT candidate_json,status
                    FROM token_project_enrichment_queue
                    WHERE chain_id=? AND token_address=?
                """, (chain, address)).fetchone()
                if existing_row is None:
                    continue
                try:
                    existing_candidate = json.loads(existing_row["candidate_json"])
                except (TypeError, json.JSONDecodeError):
                    existing_candidate = {}
                merged_candidate, materially_enriched = _merge_candidate_metadata(
                    existing_candidate, candidate,
                )
                merged_encoded = json.dumps(
                    merged_candidate, ensure_ascii=False, sort_keys=True,
                    allow_nan=False, default=_json_default,
                )
                if existing_row["status"] == "PENDING":
                    cursor = connection.execute("""
                        UPDATE token_project_enrichment_queue
                        SET candidate_json=?,last_seen_at=?
                        WHERE chain_id=? AND token_address=? AND status='PENDING'
                    """, (merged_encoded, observed, chain, address))
                    refreshed += cursor.rowcount
                elif existing_row["status"] == "ENRICHED" and materially_enriched:
                    cursor = connection.execute("""
                        UPDATE token_project_enrichment_queue
                        SET candidate_json=?,last_seen_at=?,discovered_at=?,
                            status='PENDING',claimed_at=NULL
                        WHERE chain_id=? AND token_address=? AND status='ENRICHED'
                    """, (merged_encoded, observed, observed, chain, address))
                    requeued += cursor.rowcount
        connection.commit()
        return {"inserted": inserted, "refreshed_pending": refreshed, "requeued_enriched": requeued, "skipped": skipped}
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def pending_token_candidate_count(database_path: str | Path) -> int:
    connection = _connect(database_path)
    try:
        _ensure_schema(connection)
        row = connection.execute(
            "SELECT COUNT(*) AS count FROM token_project_enrichment_queue WHERE status='PENDING'"
        ).fetchone()
        return int(row["count"])
    finally:
        connection.close()


def claim_token_candidate_batch(
    database_path: str | Path,
    *,
    limit: int = 20,
    now: str | None = None,
    stale_after_minutes: int = 90,
) -> dict:
    """Atomically claim the oldest pending batch; recover abandoned claims safely."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer from 1 to 100")
    if isinstance(stale_after_minutes, bool) or not isinstance(stale_after_minutes, int) or not 15 <= stale_after_minutes <= 240:
        raise ValueError("stale_after_minutes must be an integer from 15 to 240")
    timestamp = _timestamp(now)
    stale_before = (datetime.fromisoformat(timestamp) - timedelta(minutes=stale_after_minutes)).isoformat()
    connection = _connect(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        _ensure_schema(connection)
        connection.execute("""
            UPDATE token_project_enrichment_queue
            SET status='PENDING',claimed_at=NULL
            WHERE status='PROCESSING' AND claimed_at < ?
        """, (stale_before,))
        rows = connection.execute("""
            SELECT queue_id,chain_id,token_address,candidate_json,discovered_at,attempt_count
            FROM token_project_enrichment_queue
            WHERE status='PENDING'
            ORDER BY discovered_at ASC,queue_id ASC
            LIMIT ?
        """, (limit,)).fetchall()
        ids = [int(row["queue_id"]) for row in rows]
        if ids:
            placeholders = ",".join("?" for _ in ids)
            connection.execute(f"""
                UPDATE token_project_enrichment_queue
                SET status='PROCESSING',claimed_at=?,attempt_count=attempt_count+1
                WHERE queue_id IN ({placeholders}) AND status='PENDING'
            """, (timestamp, *ids))
        connection.commit()
        candidates = []
        for row in rows:
            candidate = json.loads(row["candidate_json"])
            candidate.setdefault("observed_at", row["discovered_at"])
            candidate["_enrichment_queue_id"] = int(row["queue_id"])
            candidates.append(candidate)
        return {
            "claimed_count": len(candidates),
            "queue_ids": ids,
            "candidates": candidates,
            "pending_remaining": pending_token_candidate_count(database_path),
        }
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def complete_token_candidate_batch(
    database_path: str | Path,
    queue_ids: list[int],
    *,
    result_by_identity: dict[str, dict] | None = None,
    enriched_at: str | None = None,
) -> dict:
    """Mark a claimed batch enriched and store per-project research summaries."""
    if not isinstance(queue_ids, list) or any(
        isinstance(item, bool) or not isinstance(item, int) or item < 1 for item in queue_ids
    ):
        raise ValueError("queue_ids must contain positive integer IDs")
    timestamp = _timestamp(enriched_at)
    result_by_identity = result_by_identity or {}
    updated = 0
    connection = _connect(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        _ensure_schema(connection)
        for queue_id in queue_ids:
            row = connection.execute("""
                SELECT chain_id,token_address,status
                FROM token_project_enrichment_queue WHERE queue_id=?
            """, (queue_id,)).fetchone()
            if row is None or row["status"] != "PROCESSING":
                raise ValueError(f"queue item {queue_id} is not currently claimed")
            key = f"{row['chain_id']}:{row['token_address']}"
            result = result_by_identity.get(key, {})
            encoded = json.dumps(result, ensure_ascii=False, sort_keys=True, allow_nan=False, default=_json_default)
            cursor = connection.execute("""
                UPDATE token_project_enrichment_queue
                SET status='ENRICHED',enriched_at=?,claimed_at=NULL,result_json=?
                WHERE queue_id=? AND status='PROCESSING'
            """, (timestamp, encoded, queue_id))
            updated += cursor.rowcount
        connection.commit()
        return {"enriched": updated, "qualification_usable": False, "outreach_sent": False}
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def release_token_candidate_batch(database_path: str | Path, queue_ids: list[int]) -> int:
    """Return claimed work to pending when enrichment/report generation fails."""
    if not isinstance(queue_ids, list) or any(
        isinstance(item, bool) or not isinstance(item, int) or item < 1 for item in queue_ids
    ):
        raise ValueError("queue_ids must contain positive integer IDs")
    if not queue_ids:
        return 0
    connection = _connect(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        _ensure_schema(connection)
        placeholders = ",".join("?" for _ in queue_ids)
        cursor = connection.execute(f"""
            UPDATE token_project_enrichment_queue
            SET status='PENDING',claimed_at=NULL
            WHERE status='PROCESSING' AND queue_id IN ({placeholders})
        """, tuple(queue_ids))
        connection.commit()
        return cursor.rowcount
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def token_enrichment_queue_status(database_path: str | Path) -> dict:
    connection = _connect(database_path)
    try:
        _ensure_schema(connection)
        rows = connection.execute("""
            SELECT status,COUNT(*) AS count
            FROM token_project_enrichment_queue GROUP BY status
        """).fetchall()
        counts = {row["status"]: int(row["count"]) for row in rows}
        return {
            "pending": counts.get("PENDING", 0),
            "processing": counts.get("PROCESSING", 0),
            "enriched": counts.get("ENRICHED", 0),
            "total": sum(counts.values()),
        }
    finally:
        connection.close()
