"""Discover publicly identified decision-makers from explicit official-page JSON-LD only.

Candidates are unreviewed; this module does not infer roles, guess emails, or persist contacts.
"""
from __future__ import annotations
import argparse, json
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlparse
from urllib.request import Request, build_opener
from urllib.error import HTTPError, URLError

from bd_master.database.repository import SQLiteRepository
from bd_master.research.first_party import (
    MAX_PAGE_BYTES, TIMEOUT_SECONDS, USER_AGENT, _SameSiteRedirect,
    _assert_public_host, _host, _same_site,
)

class _JsonLdExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._capture=False
        self._parts=[]
        self.blocks=[]
    def handle_starttag(self, tag, attrs):
        attrs=dict(attrs)
        if tag.lower()=="script" and attrs.get("type","").split(";")[0].strip().lower()=="application/ld+json":
            self._capture=True
            self._parts=[]
    def handle_endtag(self, tag):
        if tag.lower()=="script" and self._capture:
            self.blocks.append("".join(self._parts))
            self._capture=False
            self._parts=[]
    def handle_data(self, data):
        if self._capture:
            self._parts.append(data)

def _objects(value):
    if isinstance(value,list):
        for item in value:
            yield from _objects(item)
    elif isinstance(value,dict):
        yield value
        if isinstance(value.get("@graph"),(dict,list)):
            yield from _objects(value["@graph"])
        # Follow only known graph and person-bearing Schema.org properties.
        # Arbitrary nested properties are deliberately ignored to avoid treating
        # unrelated embedded records as company decision-makers.
        for key in (
            "mainEntity", "mainEntityOfPage", "about",
            "founder", "employee", "member",
        ):
            if isinstance(value.get(key),(dict,list)):
                yield from _objects(value[key])

def _is_person(record):
    kinds=record.get("@type",[])
    if isinstance(kinds,str): kinds=[kinds]
    return any(str(kind).rsplit("/",1)[-1].casefold()=="person" for kind in kinds)

def _clean(value):
    if isinstance(value,str): return " ".join(value.split())[:300]
    if isinstance(value,dict): return _clean(value.get("name"))
    return None

def extract_public_people_candidates(*, official_website: str, company_name: str, page: dict) -> dict:
    """Extract explicit Person JSON-LD from an already-fetched bounded official page."""
    official_host = _host(official_website)
    source_url = page.get("source_url") if isinstance(page, dict) else None
    source_host = _host(source_url) if isinstance(source_url, str) else None
    if source_host is None or not _same_site(source_host, official_host):
        raise ValueError("People observation must come from the recorded official website")
    if urlparse(official_website).port not in (None, 443) or urlparse(source_url).port not in (None, 443):
        raise ValueError("People research requires standard-port HTTPS")
    retrieved_at = page.get("retrieved_at")
    try:
        parsed_time = datetime.fromisoformat(retrieved_at.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ValueError("People observation requires a retrieval timestamp") from exc
    if parsed_time.tzinfo is None or parsed_time.utcoffset() is None:
        raise ValueError("People observation timestamp must include a timezone")

    candidates = []
    seen = set()
    for block in page.get("structured_data", [])[:20]:
        if not isinstance(block, str) or len(block) > 200_000:
            continue
        try:
            payload = json.loads(block)
        except (ValueError, TypeError):
            continue
        for record in _objects(payload):
            if not _is_person(record):
                continue
            name = _clean(record.get("name"))
            role = _clean(record.get("jobTitle"))
            if not name or not role:
                continue
            key = (name.casefold(), role.casefold())
            if key in seen:
                continue
            seen.add(key)
            email = _clean(record.get("email"))
            if email and (len(email) > 254 or "@" not in email or any(char.isspace() for char in email)):
                email = None
            candidates.append({
                "full_name": name,
                "role": role,
                "email": email,
                "source_url": source_url,
                "source_type": "SCHEMA_ORG_PERSON_JSON_LD",
                "review_status": "UNREVIEWED",
                "qualification_effect": "NONE",
                "contact_persisted": False,
            })
            if len(candidates) >= 100:
                break
        if len(candidates) >= 100:
            break
    return {
        "record_type": "PUBLIC_DECISION_MAKER_CANDIDATES",
        "company_name": company_name,
        "official_website": official_website,
        "source_url": source_url,
        "retrieved_at": parsed_time.isoformat(),
        "structured_data_blocks": min(len(page.get("structured_data", [])), 20),
        "candidate_count": len(candidates),
        "candidates": candidates,
        "persisted": False,
        "qualification_effect": "NONE",
        "warnings": [
            "Only explicit schema.org Person JSON-LD records with both name and jobTitle are returned.",
            "No titles, seniority, decision authority, employment status, or email formats are inferred.",
            "An email is included only when explicitly present in the source JSON-LD.",
            "Candidates remain UNREVIEWED and are not automatically saved as contacts or used to qualify a company.",
            "No external pages, social profiles, or linked profiles are crawled.",
        ],
    }

def discover_public_people(*, official_website: str, page_url: str, company_name: str) -> dict:
    """Fetch one explicit same-site page and extract schema.org Person JSON-LD records."""
    official_host=_host(official_website)
    page_host=_host(page_url)
    if urlparse(official_website).port not in (None,443) or urlparse(page_url).port not in (None,443):
        raise ValueError("People research requires standard-port HTTPS")
    if not _same_site(page_host,official_host):
        raise ValueError("People research page must be on the recorded official website domain")
    _assert_public_host(page_host)
    request=Request(page_url,headers={"User-Agent":USER_AGENT,"Accept":"text/html,application/xhtml+xml;q=0.9"})
    try:
        with build_opener(_SameSiteRedirect(official_host)).open(request,timeout=TIMEOUT_SECONDS) as response:
            final_url=response.geturl()
            if urlparse(final_url).port not in (None,443) or not _same_site(_host(final_url),official_host):
                raise ValueError("Final people page is outside the official website domain")
            content_type=response.headers.get("Content-Type","").lower()
            if "text/html" not in content_type and "application/xhtml+xml" not in content_type:
                raise ValueError("People research accepts HTML pages only")
            raw=response.read(MAX_PAGE_BYTES+1)
            if len(raw)>MAX_PAGE_BYTES: raise ValueError("People page exceeds the 1 MB research limit")
            charset=response.headers.get_content_charset() or "utf-8"
    except (HTTPError,URLError,TimeoutError) as exc:
        raise ValueError(f"Could not retrieve official people page: {exc}") from exc

    parser=_JsonLdExtractor()
    parser.feed(raw.decode(charset,errors="replace"))
    return extract_public_people_candidates(
        official_website=official_website,
        company_name=company_name,
        page={
            "source_url": final_url,
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "structured_data": parser.blocks[:20],
        },
    )

def main():
    parser=argparse.ArgumentParser(description="Discover public decision-maker candidates from one official page")
    parser.add_argument("company_id")
    parser.add_argument("--url",required=True,help="Exact team/leadership page URL on the recorded official domain")
    parser.add_argument("--db",default="bd_master.sqlite3")
    args=parser.parse_args()
    repo=SQLiteRepository(args.db)
    company=repo.get_company(args.company_id)
    if not company.get("website"): raise ValueError("Company has no recorded official website")
    result=discover_public_people(official_website=company["website"],page_url=args.url,company_name=company["name"])
    result["company_id"]=args.company_id
    print(json.dumps(result,indent=2,ensure_ascii=False))

if __name__=="__main__":
    main()
