"""Discover publicly identified decision-makers from explicit official-page JSON-LD only.

Candidates are unreviewed; this module does not infer roles, guess emails, or persist contacts.
"""
from __future__ import annotations
import argparse, json, re
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlparse
from urllib.request import Request, build_opener
from urllib.error import HTTPError, URLError

from bd_master.database.repository import SQLiteRepository
from bd_master.research.first_party import (
    MAX_PAGE_BYTES, TIMEOUT_SECONDS, USER_AGENT, _SameSiteRedirect,
    _assert_public_host, _host, _same_site, inspect_first_party_page,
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
        raise ValueError("People research requires standard HTTPS port 443")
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
    """Fetch one official page through the shared DNS-pinned SSRF-resistant reader."""
    page = inspect_first_party_page(
        official_website=official_website,
        page_url=page_url,
        purpose="team",
    )
    return extract_public_people_candidates(
        official_website=official_website,
        company_name=company_name,
        page=page,
    )


# The existing JSON-LD extractor remains the first source. This extension adds
# bounded visible-text candidates and service-specific role mapping without
# scraping external professional profiles or treating candidates as approved.
def extract_company_people_candidates(*, official_website: str, company_name: str, page: dict) -> dict:
    from bd_master.research.commercial_intelligence import (
        OPPORTUNITY_TO_SERVICE, PUBLIC_PROFILE_HOSTS, candidate_id, classify_service_role,
    )

    source_url = page.get("source_url") if isinstance(page, dict) else None
    source_host = _host(source_url) if isinstance(source_url, str) else None
    official_host = _host(official_website)
    if source_host is None or not _same_site(source_host, official_host):
        raise ValueError("People observation must come from the recorded official website")
    retrieved_at = page.get("retrieved_at")
    try:
        observed = datetime.fromisoformat(retrieved_at.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ValueError("People observation requires a retrieval timestamp") from exc
    if observed.tzinfo is None or observed.utcoffset() is None:
        raise ValueError("People observation timestamp must include a timezone")

    candidates = []
    seen = set()

    def add(name, title, excerpt, source_type, profile_urls=None):
        name = _clean(name)
        title = _clean(title)
        excerpt = _clean(excerpt)
        if not name or not title or not excerpt:
            return
        key = (name.casefold(), title.casefold())
        if key in seen:
            return
        seen.add(key)
        for opportunity_type, service_id in OPPORTUNITY_TO_SERVICE.items():
            role = classify_service_role(title, opportunity_type)
            if role["role_category"] == "unknown":
                continue
            candidates.append({
                "person_key": candidate_id(name, source_url, title),
                "full_name": name,
                "observed_title": title,
                "role": title,
                "role_source": source_type,
                "source_url": source_url,
                "source_excerpt": excerpt[:1000],
                "profile_urls": profile_urls or [],
                "service_id": service_id,
                "opportunity_type": opportunity_type,
                **role,
                "role_status": "UNKNOWN",
                "first_observed_at": observed.isoformat(),
                "last_verified_at": observed.isoformat(),
                "review_status": "UNREVIEWED",
                "qualification_effect": "NONE",
            })
        return

    # Structured Person data is preferred and retains exact role fields.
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
            same_as = record.get("sameAs", [])
            if isinstance(same_as, str):
                same_as = [same_as]
            profiles = []
            for value in same_as:
                if not isinstance(value, str) or len(value) > 2048:
                    continue
                parsed_profile = urlparse(value)
                try:
                    profile_port = parsed_profile.port
                except ValueError:
                    continue
                host = (parsed_profile.hostname or "").lower().removeprefix("www.")
                if (parsed_profile.scheme == "https" and host in PUBLIC_PROFILE_HOSTS
                        and parsed_profile.username is None and parsed_profile.password is None
                        and profile_port in (None, 443) and not parsed_profile.query):
                    profiles.append(value.split("#", 1)[0])
                if len(profiles) >= 10:
                    break
            add(record.get("name"), record.get("jobTitle"),
                f"{_clean(record.get('name'))} — {_clean(record.get('jobTitle'))}",
                "SCHEMA_ORG_PERSON_JSON_LD", profiles)

    # Visible text is only a candidate source. Require an explicit title from
    # the service role vocabulary adjacent to a clearly formatted person's name.
    text_value = page.get("text", "")
    if isinstance(text_value, str):
        role_phrases = sorted({
            phrase for rules in __import__(
                "bd_master.research.commercial_intelligence", fromlist=["ROLE_RULES"]
            ).ROLE_RULES.values()
            for phrases in rules.values() for phrase in phrases
        }, key=len, reverse=True)
        role_pattern = "|".join(re.escape(value) for value in role_phrases)
        patterns = (
            re.compile(r"(?P<name>[A-Z][A-Za-z.'’-]+(?:\s+[A-Z][A-Za-z.'’-]+){1,4})\s*(?:—|–|\||:|,)\s*(?P<title>" + role_pattern + r")", re.I),
            re.compile(r"(?P<title>" + role_pattern + r")\s*(?:—|–|\||:|,)\s*(?P<name>[A-Z][A-Za-z.'’-]+(?:\s+[A-Z][A-Za-z.'’-]+){1,4})", re.I),
        )
        for line in re.split(r"[\n\r]+|(?<=[.!?])\s{2,}", text_value)[:2000]:
            excerpt = " ".join(line.split())[:1000]
            if not excerpt:
                continue
            # One page may list several people on the same visual line.
            # Extract every explicit name/title pair rather than stopping at
            # the first match and silently dropping the remaining leadership.
            for pattern in patterns:
                for match in pattern.finditer(excerpt):
                    add(match.group("name"), match.group("title"), excerpt,
                        "EXPLICIT_VISIBLE_TEAM_TEXT")
                    if len(candidates) >= 200:
                        break
                if len(candidates) >= 200:
                    break
            if len(candidates) >= 200:
                break

    return {
        "record_type": "COMPANY_PEOPLE_RELATIONSHIP_CANDIDATES",
        "company_name": company_name,
        "official_website": official_website,
        "source_url": source_url,
        "retrieved_at": observed.isoformat(),
        "candidate_count": len(candidates),
        "candidates": candidates[:200],
        "persisted": False,
        "qualification_effect": "NONE",
        "warnings": [
            "Names and titles are candidates extracted only from the verified official page.",
            "Current employment, decision authority and professional identity remain UNKNOWN until independently verified.",
            "External professional profiles are recorded only when explicitly linked by the official page; they are not scraped.",
            "No email address is generated; all candidates remain unreviewed and non-qualifying.",
        ],
    }


def discover_company_people(*, official_website: str, company_name: str, max_pages: int = 5,
                            search_fallback: bool = False, search_provider=None) -> dict:
    """Discover at most five founder/leadership pages linked from the official homepage."""
    from bd_master.research.first_party import (
        discover_first_party_research_links, inspect_first_party_page,
    )
    if not isinstance(max_pages, int) or isinstance(max_pages, bool) or not 1 <= max_pages <= 5:
        raise ValueError("max_pages must be an integer from 1 to 5")
    link_index = discover_first_party_research_links(official_website, max_candidates=30)
    page_candidates = link_index.get("candidate_urls", {}).get("decision_makers", [])
    pages = []
    errors = []
    for item in page_candidates[:max_pages]:
        url = item.get("url")
        try:
            page = inspect_first_party_page(official_website, url, "team")
            result = extract_company_people_candidates(
                official_website=official_website,
                company_name=company_name,
                page=page,
            )
            pages.append(result)
        except Exception as exc:
            errors.append({"url": url, "error": type(exc).__name__})
    # Search is a discovery fallback only: snippets and external profile URLs
    # are never parsed as evidence. Only same-site result pages are fetched,
    # through the existing DNS-pinned, SSRF-resistant first-party reader.
    search_results_seen = 0
    if search_fallback and len(pages) + len(errors) < max_pages:
        from bd_master.discovery.web_search import DuckDuckGoSearchProvider
        parsed_official = urlparse(official_website)
        official_host = (parsed_official.hostname or "").lower().removeprefix("www.")
        searcher = search_provider or DuckDuckGoSearchProvider()
        queries = [
            f'site:{official_host} founder',
            f'site:{official_host} team leadership',
            f'"{company_name}" founders official',
            f'"{company_name}" CEO official',
        ]
        inspected_urls = {item.get("source_url") for item in pages if isinstance(item, dict)}
        for query in queries:
            if len(pages) + len(errors) >= max_pages:
                break
            try:
                results = searcher.search(query, limit=5)
            except Exception as exc:
                errors.append({"stage": "search", "query": query, "error": type(exc).__name__})
                continue
            for result in results:
                search_results_seen += 1
                candidate_url = result.get("url") if isinstance(result, dict) else None
                if not isinstance(candidate_url, str) or candidate_url in inspected_urls:
                    continue
                parsed = urlparse(candidate_url)
                try:
                    port = parsed.port
                except ValueError:
                    continue
                candidate_host = (parsed.hostname or "").lower().removeprefix("www.")
                if (parsed.scheme != "https" or not candidate_host
                        or not _same_site(candidate_host, official_host)
                        or parsed.username or parsed.password or port not in (None, 443)):
                    continue
                inspected_urls.add(candidate_url)
                if len(pages) + len(errors) >= max_pages:
                    break
                try:
                    page = inspect_first_party_page(
                        official_website=official_website,
                        page_url=candidate_url,
                        purpose="team",
                    )
                    pages.append(extract_company_people_candidates(
                        official_website=official_website,
                        company_name=company_name,
                        page=page,
                    ))
                except Exception as exc:
                    errors.append({"url": candidate_url, "error": type(exc).__name__})

    combined = []
    seen = set()
    for page in pages:
        for candidate in page["candidates"]:
            key = (candidate["person_key"], candidate["service_id"])
            if key not in seen:
                seen.add(key)
                combined.append(candidate)
    return {
        "record_type": "COMPANY_PEOPLE_RESEARCH",
        "company_name": company_name,
        "official_website": official_website,
        "pages_discovered": len(page_candidates) + search_results_seen,
        "pages_inspected": len(pages) + len(errors),
        "people_candidates": combined,
        "candidate_count": len(combined),
        "page_results": pages,
        "errors": errors,
        "persisted": False,
        "qualification_effect": "NONE",
        "safety": {
            "maximum_pages": max_pages,
            "search_fallback_enabled": search_fallback,
            "search_snippets_used_as_evidence": False,
            "search_results_only_locate_same_site_pages": True,
            "same_official_domain_only": True,
            "external_profiles_scraped": False,
            "contacts_invented": False,
            "candidates_approved": 0,
            "outreach_sent": False,
        },
    }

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
