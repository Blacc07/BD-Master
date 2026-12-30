"""Review-only first-party research for newly discovered token projects.

This module records bounded official-site observations and literal service-interest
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


# Exact phrases are retained with source excerpts; matches are research prompts,
# not evidence of buying intent or a qualification decision.
_SERVICE_PHRASES = {
    "market_making_hft": (
        "market making", "market makers", "market maker", "order book", "trading infrastructure",
        "algorithmic trading", "high frequency trading", "hft",
    ),
    "cex_dex_liquidity": (
        "liquidity providers", "liquidity provider", "liquidity provision", "liquidity mining",
        "exchange listing", "centralized exchange", "decentralized exchange",
        "dex liquidity", "cex liquidity", "liquidity pool", "token launch",
    ),
    "crypto_payments": (
        "accept crypto", "accept cryptocurrency", "crypto payments", "crypto payment provider", "crypto payment providers", "stablecoin payment provider",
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


def extract_service_interest_signals(text: str, *, max_per_pipeline: int = 8) -> dict[str, list[dict]]:
    """Extract bounded literal phrase matches and short context from visible page text."""
    if not isinstance(text, str):
        raise ValueError("Page text must be a string")
    if isinstance(max_per_pipeline, bool) or not isinstance(max_per_pipeline, int) or not 1 <= max_per_pipeline <= 20:
        raise ValueError("max_per_pipeline must be between 1 and 20")
    normalized = re.sub(r"\s+", " ", text)
    lowered = normalized.casefold()
    found: dict[str, list[dict]] = {}
    for pipeline, phrases in _SERVICE_PHRASES.items():
        matches = []
        for phrase in phrases:
            pattern = re.compile(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", re.IGNORECASE)
            for match in pattern.finditer(lowered):
                start, end = match.span()
                excerpt = normalized[max(0, start - 110):min(len(normalized), end + 110)].strip()
                matches.append({"phrase": phrase, "excerpt": excerpt[:260]})
                if len(matches) >= max_per_pipeline:
                    break
            if len(matches) >= max_per_pipeline:
                break
        if matches:
            found[pipeline] = matches
    return found


# Intent language is deliberately separate from capability language. A project
# saying it provides liquidity is not a prospect needing liquidity services.
_DEMAND_PATTERNS = {
    "market_making_hft": (
        r"\b(?:seeking|looking for|need|needs|require|requires|searching for)\b.{0,100}\b(?:market[- ]making partner|market makers?|liquidity providers?|trading partner)\b",
        r"\b(?:market makers?|market[- ]making partner|liquidity providers?)\b.{0,80}\b(?:wanted|needed|sought)\b",
    ),
    "cex_dex_liquidity": (
        r"\b(?:seeking|looking for|need|needs|require|requires|searching for)\b.{0,100}\b(?:liquidity providers?|liquidity partner|exchange liquidity|market makers?)\b",
        r"\b(?:liquidity providers?|liquidity partner)\b.{0,80}\b(?:wanted|needed|sought)\b",
    ),
    "crypto_payments": (
        r"\b(?:seeking|looking for|need|needs|require|requires|searching for)\b.{0,100}\b(?:crypto payment provider|stablecoin payment provider|payment gateway|payment processor|crypto checkout integration)\b",
        r"\b(?:integrate|integration with|partner with|connect to)\b.{0,80}\b(?:crypto payment|stablecoin payment|payment gateway|payment processor)\b",
    ),
}
_PARTNERSHIP_PATTERNS = {
    "market_making_hft": (r"\b(?:market[- ]making|market makers?|liquidity providers?)\b.{0,70}\b(?:partnership|partner|RFP|request for proposal)\b",),
    "cex_dex_liquidity": (r"\b(?:liquidity|exchange)\b.{0,70}\b(?:partner|partnership|provider|RFP|request for proposal)\b",),
    "crypto_payments": (r"\b(?:crypto|stablecoin) payments?\b.{0,70}\b(?:partner|partnership|provider|integration)\b", r"\b(?:partnership|partner with|partnering with)\b.{0,70}\b(?:crypto|stablecoin) payments?\b"),
}
_NEGATION_PATTERN = re.compile(
    r"\b(?:not|never|no longer|without|do not|don't|does not|doesn't|cannot|can't)\b.{0,70}$",
    re.IGNORECASE,
)


def analyze_commercial_intent(text: str, *, max_evidence_per_pipeline: int = 8) -> dict:
    """Classify first-party language without treating capability as buying intent.

    The returned tier is a research prioritization hint only. It is never
    qualification evidence, a company score, or proof of an active procurement.
    """
    if not isinstance(text, str):
        raise ValueError("Page text must be a string")
    if isinstance(max_evidence_per_pipeline, bool) or not isinstance(max_evidence_per_pipeline, int) or not 1 <= max_evidence_per_pipeline <= 20:
        raise ValueError("max_evidence_per_pipeline must be between 1 and 20")
    sentences = [re.sub(r"\s+", " ", part).strip() for part in re.split(r"(?<=[.!?])\s+|[\r\n]+", text)]
    result = {}
    for pipeline in _SERVICE_PHRASES:
        entries = []
        for sentence in sentences:
            if not sentence or len(sentence) > 3000:
                continue
            lowered = sentence.casefold()
            category = None
            matched = None
            for pattern in _DEMAND_PATTERNS[pipeline]:
                match = re.search(pattern, lowered, re.IGNORECASE)
                if match:
                    category, matched = "explicit_demand_language", match.group(0)
                    break
            if category is None:
                for pattern in _PARTNERSHIP_PATTERNS[pipeline]:
                    match = re.search(pattern, lowered, re.IGNORECASE)
                    if match:
                        category, matched = "partnership_or_integration_language", match.group(0)
                        break
            if category is None:
                for phrase in _SERVICE_PHRASES[pipeline]:
                    match = re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", lowered)
                    if match:
                        category, matched = "capability_or_topic_mention", phrase
                        break
            if category is None:
                continue
            prefix = lowered[:lowered.find(matched.casefold())].strip()
            if _NEGATION_PATTERN.search(prefix):
                category = "negated_or_unavailable"
            # Hiring is not demand for an outsourced BD service.
            if re.search(r"\b(?:hiring|careers|job opening|join our team|we are recruiting)\b", lowered):
                category = "employment_signal_not_service_demand"
            weight = {
                "explicit_demand_language": 3,
                "partnership_or_integration_language": 2,
                "capability_or_topic_mention": 0,
                "negated_or_unavailable": 0,
                "employment_signal_not_service_demand": 0,
            }[category]
            entries.append({
                "category": category,
                "matched_text": matched[:160],
                "excerpt": sentence[:360],
                "research_weight": weight,
                "qualification_usable": False,
            })
            if len(entries) >= max_evidence_per_pipeline:
                break
        if entries:
            demand_count = sum(1 for item in entries if item["category"] == "explicit_demand_language")
            partner_count = sum(1 for item in entries if item["category"] == "partnership_or_integration_language")
            if demand_count:
                tier = "EXPLICIT_DEMAND_LANGUAGE"
            elif partner_count:
                tier = "PARTNERSHIP_OR_INTEGRATION_LANGUAGE"
            else:
                tier = "CAPABILITY_OR_TOPIC_ONLY"
            result[pipeline] = {
                "tier": tier,
                "explicit_demand_count": demand_count,
                "partnership_or_integration_count": partner_count,
                "evidence": entries,
                "research_only": True,
                "qualification_usable": False,
            }
    return result


def research_token_candidate(
    database_path: str | Path,
    candidate_id: int,
    *,
    persist: bool = False,
    actor: str = "token_candidate_research",
) -> dict:
    """Inspect one candidate's HTTPS project homepage and retain unqualified observations."""
    if isinstance(candidate_id, bool) or not isinstance(candidate_id, int) or candidate_id < 1:
        raise ValueError("candidate_id must be a positive integer")
    if not isinstance(actor, str) or not actor.strip():
        raise ValueError("actor must be a non-empty string")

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
        if candidate["review_status"] != "IN_REVIEW":
            raise ValueError("Token candidate must be IN_REVIEW before first-party research")
        if candidate["qualification_usable"] != 0:
            raise ValueError("Token discovery records must remain non-qualifying")
        website, domain = _official_url(candidate["project_url"])
        # inspect_first_party_page pins DNS to public IPs, bounds response size/time,
        # blocks credentials/private addresses and restricts redirects to same-site.
        page = inspect_first_party_page(website, website, purpose="company")
        identity_candidates = extract_organization_identity_candidates(page, domain)
        service_signals = extract_service_interest_signals(page.get("text", ""))
        commercial_intent = analyze_commercial_intent(page.get("text", ""))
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
            "service_interest_signals": service_signals,
            "commercial_intent": commercial_intent,
            "review_status": "UNREVIEWED",
            "qualification_usable": False,
            "qualification_effect": "NONE",
            "limitations": [
                "A token listing or project website does not establish the legal operating company.",
                "JSON-LD identity fields are first-party assertions, not independent verification.",
                "Literal service phrases are research leads, not proof of buying intent or service need.",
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
                        "service_interest_pipeline_count": len(service_signals),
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
