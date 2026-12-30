from bd_master.research.contact_discovery import (
    discover_company_contact_channels,
    extract_public_contact_channel_candidates,
)


OBSERVED = "2026-12-30T12:00:00+00:00"


def _page(source_url="https://example.org/contact"):
    return {
        "source_url": source_url,
        "retrieved_at": OBSERVED,
        "links": [
            {"href": "mailto:partnerships@example.org", "label": "Business partnerships"},
            {"href": "mailto:ada@example.org", "label": "Ada Example"},
            {"href": "mailto:sales@attacker.example", "label": "Sales"},
            {"href": "tel:+1-555-123-4567", "label": "Call our office"},
            {"href": "https://www.linkedin.com/company/example-co", "label": "LinkedIn"},
            {"href": "https://x.com/exampleco", "label": "X"},
            {"href": "https://t.me/exampleco", "label": "Telegram"},
            {"href": "https://www.linkedin.com/in/ada-example", "label": "Personal profile"},
            {"href": "https://attacker.example/company/example", "label": "External company"},
            {"href": "https://example.org/contact?campaign=1", "label": "Tracked contact link"},
        ],
        "form_actions": ["/contact/submit", "https://attacker.example/submit"],
    }


def test_extracts_only_explicit_public_business_channels():
    result = extract_public_contact_channel_candidates(
        official_website="https://example.org",
        company_name="Example Co",
        page=_page(),
    )
    candidates = result["candidates"]
    values = {(item["channel_type"], item["channel_value"]) for item in candidates}
    assert ("OFFICIAL_WORK_EMAIL", "partnerships@example.org") in values
    assert ("OFFICIAL_BUSINESS_PHONE", "+1-555-123-4567") in values
    assert ("OFFICIAL_CONTACT_FORM", "https://example.org/contact/submit") in values
    assert ("PUBLIC_LINKEDIN_PROFILE", "https://www.linkedin.com/company/example-co") in values
    assert ("OFFICIAL_X_PROFILE", "https://x.com/exampleco") in values
    assert ("OFFICIAL_TELEGRAM", "https://t.me/exampleco") in values
    assert not any("ada@example.org" in item["channel_value"] for item in candidates)
    assert not any("attacker.example" in item["channel_value"] for item in candidates)
    assert all(item["review_status"] == "UNREVIEWED" for item in candidates)
    assert all(item["qualification_effect"] == "NONE" for item in candidates)
    assert result["persisted"] is False


def test_contact_discovery_rejects_page_outside_official_domain():
    import pytest

    with pytest.raises(ValueError, match="official website"):
        extract_public_contact_channel_candidates(
            official_website="https://example.org",
            company_name="Example Co",
            page=_page("https://attacker.example/contact"),
        )


def test_contact_discovery_rejects_naive_retrieval_timestamp():
    import pytest

    page = _page()
    page["retrieved_at"] = "2026-12-30T12:00:00"
    with pytest.raises(ValueError, match="aware retrieval timestamp"):
        extract_public_contact_channel_candidates(
            official_website="https://example.org",
            company_name="Example Co",
            page=page,
        )


def test_discovery_is_bounded_deduplicates_and_keeps_errors(monkeypatch):
    import bd_master.research.contact_discovery as module

    monkeypatch.setattr(module, "discover_first_party_research_links", lambda *_args, **_kwargs: {
        "candidate_urls": {
            "public_contact_channels": [
                {"url": "https://example.org/contact"},
                {"url": "https://example.org/partners"},
                {"url": "https://example.org/sales"},
            ]
        }
    })

    calls = []

    def inspect(official, url, purpose):
        calls.append((url, purpose))
        if url.endswith("/contact"):
            return _page(url)
        if url.endswith("/partners"):
            page = _page(url)
            page["links"] = [
                {"href": "mailto:partnerships@example.org", "label": "Partnerships"},
                {"href": "mailto:vendors@example.org", "label": "Vendors"},
            ]
            page["form_actions"] = []
            return page
        raise TimeoutError("simulated")

    monkeypatch.setattr(module, "inspect_first_party_page", inspect)
    result = discover_company_contact_channels(
        official_website="https://example.org",
        company_name="Example Co",
        max_pages=3,
    )
    assert len(calls) == 3
    assert all(purpose == "contact" for _, purpose in calls)
    assert result["pages_inspected"] == 3
    assert result["candidate_count"] == len(result["candidates"])
    assert len([item for item in result["candidates"]
                if item["channel_type"] == "OFFICIAL_WORK_EMAIL"
                and item["channel_value"] == "partnerships@example.org"]) == 1
    assert result["errors"] == [{"url": "https://example.org/sales", "error": "TimeoutError"}]


def test_contact_discovery_rejects_invalid_page_limit():
    import pytest

    with pytest.raises(ValueError, match="max_pages"):
        discover_company_contact_channels(
            official_website="https://example.org",
            company_name="Example Co",
            max_pages=0,
        )
