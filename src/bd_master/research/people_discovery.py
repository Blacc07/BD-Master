"""Discover publicly identified decision-makers from official structured data.

Only explicit schema.org Person JSON-LD records are considered. Persisted
candidates remain UNREVIEWED and never affect qualification or outreach.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlparse
from urllib.request import Request, build_opener
from urllib.error import HTTPError, URLError

from bd_master.database.repository import SQLiteRepository
from bd_master.research.contact_candidates import save_public_contact_candidates
from bd_master.research.first_party import (
    MAX_PAGE_BYTES, TIMEOUT_SECONDS, USER_AGENT, _SameSiteRedirect,
    _assert_public_host, _host, _same_site,
)


class _JsonLdExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._capture = False
        self._parts = []
        self.blocks = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag.lower() == "script" and attrs.get("type", "").split(";")[0].strip().lower() == "application/ld+json":
            self._capture = True
            self._parts = []

    def handle_endtag(self, tag):
        if tag.lower() == "script" and self._capture:
            self.blocks.append("".join(self._parts))
            self._capture = False
            self._parts = []

    def handle_data(self, data):
        if self._capture:
            self._parts.append(data)


def _objects(value):
    if isinstance(value, list):
        for item in value:
            yield from _objects(item)
    elif isinstance(value, dict):
        yield value
        if isinstance(value.get("@graph"), (dict, list)):
            yield from _objects(value["@graph"])
        for key in ("mainEntity", "mainEntityOfPage", "about"):
            if isinstance(value.get(key), (dict, list)):
                yield from _objects(value[key])


def _is_person(record):
    kinds = record.get("@type", [])
    if isinstance(kinds, str):
        kinds = [kinds]
    return any(str(kind).rsplit("/", 1)[-1].casefold() == "person" for kind in kinds)


def _clean(value):
    if isinstance(value, str):
        return " ".join(value.split())[:300]
    if isinstance(value, dict):
        return _clean(value.get("name"))
    return None


def discover_public_people(*, official_website: str, page_url: str, company_name: str) -> dict:
    """Fetch one explicit same-site page and extract schema.org Person JSON-LD records."""
    official_host = _host(official_website)
    page_host = _host(page_url)
    if urlparse(official_website).port not in (None, 443) or urlparse(page_url).port not in (None, 443):
        raise ValueError("People research requires standard-port HTTPS")
    if not _same_site(page_host, official_host):
        raise ValueError("People research page must be on the recorded official website domain")
    _assert_public_host(page_host)
    request = Request(page_url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml;q=0.9"})
    try:
        with build_opener(_SameSiteRedirect(official_host)).open(request, timeout=TIMEOUT_SECONDS) as response:
            final_url = response.geturl()
            if urlparse(final_url).port not in (None, 443) or not _same_site(_host(final_url), official_host):
                raise ValueError("Final people page is outside the official website domain")
            content_type = response.headers.get("Content-Type", "").lower()
            if "text/html" not in content_type and "application/xhtml+xml" not in content_type:
                raise ValueError("People research accepts HTML pages only")
            raw = response.read(MAX_PAGE_BYTES + 1)
            if len(raw) > MAX_PAGE_BYTES:
                raise ValueError("People page exceeds the 1 MB research limit")
            charset = response.headers.get_content_charset() or "utf-8"
    except (HTTPError, URLError, TimeoutError) as exc:
        raise ValueError(f"Could not retrieve official people page: {exc}") from exc

    parser = _JsonLdExtractor()
    parser.feed(raw.decode(charset, errors="replace"))
    candidates = []
    seen = set()
    for block in parser.blocks:
        try:
            payload = json.loads(block)
        except (ValueError, TypeError):
            continue
        for record in _objects(payload):
            if not _is_person(record):
                continue
            name, role = _clean(record.get("name")), _clean(record.get("jobTitle"))
            if not name or not role:
                continue
            key = (name.casefold(), role.casefold())
            if key in seen:
                continue
            seen.add(key)
            email = _clean(record.get("email"))
            if email and (len(email) > 254 or "@" not in email or any(c.isspace() for c in email)):
                email = None
            candidates.append({
                "full_name": name,
                "role": role,
                "email": email,
                "source_url": final_url,
                "source_type": "SCHEMA_ORG_PERSON_JSON_LD",
                "review_status": "UNREVIEWED",
                "qualification_effect": "NONE",
                "contact_persisted": False,
            })
    return {
        "record_type": "PUBLIC_DECISION_MAKER_CANDIDATES",
        "company_name": company_name,
        "official_website": official_website,
        "source_url": final_url,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "structured_data_blocks": len(parser.blocks),
        "candidate_count": len(candidates),
        "candidates": candidates,
        "persisted": False,
        "qualification_effect": "NONE",
        "warnings": [
            "Only explicit schema.org Person JSON-LD records with both name and jobTitle are returned.",
            "No titles, seniority, decision authority, employment status, or email formats are inferred.",
            "An email is included only when explicitly present in the source JSON-LD.",
            "Persisted candidates remain UNREVIEWED and cannot affect qualification or outreach.",
            "No external pages, social profiles, or linked profiles are crawled.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description="Discover public decision-maker candidates from one official page")
    parser.add_argument("company_id")
    parser.add_argument("--url", required=True, help="Exact team/leadership page URL on the recorded official domain")
    parser.add_argument("--db", default="bd_master.sqlite3")
    parser.add_argument("--no-persist", action="store_true", help="Return candidates without saving them")
    parser.add_argument("--actor", default="people_research")
    args = parser.parse_args()
    repo = SQLiteRepository(args.db)
    company = repo.get_company(args.company_id)
    if not company.get("website"):
        raise ValueError("Company has no recorded official website")
    result = discover_public_people(
        official_website=company["website"], page_url=args.url, company_name=company["name"]
    )
    result["company_id"] = args.company_id
    if not args.no_persist:
        result["persisted_count"] = save_public_contact_candidates(
            args.db, args.company_id, result["candidates"],
            source_url=result["source_url"], retrieved_at=result["retrieved_at"], actor=args.actor,
        )
        result["persisted"] = True
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
