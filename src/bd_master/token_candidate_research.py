"""Review-only first-party research for newly discovered token projects.

This module records bounded official-site observations and literal service-activity
phrases. It never creates companies, qualification evidence, decisions, or outreach.
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from bd_master.new_company_research import extract_organization_identity_candidates
from bd_master.research.first_party import inspect_first_party_page


_EXTERNAL_PROVIDER_REQUEST_CONTEXT = re.compile(
    r"\b(?:seeking|looking for|evaluating|selecting|procuring|requesting|"
    r"inviting proposals from)\b(?:\W+\w+){0,8}\W*$", re.IGNORECASE,
)

# Exact phrases are retained with source excerpts; matches are research prompts,
# not evidence of service need or a qualification decision.
_SERVICE_ACTIVITY_PHRASES = {
    "market_making_hft": (
        "market making", "market maker", "order book", "trading infrastructure",
        "algorithmic trading", "high frequency trading", "hft",
    ),
    "cex_dex_liquidity": (
        "liquidity provider", "liquidity provision", "liquidity mining",
        "exchange listing", "centralized exchange", "decentralized exchange",
        "dex liquidity", "cex liquidity", "liquidity pool", "token launch",
    ),
    "crypto_payments": (
        "accept crypto", "accept cryptocurrency", "crypto payments",
        "stablecoin payments", "merchant payments", "crypto checkout",
        "payment gateway", "payment integration", "pay with crypto",
    ),
}


def _official_url(value: str | None) -> tuple[str, str]:
    if not isinstance(value, str) or not value.strip() or len(value) > 2048:
        raise ValueError("Token candidate has no usable project website")
    parsed = urlparse(value.strip())
    try:
        valid_port = parsed.port in (None, 443)
    except ValueError:
        valid_port = False
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or not valid_port):
        raise ValueError("Project website must be a credential-free HTTPS URL on port 443")
    host = parsed.hostname.lower().removeprefix("www.").rstrip(".")
    if not host or "." not in host:
        raise ValueError("Project website must use a fully qualified domain")
    return value.strip(), host


def extract_service_activity_signals(text: str, *, max_per_pipeline: int = 8) -> dict[str, list[dict]]:
    """Extract bounded literal phrase matches and short context from visible page text."""
    if not isinstance(text, str):
        raise ValueError("Page text must be a string")
    if isinstance(max_per_pipeline, bool) or not isinstance(max_per_pipeline, int) or not 1 <= max_per_pipeline <= 20:
        raise ValueError("max_per_pipeline must be between 1 and 20")
    normalized = re.sub(r"\s+", " ", text)
    lowered = normalized.casefold()
    found: dict[str, list[dict]] = {}
    for pipeline, phrases in _SERVICE_ACTIVITY_PHRASES.items():
        matches = []
        for phrase in phrases:
            pattern = re.compile(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", re.IGNORECASE)
            for match in pattern.finditer(lowered):
                start, end = match.span()
                prefix = normalized[max(0, start - 140):start]
                if _EXTERNAL_PROVIDER_REQUEST_CONTEXT.search(prefix):
                    continue
                excerpt = normalized[max(0, start - 110):min(len(normalized), end + 110)].strip()
                matches.append({
                    "phrase": phrase,
                    "excerpt": excerpt[:260],
                    "context_type": "FIRST_PARTY_ACTIVITY_CANDIDATE",
                })
                if len(matches) >= max_per_pipeline:
                    break
            if len(matches) >= max_per_pipeline:
                break
        if matches:
            found[pipeline] = matches
    return found


# Backwards-compatible import alias; new records use service_activity_signals.
extract_service_interest_signals = extract_service_activity_signals


def research_token_candidate(
    database_path: str | Path,
    candidate_id: int,
    *,
    persist: bool = False,
    actor: str = "token_candidate_research",
    autonomous: bool = False,
) -> dict:
    """Inspect one candidate's HTTPS project homepage and retain unqualified observations."""
    if isinstance(candidate_id, bool) or not isinstance(candidate_id, int) or candidate_id < 1:
        raise ValueError("candidate_id must be a positive integer")
    if not isinstance(actor, str) or not actor.strip():
        raise ValueError("actor must be a non-empty string")
    if not isinstance(autonomous, bool):
        raise ValueError("autonomous must be a boolean")
    if autonomous:
        from bd_master.qualification.automated_analyst import authenticate_automated_analyst
        authenticate_automated_analyst()

    connection = sqlite3.connect(str(database_path))
    connection.row_factory = sqlite3.Row
    try:
        candidate = connection.execute("""
            SELECT token_candidate_id,chain_id,token_address,token_name,token_symbol,
                   project_url,review_status,qualification_usable
            FROM token_discovery_candidates WHERE token_candidate_id=?
        """, (candidate_id,)).fetchone()
        if candidate is None:
            raise KeyError(f"Unknown token candidate: {candidate_id}")
        allowed_states = {"IN_REVIEW", "UNREVIEWED"} if autonomous else {"IN_REVIEW"}
        if candidate["review_status"] not in allowed_states:
            raise ValueError("Token candidate must be IN_REVIEW, or UNREVIEWED in authenticated autonomous mode")
        if candidate["qualification_usable"] != 0:
            raise ValueError("Token discovery records must remain non-qualifying")
        website, domain = _official_url(candidate["project_url"])
        # inspect_first_party_page pins DNS to public IPs, bounds response size/time,
        # blocks credentials/private addresses and restricts redirects to same-site.
        page = inspect_first_party_page(website, website, purpose="company")
        identity_candidates = extract_organization_identity_candidates(page, domain)
        service_signals = extract_service_activity_signals(page.get("text", ""))
        observation = {
            "token_candidate_id": candidate_id,
            "chain_id": candidate["chain_id"],
            "token_address": candidate["token_address"],
            "token_name": candidate["token_name"],
            "token_symbol": candidate["token_symbol"],
            "official_website": website,
            "source_url": page["source_url"],
            "page_title": page.get("page_title", ""),
            "retrieved_at": page["retrieved_at"],
            "identity_candidates": identity_candidates,
            "service_activity_signals": service_signals,
            "review_status": "UNREVIEWED",
            "research_mode": "AUTHENTICATED_AUTONOMOUS" if autonomous else "REVIEWER_QUEUED",
            "qualification_usable": False,
            "qualification_effect": "NONE",
            "limitations": [
                "A token listing or project website does not establish the legal operating company.",
                "JSON-LD identity fields are first-party assertions, not independent verification.",
                "Literal activity phrases are research leads, not proof of service fit or a persistent market weakness.",
                "No token, website statement or extracted phrase is qualification evidence.",
            ],
        }
        inserted = False
        if persist:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS token_candidate_project_observations (
                    observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    token_candidate_id INTEGER NOT NULL UNIQUE
                        REFERENCES token_discovery_candidates(token_candidate_id),
                    official_website TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    page_title TEXT NOT NULL,
                    retrieved_at TEXT NOT NULL,
                    observation_json TEXT NOT NULL,
                    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED'
                        CHECK(review_status='UNREVIEWED'),
                    qualification_usable INTEGER NOT NULL DEFAULT 0
                        CHECK(qualification_usable=0),
                    created_at TEXT NOT NULL
                );
            """)
            now = datetime.now(timezone.utc).isoformat()
            with connection:
                cursor = connection.execute("""
                    INSERT INTO token_candidate_project_observations(
                        token_candidate_id,official_website,source_url,page_title,
                        retrieved_at,observation_json,review_status,qualification_usable,created_at
                    ) VALUES(?,?,?,?,?,?,'UNREVIEWED',0,?)
                    ON CONFLICT(token_candidate_id) DO UPDATE SET
                        official_website=excluded.official_website,
                        source_url=excluded.source_url,
                        page_title=excluded.page_title,
                        retrieved_at=excluded.retrieved_at,
                        observation_json=excluded.observation_json,
                        review_status='UNREVIEWED',
                        qualification_usable=0,
                        created_at=excluded.created_at
                """, (candidate_id, website, page["source_url"], page.get("page_title", ""),
                      page["retrieved_at"], json.dumps(observation, sort_keys=True), now))
                inserted = cursor.rowcount > 0
                connection.execute("""
                    INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                    VALUES(?,?,?,?,?)
                """, (
                    str(candidate_id), "token_candidate_first_party_research_saved",
                    actor.strip()[:120],
                    json.dumps({
                        "token_candidate_id": candidate_id,
                        "source_url": page["source_url"],
                        "identity_candidates": len(identity_candidates),
                        "service_activity_pipeline_count": len(service_signals),
                        "qualification_effect": "NONE",
                    }, sort_keys=True), now,
                ))
        return {
            **observation,
            "persisted": persist,
            "saved_or_refreshed": inserted,
            "companies_created": 0,
            "qualification_decisions_created": 0,
            "outreach_sent": False,
        }
    finally:
        connection.close()


def list_token_candidate_project_observations(
    database_path: str | Path, limit: int = 100,
) -> list[dict]:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000")
    connection = sqlite3.connect(str(database_path))
    connection.row_factory = sqlite3.Row
    try:
        try:
            rows = connection.execute("""
                SELECT observation_id,token_candidate_id,official_website,source_url,
                       page_title,retrieved_at,observation_json,review_status,qualification_usable
                FROM token_candidate_project_observations
                ORDER BY retrieved_at DESC,observation_id DESC LIMIT ?
            """, (limit,)).fetchall()
        except sqlite3.OperationalError:
            return []
        result = []
        for row in rows:
            item = dict(row)
            item["observation"] = json.loads(item.pop("observation_json"))
            result.append(item)
        return result
    finally:
        connection.close()
