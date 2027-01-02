"""Discover company-domain leads from RSS mentions and free web-search results.

Domains are review-only candidates; first-party research is required to assess identity.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

_DOMAIN_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}(?![A-Za-z0-9_-])"
)
_RSS_REFERENCE_MARKER = "Referenced publisher links:"
_RSS_REFERENCE_URL_RE = re.compile(r"https://[^\s<>\"']+", re.IGNORECASE)


def _rss_reference_domains(summary: str) -> list[tuple[str, str]]:
    """Extract only explicit HTTPS URLs in the RSS parser's reference section.

    These are untrusted discovery clues: URLs are parsed locally and never fetched.
    """
    if not isinstance(summary, str) or _RSS_REFERENCE_MARKER not in summary:
        return []
    reference_text = summary.split(_RSS_REFERENCE_MARKER, 1)[1]
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for match in _RSS_REFERENCE_URL_RE.finditer(reference_text):
        reference_url = match.group(0).rstrip(".,;:)]}")
        if len(reference_url) > 2048:
            continue
        parsed = urlparse(reference_url)
        try:
            standard_port = parsed.port in (None, 443)
        except ValueError:
            standard_port = False
        if (parsed.scheme.lower() != "https" or not parsed.hostname
                or parsed.username or parsed.password or not standard_port):
            continue
        domain = _normalise_domain(parsed.hostname)
        if not domain or domain in seen:
            continue
        seen.add(domain)
        found.append((domain, reference_url))
    return found


_IGNORED_SUFFIXES = {
    "png", "jpg", "jpeg", "gif", "svg", "webp", "pdf", "xml", "json",
    "html", "htm", "css", "js", "zip", "gov", "edu",
}


def _normalise_domain(value: str) -> str | None:
    value = value.strip().strip(".,;:()[]{}<>").lower().rstrip(".")
    if value.startswith("www."):
        value = value[4:]
    if not value or "." not in value:
        return None
    try:
        ascii_domain = value.encode("idna").decode("ascii")
    except UnicodeError:
        return None
    labels = ascii_domain.split(".")
    if len(labels) < 2 or labels[-1] in _IGNORED_SUFFIXES:
        return None
    if any(not label or len(label) > 63 or label.startswith("-") or label.endswith("-")
           or not re.fullmatch(r"[a-z0-9-]+", label) for label in labels):
        return None
    if len(ascii_domain) > 253:
        return None
    try:
        ipaddress.ip_address(ascii_domain)
        return None
    except ValueError:
        return ascii_domain


def _is_same_or_subdomain(domain: str, parent: str) -> bool:
    return domain == parent or domain.endswith("." + parent)


def extract_domain_candidates(text: str, *, excluded_domains: set[str] | None = None) -> list[dict]:
    """Return distinct explicit DNS names, excluding publisher and known-company domains."""
    excluded = {
        normal for item in (excluded_domains or set())
        if (normal := _normalise_domain(item))
    }
    found: dict[str, dict] = {}
    for match in _DOMAIN_RE.finditer(text or ""):
        raw = match.group(0)
        domain = _normalise_domain(raw)
        if not domain or any(_is_same_or_subdomain(domain, item) for item in excluded):
            continue
        found.setdefault(domain, {
            "candidate_domain": domain,
            "matched_text": raw,
            "match_method": "EXPLICIT_DOMAIN_TEXT_MENTION",
            "status": "DOMAIN_MENTION_CANDIDATE",
            "review_status": "UNREVIEWED",
            "qualification_usable": False,
        })
    return list(found.values())


def scan_web_search(database_path: str | Path, *, pipeline: str | None = None,
                    persist: bool = False, max_queries: int = 6,
                    max_results_per_query: int = 10, provider=None,
                    actor: str = "new_company_web_discovery") -> dict:
    """Turn free web-search result domains into bounded, non-qualifying company research candidates.

    A search-result host is only a domain lead, never proof that the named business
    owns it. First-party homepage/JSON-LD research remains a separate step.
    """
    from bd_master.database.repository import SQLiteRepository
    from bd_master.discovery.web_search import discover_web_signals
    from bd_master.models import Pipeline
    from bd_master.research.buying_intent import classify_discovery_signal

    if not isinstance(actor, str) or not actor.strip():
        raise ValueError("An actor label is required")
    selected_pipeline = Pipeline(pipeline) if pipeline else None
    report = discover_web_signals(
        pipeline=selected_pipeline, max_queries=max_queries,
        max_results_per_query=max_results_per_query, provider=provider,
    )
    registered = set()
    connection = sqlite3.connect(str(database_path))
    connection.row_factory = sqlite3.Row
    for row in connection.execute("SELECT website FROM companies").fetchall():
        host = urlparse(row["website"]).hostname
        normal = _normalise_domain(host or "")
        if normal:
            registered.add(normal)
    excluded_hosts = {
        "duckduckgo.com", "google.com", "google.co.uk", "bing.com",
        "youtube.com", "linkedin.com", "facebook.com", "instagram.com",
        "x.com", "twitter.com", "t.me", "telegram.me", "reddit.com", "medium.com", "substack.com",
        "cointelegraph.com", "coindesk.com", "theblock.co", "decrypt.co",
        "cryptoslate.com", "finextra.com", "techcrunch.com", "bloomberg.com",
        "reuters.com", "forbes.com", "businesswire.com", "globenewswire.com",
    }
    candidates = []
    buying_intent_signals = []
    seen = set()
    for signal in report.signals:
        intent = classify_discovery_signal(signal)
        pipeline_value = getattr(signal.pipeline, "value", signal.pipeline)
        intent.update({
            "signal_id": signal.signal_id,
            "search_provider": getattr(signal, "source_name", None) or "PUBLIC_WEB_SEARCH",
            "publisher": getattr(signal, "publisher", None),
            "pipeline": pipeline_value,
            "canonical_project_id": None,
            "company_attribution_status": "UNVERIFIED",
            "verification_state": "UNREVIEWED",
            "qualification_effect": "NONE",
        })
        buying_intent_signals.append(intent)
        parsed = urlparse(signal.article_url)
        article_host = _normalise_domain(parsed.hostname or "")
        discovered: list[tuple[str, str]] = []
        if article_host:
            discovered.append((article_host, f"Explicit HTTPS search-result URL host: {article_host}"))
        # Google News RSS can retain official/project URLs in a clearly delimited
        # metadata section. Do not scan arbitrary snippets for domains: only use
        # the explicit marker emitted by the RSS parser.
        discovered.extend(
            (domain, f"Explicit HTTPS RSS publisher reference URL: {reference_url}")
            for domain, reference_url in _rss_reference_domains(signal.summary)
        )
        for host, matched_text in discovered:
            if host in excluded_hosts or any(_is_same_or_subdomain(host, item) for item in excluded_hosts):
                continue
            if any(_is_same_or_subdomain(host, item) for item in registered):
                continue
            if (host, signal.pipeline.value) in seen:
                continue
            seen.add((host, signal.pipeline.value))
            candidates.append({
                "candidate_domain": host, "signal_id": signal.signal_id,
                "pipeline": signal.pipeline.value, "source_url": signal.article_url,
                "matched_text": matched_text,
                "match_method": "EXPLICIT_DOMAIN_TEXT_MENTION",
                "status": "DOMAIN_MENTION_CANDIDATE",
                "review_status": "UNREVIEWED", "qualification_usable": False,
                "search_result_title": signal.title,
            })
    inserted_signals = 0
    inserted_candidates = 0
    signal_ids = [signal.signal_id for signal in report.signals]
    if persist and signal_ids:
        placeholders = ",".join("?" for _ in signal_ids)
        existing_signal_ids = {
            row[0] for row in connection.execute(
                f"SELECT signal_id FROM discovery_signals WHERE signal_id IN ({placeholders})",
                tuple(signal_ids),
            ).fetchall()
        }
        new_signal_ids = set(signal_ids) - existing_signal_ids
        inserted_signals = SQLiteRepository(str(database_path)).save_signals(
            report.signals, actor="duckduckgo_company_domain_discovery",
        )
    else:
        new_signal_ids = set(signal_ids)

    if persist:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS new_company_candidates (
                candidate_id INTEGER PRIMARY KEY AUTOINCREMENT,
                signal_id TEXT NOT NULL REFERENCES discovery_signals(signal_id),
                pipeline TEXT NOT NULL, source_url TEXT NOT NULL,
                candidate_domain TEXT NOT NULL, matched_text TEXT NOT NULL,
                match_method TEXT NOT NULL CHECK(match_method='EXPLICIT_DOMAIN_TEXT_MENTION'),
                status TEXT NOT NULL CHECK(status='DOMAIN_MENTION_CANDIDATE'),
                review_status TEXT NOT NULL DEFAULT 'UNREVIEWED' CHECK(review_status='UNREVIEWED'),
                qualification_usable INTEGER NOT NULL DEFAULT 0 CHECK(qualification_usable=0),
                created_at TEXT NOT NULL, UNIQUE(signal_id,candidate_domain)
            );
            CREATE INDEX IF NOT EXISTS idx_new_company_candidates_domain
            ON new_company_candidates(candidate_domain,pipeline,candidate_id);
        """)
        now = datetime.now(timezone.utc).isoformat()
        with connection:
            for item in candidates:
                cursor = connection.execute("""
                    INSERT OR IGNORE INTO new_company_candidates(
                        signal_id,pipeline,source_url,candidate_domain,matched_text,
                        match_method,status,review_status,qualification_usable,created_at
                    ) VALUES(?,?,?,?,?,'EXPLICIT_DOMAIN_TEXT_MENTION',
                             'DOMAIN_MENTION_CANDIDATE','UNREVIEWED',0,?)
                """, (item["signal_id"], item["pipeline"], item["source_url"],
                      item["candidate_domain"], item["matched_text"], now))
                if cursor.rowcount:
                    inserted_candidates += 1
                    if persist:
                        connection.execute("""
                            INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                            VALUES(?,?,?,?,?)
                        """, (item["signal_id"], "new_company_search_domain_candidate_saved", actor,
                              json.dumps({"candidate_domain": item["candidate_domain"],
                                          "source_url": item["source_url"],
                                          "pipeline": item["pipeline"],
                                          "qualification_usable": False}, sort_keys=True), now))

    connection.close()
    return {
        "run_mode": "PERSIST" if persist else "DRY_RUN",
        "query_count": report.query_count, "signal_count": len(report.signals),
        "new_signals_persisted": inserted_signals,
        "candidate_count": len(candidates), "new_candidates_persisted": inserted_candidates,
        "buying_intent_signal_count": sum(
            item.get("classification") not in (None, "NO_DEMONSTRATED_NEED")
            for item in buying_intent_signals
        ),
        "buying_intent_signals": buying_intent_signals,
        "new_buying_intent_signal_count": sum(
            item.get("classification") not in (None, "NO_DEMONSTRATED_NEED")
            and item.get("signal_id") in new_signal_ids
            for item in buying_intent_signals
        ),
        "new_buying_intent_signals": [
            item for item in buying_intent_signals
            if item.get("signal_id") in new_signal_ids
            and item.get("classification") not in (None, "NO_DEMONSTRATED_NEED")
        ],
        "source_status": report.source_status, "candidates": candidates,
        "safety": {
            "company_records_created": 0, "first_party_pages_fetched": 0,
            "qualification_decisions_created": 0, "qualification_usable": False,
            "purchase_intent_confirmed": False, "outreach_sent": False,
        },
    }


def scan_database(database_path: str | Path, *, pipeline: str | None = None,
                  persist: bool = False, actor: str = "new_company_discovery") -> dict:
    """Scan stored unlinked HTTPS RSS articles for explicit, unregistered domain mentions."""
    if not isinstance(actor, str) or not actor.strip():
        raise ValueError("An actor label is required")
    connection = sqlite3.connect(str(database_path))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    companies = connection.execute("SELECT website FROM companies").fetchall()
    registered = set()
    for row in companies:
        host = urlparse(row["website"]).hostname
        if host:
            normalized = _normalise_domain(host)
            if normalized:
                registered.add(normalized)
    query = "SELECT signal_id,pipeline,article_url,title,summary FROM discovery_signals WHERE company_id IS NULL"
    params: tuple = ()
    if pipeline:
        query += " AND pipeline=?"
        params = (pipeline,)
    query += " ORDER BY observed_at DESC,signal_id"
    signals = connection.execute(query, params).fetchall()
    candidates = []
    for signal in signals:
        parsed = urlparse(signal["article_url"])
        if parsed.scheme != "https" or not parsed.hostname:
            continue
        publisher = _normalise_domain(parsed.hostname)
        excluded = set(registered)
        if publisher:
            excluded.add(publisher)
        text = " ".join((signal["title"] or "", signal["summary"] or ""))
        for candidate in extract_domain_candidates(text, excluded_domains=excluded):
            candidates.append({
                **candidate, "signal_id": signal["signal_id"],
                "pipeline": signal["pipeline"], "source_url": signal["article_url"],
            })

    inserted = 0
    if persist:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS new_company_candidates (
                candidate_id INTEGER PRIMARY KEY AUTOINCREMENT,
                signal_id TEXT NOT NULL REFERENCES discovery_signals(signal_id),
                pipeline TEXT NOT NULL,
                source_url TEXT NOT NULL,
                candidate_domain TEXT NOT NULL,
                matched_text TEXT NOT NULL,
                match_method TEXT NOT NULL CHECK(match_method='EXPLICIT_DOMAIN_TEXT_MENTION'),
                status TEXT NOT NULL CHECK(status='DOMAIN_MENTION_CANDIDATE'),
                review_status TEXT NOT NULL DEFAULT 'UNREVIEWED' CHECK(review_status='UNREVIEWED'),
                qualification_usable INTEGER NOT NULL DEFAULT 0 CHECK(qualification_usable=0),
                created_at TEXT NOT NULL,
                UNIQUE(signal_id, candidate_domain)
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_new_company_candidates_domain
            ON new_company_candidates(candidate_domain, pipeline, candidate_id)
        """)
        now = datetime.now(timezone.utc).isoformat()
        with connection:
            for item in candidates:
                cursor = connection.execute("""
                    INSERT OR IGNORE INTO new_company_candidates(
                        signal_id,pipeline,source_url,candidate_domain,matched_text,
                        match_method,status,review_status,qualification_usable,created_at
                    ) VALUES(?,?,?,?,?,?,'DOMAIN_MENTION_CANDIDATE','UNREVIEWED',0,?)
                """, (item["signal_id"], item["pipeline"], item["source_url"],
                      item["candidate_domain"], item["matched_text"], item["match_method"], now))
                if cursor.rowcount:
                    inserted += 1
                    connection.execute("""
                        INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                        VALUES(?,?,?,?,?)
                    """, (
                        item["signal_id"], "new_company_domain_candidate_saved", actor,
                        json.dumps({
                            "candidate_domain": item["candidate_domain"],
                            "source_url": item["source_url"],
                            "pipeline": item["pipeline"],
                            "qualification_usable": False,
                        }, sort_keys=True), now,
                    ))
    connection.close()
    return {
        "run_mode": "PERSIST" if persist else "DRY_RUN",
        "signals_scanned": len(signals), "candidate_count": len(candidates),
        "newly_persisted": inserted, "candidates": candidates,
        "safety": {
            "company_records_created": 0, "signals_linked_or_promoted": 0,
            "domains_fetched": 0, "qualification_decisions_created": 0,
            "candidate_records_are_qualification_evidence": False,
            "automated_outreach": False,
        },
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Discover explicit unregistered company-domain mentions")
    parser.add_argument("command", choices=["scan", "list", "web-search"])
    parser.add_argument("--db", default="bd_master.sqlite3")
    parser.add_argument("--pipeline", choices=["market_making_hft", "crypto_payments"])
    parser.add_argument("--persist", action="store_true")
    parser.add_argument("--max-queries", type=int, default=6)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--actor", default="new_company_discovery")
    args = parser.parse_args(argv)
    if args.command == "scan":
        result = scan_database(args.db, pipeline=args.pipeline, persist=args.persist, actor=args.actor)
    elif args.command == "web-search":
        result = scan_web_search(
            args.db, pipeline=args.pipeline, persist=args.persist,
            max_queries=args.max_queries, max_results_per_query=args.limit,
            actor=args.actor,
        )
    else:
        connection = sqlite3.connect(args.db)
        connection.row_factory = sqlite3.Row
        try:
            rows = connection.execute("""
                SELECT candidate_id,signal_id,pipeline,source_url,candidate_domain,
                       matched_text,status,review_status,qualification_usable,created_at
                FROM new_company_candidates ORDER BY candidate_id DESC
            """).fetchall()
            result = {"candidates": [dict(row) for row in rows], "count": len(rows)}
        except sqlite3.OperationalError:
            result = {"candidates": [], "count": 0}
        finally:
            connection.close()
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
