"""Safely inspect an unregistered-company domain candidate's public homepage.

Homepage content is an unreviewed observation only. This module never creates
companies, changes signal ownership, adds qualification evidence, or submits leads.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from urllib.parse import urlparse

from bd_master.research.first_party import inspect_first_party_page


def research_candidate(database_path: str, candidate_id: int, *, persist: bool = False,
                      actor: str = "new_company_research") -> dict:
    if isinstance(candidate_id, bool) or not isinstance(candidate_id, int) or candidate_id < 1:
        raise ValueError("candidate_id must be a positive integer")
    if not isinstance(actor, str) or not actor.strip():
        raise ValueError("An actor label is required")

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
        "warnings": [
            "A reachable homepage does not prove that the article's domain mention identifies the company.",
            "The page title and text are unreviewed observations, not verified company identity or qualification evidence.",
        ],
    }
    inserted = False
    if persist:
        now = datetime.now(timezone.utc).isoformat()
        with connection:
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
            cursor = connection.execute("""
                INSERT OR IGNORE INTO new_company_domain_observations(
                    candidate_id,source_url,page_title,retrieved_at,observation_json,
                    review_status,qualification_usable,created_at
                ) VALUES(?,?,?,?,?,'UNREVIEWED',0,?)
            """, (candidate_id, page["source_url"], page["page_title"],
                  page["retrieved_at"], json.dumps(observation, sort_keys=True), now))
            inserted = bool(cursor.rowcount)
            if inserted:
                connection.execute("""
                    INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                    VALUES(?,?,?,?,?)
                """, (
                    candidate["signal_id"], "new_company_homepage_observation_saved", actor,
                    json.dumps({
                        "candidate_id": candidate_id,
                        "candidate_domain": domain,
                        "source_url": page["source_url"],
                        "qualification_usable": False,
                    }, sort_keys=True), now,
                ))
    connection.close()
    return {
        **observation,
        "persisted": persist,
        "newly_persisted": inserted,
        "qualification_effect": "NONE",
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Inspect one unregistered-company domain candidate")
    parser.add_argument("candidate_id", type=int)
    parser.add_argument("--db", default="bd_master.sqlite3")
    parser.add_argument("--persist", action="store_true", help="Save the fetched page as an unreviewed observation")
    parser.add_argument("--actor", default="new_company_research")
    args = parser.parse_args(argv)
    print(json.dumps(research_candidate(
        args.db, args.candidate_id, persist=args.persist, actor=args.actor,
    ), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
