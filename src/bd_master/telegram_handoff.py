"""Human handoff of persisted service prospects to a Telegram group.

This module sends one concise, review-only message per opportunity. It never
contacts prospects. Successful Telegram deliveries are recorded in SQLite so
subsequent discovery runs do not resend the same opportunity.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


MAX_MESSAGE_LENGTH = 3500


def _clean(value: object, limit: int = 700) -> str:
    text = str(value or "").replace("\x00", "").strip()
    return text[:limit]


def format_lead(row: dict[str, str]) -> str:
    """Render a source-attributed prospect as a human-review Telegram message."""
    company = _clean(row.get("company_name"), 180) or "Unnamed company"
    opportunity_id = _clean(row.get("opportunity_id"), 160)
    if not opportunity_id:
        raise ValueError("Every Telegram handoff row must have an opportunity_id")
    fields = [
        "BD MASTER — HUMAN REVIEW REQUIRED",
        f"Company: {company}",
        f"Website: {_clean(row.get('website'), 300) or 'Not found'}",
        f"Country: {_clean(row.get('country'), 100) or 'Not found'}",
        f"Service: {_clean(row.get('service_name'), 160) or _clean(row.get('service_id'), 100) or 'Unspecified'}",
        f"Opportunity: {_clean(row.get('opportunity_type'), 100) or 'Unspecified'}",
        f"Status: {_clean(row.get('status'), 140) or 'Unreviewed'}",
        f"Pipeline: {_clean(row.get('pipeline'), 80) or 'Not specified'}",
        f"Opportunity score: {_clean(row.get('opportunity_score'), 40) or 'Not scored'}",
        f"Service fit: {_clean(row.get('service_fit_score'), 40) or 'Not scored'}",
        f"Evidence confidence: {_clean(row.get('evidence_confidence'), 40) or 'Not scored'}",
        f"Reviewed evidence count: {_clean(row.get('reviewed_evidence_count'), 20) or '0'}",
        f"Decision-makers: {_clean(row.get('decision_maker_count'), 20) or '0'}",
        f"Unreviewed decision-maker candidates: {_clean(row.get('decision_maker_candidate_count'), 20) or '0'}",
        f"Next step: {_clean(row.get('next_action'), 350) or 'Human review of evidence and contact details'}",
        f"Contact research: {_clean(row.get('contact_research_status'), 120) or 'Not available'} — {_clean(row.get('contact_research_next_step'), 220)}",
        f"Opportunity ID: {opportunity_id}",
        "Outreach authorized: NO — human review and approval required.",
    ]
    recommendation = _clean(row.get("service_recommendation_json"), 900)
    if recommendation:
        fields.extend(["Service rationale (structured):", recommendation])
    approved_contacts = _clean(row.get("decision_makers_json"), 900)
    if approved_contacts and approved_contacts not in ("[]", "null"):
        fields.extend(["Reviewed public decision-maker contacts:", approved_contacts])
    candidates = _clean(row.get("decision_maker_candidates_json"), 700)
    if candidates and candidates not in ("[]", "null"):
        fields.extend(["Unreviewed public decision-maker candidates:", candidates])
    score_breakdown = _clean(row.get("score_breakdown_json"), 650)
    if score_breakdown and score_breakdown not in ("{}", "null"):
        fields.extend(["Score breakdown:", score_breakdown])
    message = "\n".join(fields)
    return message[:MAX_MESSAGE_LENGTH]


def _ensure_delivery_table(connection: sqlite3.Connection) -> None:
    connection.execute("""
        CREATE TABLE IF NOT EXISTS telegram_delivery_log (
            opportunity_id TEXT PRIMARY KEY,
            delivered_at TEXT NOT NULL,
            destination_fingerprint TEXT NOT NULL
        )
    """)
    connection.commit()


def _telegram_send(token: str, chat_id: str, message: str, timeout: int = 20) -> None:
    payload = json.dumps({
        "chat_id": chat_id,
        "text": message,
        "disable_web_page_preview": True,
    }).encode("utf-8")
    request = Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read(65536).decode("utf-8"))
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError("Telegram delivery failed; credentials and response are not logged") from exc
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise RuntimeError("Telegram rejected a lead message; response details were suppressed")


def deliver_csv(
    csv_path: str | Path,
    database_path: str | Path,
    *,
    token: str,
    chat_id: str,
    sender=_telegram_send,
    pause_seconds: float = 1.0,
) -> dict:
    """Send each not-yet-delivered CSV opportunity, recording each success."""
    if not token.strip() or not chat_id.strip():
        raise ValueError("Telegram bot token and group chat ID are required")
    destination_fingerprint = __import__("hashlib").sha256(chat_id.encode()).hexdigest()
    sent = 0
    skipped = 0
    with sqlite3.connect(str(database_path), timeout=30) as connection:
        _ensure_delivery_table(connection)
        with Path(csv_path).open("r", newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames or "opportunity_id" not in reader.fieldnames:
                raise ValueError("Prospect CSV must include opportunity_id")
            for row in reader:
                opportunity_id = _clean(row.get("opportunity_id"), 160)
                if not opportunity_id:
                    raise ValueError("Prospect CSV contains a row without opportunity_id")
                existing = connection.execute(
                    "SELECT destination_fingerprint FROM telegram_delivery_log WHERE opportunity_id=?",
                    (opportunity_id,),
                ).fetchone()
                if existing and existing[0] == destination_fingerprint:
                    skipped += 1
                    continue
                sender(token, chat_id, format_lead(row))
                connection.execute(
                    """INSERT INTO telegram_delivery_log(opportunity_id,delivered_at,destination_fingerprint)
                       VALUES(?,datetime('now'),?)
                       ON CONFLICT(opportunity_id) DO UPDATE SET
                         delivered_at=excluded.delivered_at,
                         destination_fingerprint=excluded.destination_fingerprint""",
                    (opportunity_id, destination_fingerprint),
                )
                connection.commit()
                sent += 1
                if pause_seconds:
                    time.sleep(pause_seconds)
    return {"sent": sent, "skipped": skipped}


def main() -> int:
    parser = argparse.ArgumentParser(description="Send saved BD Master leads to a human-operated Telegram group")
    parser.add_argument("--csv", required=True, help="Service-prospects CSV generated by BD Master")
    parser.add_argument("--db", required=True, help="Persistent BD Master SQLite database")
    args = parser.parse_args()
    token = os.environ.get("BD_MASTER_TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("BD_MASTER_TELEGRAM_CHAT_ID", "")
    result = deliver_csv(args.csv, args.db, token=token, chat_id=chat_id)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
