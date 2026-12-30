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
            {"href": "https://discord.gg/exampleco", "label": "Discord"},
            {"href": "mailto:partnerships@gmail.com", "label": "Public partnerships Gmail"},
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
    assert ("OFFICIAL_DISCORD", "https://discord.gg/exampleco") in values
    assert ("OFFICIAL_WORK_EMAIL", "partnerships@gmail.com") in values
    gmail = next(item for item in candidates if item["channel_value"] == "partnerships@gmail.com")
    assert gmail["verification_status"] == "COMPANY_PUBLISHED_PUBLIC_MAILBOX"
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
        if url == "https://example.org":
            return _page(url)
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
        max_pages=4,
    )
    assert len(calls) == 4
    assert all(purpose == "contact" for _, purpose in calls)
    assert result["pages_inspected"] == 4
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


def test_first_party_link_parser_exposes_links_and_form_actions():
    from bd_master.research.first_party import _LinkExtractor

    parser = _LinkExtractor()
    parser.feed(
        '<a href="mailto:partnerships@example.org">Partnerships</a>'
        '<form action="/contact/submit"><input name="message"></form>'
    )
    assert parser.links == [("mailto:partnerships@example.org", "Partnerships")]
    assert parser.form_actions == ["/contact/submit"]


def test_contact_discovery_cli_parser_is_bounded():
    from bd_master import __main__ as cli

    args = cli.build_parser().parse_args([
        "commercial-intelligence", "contact-discover", "company-1", "--max-pages", "2",
    ])
    assert args.commercial_command == "contact-discover"
    assert args.company_id == "company-1"
    assert args.max_pages == 2
    assert args.fail_on_error is False


def test_contact_discovery_cli_persists_unreviewed_candidates(monkeypatch, capsys):
    import json
    from bd_master import __main__ as cli

    class FakeRepository:
        def get_company(self, company_id):
            assert company_id == "company-1"
            return {"company_id": company_id, "name": "Example Co", "website": "https://example.org"}

        def save_contact_channel_candidates(self, company_id, candidates, actor):
            assert company_id == "company-1"
            assert actor == "research_automation"
            assert candidates[0]["review_status"] == "UNREVIEWED"
            assert candidates[0]["qualification_effect"] == "NONE"
            return len(candidates)

    monkeypatch.setattr(cli, "_repository", lambda _args: FakeRepository())
    monkeypatch.setattr(cli, "discover_company_contact_channels", lambda **_kwargs: {
        "record_type": "PUBLIC_COMPANY_CONTACT_RESEARCH",
        "candidates": [{
            "channel_type": "OFFICIAL_CONTACT_FORM",
            "channel_value": "https://example.org/contact",
            "source_url": "https://example.org/contact",
            "source_excerpt": "Contact",
            "verification_status": "PUBLISHED_BY_COMPANY",
            "review_status": "UNREVIEWED",
            "qualification_effect": "NONE",
        }],
        "errors": [],
        "candidate_count": 1,
    })
    args = cli.build_parser().parse_args([
        "commercial-intelligence", "contact-discover", "company-1",
    ])
    cli._run_commercial_intelligence(args)
    result = json.loads(capsys.readouterr().out)
    assert result["persisted_candidates"] == 1
    assert result["persisted"] is True


def test_first_party_page_inspection_returns_bounded_links_and_forms(monkeypatch):
    from email.message import Message
    import bd_master.research.first_party as first_party

    html = (
        '<html><title>Contact Example</title><body>'
        '<a href="mailto:partnerships@example.org">Partnerships</a>'
        '<form action="/contact/submit"><input name="message"></form>'
        '</body></html>'
    ).encode()

    class Response:
        headers = Message()

        def __init__(self):
            self.headers["Content-Type"] = "text/html; charset=utf-8"

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def geturl(self):
            return "https://example.org/contact"

        def read(self, _limit):
            return html

    class Opener:
        def open(self, *_args, **_kwargs):
            return Response()

    monkeypatch.setattr(first_party, "_assert_public_host", lambda _host: None)
    monkeypatch.setattr(first_party, "build_opener", lambda *_args: Opener())
    page = first_party.inspect_first_party_page(
        "https://example.org", "https://example.org/contact", "contact",
    )
    assert page["links"] == [{
        "href": "mailto:partnerships@example.org", "label": "Partnerships",
    }]
    assert page["form_actions"] == ["/contact/submit"]
    assert page["qualification_effect"] == "NONE_REQUIRES_HUMAN_EVIDENCE_CAPTURE"
