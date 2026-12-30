import json
from email.message import Message
from unittest.mock import patch
import pytest
from bd_master.research.people_discovery import discover_public_people

HTML=b"""<html><script type="application/ld+json">{
"@context":"https://schema.org","@graph":[
{"@type":"Person","name":"Ada Example","jobTitle":"Chief Technology Officer","email":"ada@example.com"},
{"@type":"Person","name":"Sam Example"},
{"@type":"Organization","name":"Example Co"}
]}</script></html>"""
class Response:
    def __init__(self,body=HTML,url="https://example.com/team"):
        self.body,self.url=body,url; self.headers=Message(); self.headers["Content-Type"]="text/html; charset=utf-8"
    def __enter__(self): return self
    def __exit__(self,*args): return False
    def geturl(self): return self.url
    def read(self,size=-1): return self.body[:size]

def run(body=HTML,**kw):
    from datetime import datetime, timezone
    from bd_master.research.people_discovery import _JsonLdExtractor

    args=dict(official_website="https://example.com",page_url="https://example.com/team",company_name="Example Co")
    args.update(kw)
    parser = _JsonLdExtractor()
    parser.feed(body.decode("utf-8", errors="replace"))

    def inspect(official_website, page_url, purpose):
        from urllib.parse import urlparse
        official = urlparse(official_website)
        page = urlparse(page_url)
        if page.scheme != "https" or page.hostname != official.hostname:
            raise ValueError("People research page must be on the recorded official website domain")
        if page.port not in (None, 443):
            raise ValueError("Research pages must use standard HTTPS port")
        if body.startswith(b"%PDF"):
            raise ValueError("People research accepts HTML pages only")
        assert purpose == "team"
        return {
            "source_url": page_url,
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "structured_data": parser.blocks,
        }

    with patch("bd_master.research.people_discovery.inspect_first_party_page", side_effect=inspect):
        return discover_public_people(**args)


def test_only_person_records_with_name_and_role_are_returned():
    result=run()
    assert result["candidate_count"]==1
    person=result["candidates"][0]
    assert person["full_name"]=="Ada Example"
    assert person["role"]=="Chief Technology Officer"
    assert person["email"]=="ada@example.com"
    assert person["review_status"]=="UNREVIEWED"
    assert person["contact_persisted"] is False

def test_email_is_not_guessed_or_inferred():
    body=b'<script type="application/ld+json">{"@type":"Person","name":"Ada Example","jobTitle":"CTO"}</script>'
    assert run(body)["candidates"][0]["email"] is None

def test_duplicate_people_are_deduplicated():
    body=b'<script type="application/ld+json">[{"@type":"Person","name":"Ada","jobTitle":"CTO"},{"@type":"Person","name":"Ada","jobTitle":"CTO"}]</script>'
    assert run(body)["candidate_count"]==1

def test_malformed_jsonld_is_ignored():
    assert run(b'<script type="application/ld+json">{bad json}</script>')["candidate_count"]==0

def test_external_page_is_rejected():
    with pytest.raises(ValueError,match="official website"):
        run(page_url="https://external.example/team")

def test_nonstandard_port_is_rejected():
    with pytest.raises(ValueError,match="standard HTTPS port"):
        run(page_url="https://example.com:8443/team")

def test_non_html_is_rejected():
    with patch(
        "bd_master.research.people_discovery.inspect_first_party_page",
        side_effect=ValueError("Expected an HTML page, received application/pdf"),
    ):
        with pytest.raises(ValueError,match="HTML"):
            discover_public_people(
                official_website="https://example.com",
                page_url="https://example.com/team",
                company_name="Example Co",
            )



def test_extract_public_people_from_existing_page_observation_without_refetch():
    from bd_master.research.people_discovery import extract_public_people_candidates

    result = extract_public_people_candidates(
        official_website="https://example.com",
        company_name="Example Co",
        page={
            "source_url": "https://example.com/team",
            "retrieved_at": "2026-12-23T10:00:00+00:00",
            "structured_data": [HTML.split(b'application/ld+json">', 1)[1].split(b"</script>", 1)[0].decode()],
        },
    )
    assert result["candidate_count"] == 1
    assert result["candidates"][0]["full_name"] == "Ada Example"
    assert result["persisted"] is False
    assert result["qualification_effect"] == "NONE"


def test_extract_public_people_rejects_page_outside_official_domain():
    from bd_master.research.people_discovery import extract_public_people_candidates

    with pytest.raises(ValueError, match="recorded official website"):
        extract_public_people_candidates(
            official_website="https://example.com",
            company_name="Example Co",
            page={
                "source_url": "https://attacker.example/team",
                "retrieved_at": "2026-12-23T10:00:00+00:00",
                "structured_data": [],
            },
        )


def test_extracts_explicit_people_nested_under_organization_employee_and_founder():
    from bd_master.research.people_discovery import extract_public_people_candidates

    result = extract_public_people_candidates(
        official_website="https://example.com",
        company_name="Example Co",
        page={
            "source_url": "https://example.com/about",
            "retrieved_at": "2026-12-30T08:00:00+00:00",
            "structured_data": [json.dumps({
                "@context": "https://schema.org",
                "@type": "Organization",
                "name": "Example Co",
                "founder": {
                    "@type": "Person",
                    "name": "Ari Founder",
                    "jobTitle": "Founder and CEO",
                },
                "employee": [{
                    "@type": "Person",
                    "name": "Taylor Payments",
                    "jobTitle": "Head of Payments",
                }],
                "department": {
                    "@type": "Person",
                    "name": "Unrelated Embedded Person",
                    "jobTitle": "Consultant",
                },
            })],
        },
    )

    assert result["candidate_count"] == 2
    assert {item["full_name"] for item in result["candidates"]} == {
        "Ari Founder", "Taylor Payments",
    }
    assert all(item["review_status"] == "UNREVIEWED" for item in result["candidates"])
    assert all(item["qualification_effect"] == "NONE" for item in result["candidates"])
    assert all(item["email"] is None for item in result["candidates"])


def test_organization_person_discovery_deduplicates_people_across_graph_paths():
    from bd_master.research.people_discovery import extract_public_people_candidates

    person = {
        "@type": "Person",
        "name": "Ari Founder",
        "jobTitle": "Founder and CEO",
    }
    result = extract_public_people_candidates(
        official_website="https://example.com",
        company_name="Example Co",
        page={
            "source_url": "https://example.com/team",
            "retrieved_at": "2026-12-30T08:00:00+00:00",
            "structured_data": [json.dumps({
                "@graph": [
                    {"@type": "Organization", "founder": person},
                    person,
                ],
            })],
        },
    )

    assert result["candidate_count"] == 1
    assert result["candidates"][0]["full_name"] == "Ari Founder"


def test_visible_team_text_extracts_founder_and_service_owner_candidates():
    from bd_master.research.people_discovery import extract_company_people_candidates

    result = extract_company_people_candidates(
        official_website="https://example.com",
        company_name="Example Co",
        page={
            "source_url": "https://example.com/about",
            "retrieved_at": "2026-12-30T10:00:00+00:00",
            "structured_data": [],
            "text": "Our leadership: Ada Lovelace — Founder and CEO. Morgan Freeman — Head of Payments.",
        },
    )
    people = {(item["full_name"], item["observed_title"], item["service_id"]) for item in result["candidates"]}
    assert ("Ada Lovelace", "Founder and CEO", "crypto-payment-infrastructure") in people
    assert ("Morgan Freeman", "Head of Payments", "crypto-payment-infrastructure") in people
    assert all(item["review_status"] == "UNREVIEWED" for item in result["candidates"])
    assert all(item["qualification_effect"] == "NONE" for item in result["candidates"])


def test_visible_text_does_not_extract_names_without_explicit_role():
    from bd_master.research.people_discovery import extract_company_people_candidates

    result = extract_company_people_candidates(
        official_website="https://example.com",
        company_name="Example Co",
        page={
            "source_url": "https://example.com/team",
            "retrieved_at": "2026-12-30T10:00:00+00:00",
            "structured_data": [],
            "text": "Our team includes Ada Lovelace and Morgan Freeman. Contact the team.",
        },
    )
    assert result["candidate_count"] == 0


def test_people_extraction_preserves_officially_linked_professional_profiles():
    from bd_master.research.people_discovery import extract_company_people_candidates

    result = extract_company_people_candidates(
        official_website="https://example.com",
        company_name="Example Co",
        page={
            "source_url": "https://example.com/team",
            "retrieved_at": "2026-12-30T10:00:00+00:00",
            "structured_data": [json.dumps({
                "@type": "Person", "name": "Ada Example", "jobTitle": "Head of Trading",
                "sameAs": ["https://www.linkedin.com/in/ada-example"],
            })],
            "text": "",
        },
    )
    assert result["candidate_count"] >= 1
    assert all("https://www.linkedin.com/in/ada-example" in item["profile_urls"]
               for item in result["candidates"])
    assert all(item["role_status"] == "UNKNOWN" for item in result["candidates"])


def test_search_fallback_only_fetches_same_site_pages_and_ignores_snippets():
    from bd_master.research.people_discovery import discover_company_people

    class Search:
        def search(self, query, limit):
            return [
                {"title": "Founder profile", "url": "https://example.com/about", "snippet": "Snippet is not evidence"},
                {"title": "External profile", "url": "https://linkedin.com/in/ada", "snippet": "Not fetched"},
            ]

    with patch(
        "bd_master.research.first_party.discover_first_party_research_links",
        return_value={"candidate_urls": {"decision_makers": []}},
    ), patch(
        "bd_master.research.people_discovery.inspect_first_party_page",
        return_value={
            "source_url": "https://example.com/about",
            "retrieved_at": "2026-12-30T10:00:00+00:00",
            "structured_data": [],
            "text": "Ada Example — Founder and CEO",
        },
    ) as inspect:
        result = discover_company_people(
            official_website="https://example.com",
            company_name="Example Co",
            max_pages=2,
            search_fallback=True,
            search_provider=Search(),
        )

    assert result["candidate_count"] >= 1
    assert any(item["full_name"] == "Ada Example" for item in result["people_candidates"])
    assert inspect.call_count == 1
    assert result["safety"]["search_snippets_used_as_evidence"] is False
    assert result["safety"]["external_profiles_scraped"] is False


def test_search_fallback_is_disabled_by_default():
    from bd_master.research.people_discovery import discover_company_people

    with patch(
        "bd_master.research.first_party.discover_first_party_research_links",
        return_value={"candidate_urls": {"decision_makers": []}},
    ):
        result = discover_company_people(
            official_website="https://example.com",
            company_name="Example Co",
            max_pages=2,
        )
    assert result["candidate_count"] == 0
    assert result["safety"]["search_fallback_enabled"] is False
