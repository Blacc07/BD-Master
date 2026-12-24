import argparse
import json

from bd_master import __main__ as cli


class FakeRepository:
    def list_research_page_observations(self, company_id, purpose):
        assert company_id == "company-123"
        return [{"purpose": purpose, "review_status": "UNREVIEWED"}]

    def save_public_contact_candidates(self, company_id, result, actor):
        assert company_id == "company-123"
        assert result["record_type"] == "PUBLIC_DECISION_MAKER_CANDIDATES"
        assert actor == "test-runner"
        return len(result["candidates"])

    def list_public_contact_candidates(self, company_id):
        assert company_id == "company-123"
        return [{"full_name": "Alex Example", "review_status": "UNREVIEWED"}]

    def review_public_contact_candidate(self, company_id, candidate_id, decision, actor, notes):
        return {
            "candidate_id": candidate_id, "decision": decision,
            "contact_inserted": decision == "APPROVE_AS_CONTACT",
            "qualification_effect": "NONE",
        }

    def get_company(self, company_id):
        assert company_id == "company-123"
        return {"company_id": company_id, "name": "Example Issuer", "website": "https://issuer.example"}


def test_research_cli_discovers_links_from_recorded_company_website(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_repository", lambda args: FakeRepository())
    monkeypatch.setattr(cli, "discover_first_party_research_links",
                        lambda website, max_candidates: {"official_website": website, "candidate_count": 2})
    args = argparse.Namespace(db="test.sqlite3", company_id="company-123",
                              research_command="discover-links", max_candidates=10)
    cli._run_research(args)
    result = json.loads(capsys.readouterr().out)
    assert result["official_website"] == "https://issuer.example"
    assert result["company_id"] == "company-123"
    assert result["candidate_count"] == 2


def test_research_cli_fetch_uses_company_official_website(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_repository", lambda args: FakeRepository())
    monkeypatch.setattr(cli, "inspect_first_party_page",
                        lambda official, url, purpose: {"source_url": url, "official": official, "purpose": purpose})
    args = argparse.Namespace(db="test.sqlite3", company_id="company-123", research_command="fetch",
                              url="https://issuer.example/assets", purpose="issuer_asset_registry")
    cli._run_research(args)
    result = json.loads(capsys.readouterr().out)
    assert result["official"] == "https://issuer.example"
    assert result["purpose"] == "issuer_asset_registry"


def test_research_cli_rejects_company_without_official_website(monkeypatch):
    class MissingWebsiteRepository:
        def get_company(self, company_id):
            return {"company_id": company_id, "name": "No Website", "website": None}
    monkeypatch.setattr(cli, "_repository", lambda args: MissingWebsiteRepository())
    args = argparse.Namespace(db="test.sqlite3", company_id="company-123",
                              research_command="discover-links", max_candidates=10)
    try:
        cli._run_research(args)
    except ValueError as exc:
        assert "no official website" in str(exc)
    else:
        raise AssertionError("Expected missing website to be rejected")


def test_parser_exposes_research_link_discovery_and_stablecoin_page_purposes():
    parser = cli.build_parser()
    args = parser.parse_args(["research", "company-123", "discover-links", "--max-candidates", "12"])
    assert args.research_command == "discover-links"
    assert args.max_candidates == 12
    args = parser.parse_args(["research", "company-123", "fetch", "--url",
                              "https://issuer.example/assets", "--purpose", "issuer_asset_registry"])
    assert args.purpose == "issuer_asset_registry"



def test_research_cli_lists_persisted_page_observations(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_repository", lambda args: FakeRepository())
    args = argparse.Namespace(db="test.sqlite3", company_id="company-123",
                              research_command="pages", purpose="reserve_transparency")
    cli._run_research(args)
    result = json.loads(capsys.readouterr().out)
    assert result["company_id"] == "company-123"
    assert result["observations"][0]["purpose"] == "reserve_transparency"
    assert result["observations"][0]["review_status"] == "UNREVIEWED"


def test_parser_exposes_research_page_listing():
    args = cli.build_parser().parse_args([
        "research", "company-123", "pages", "--purpose", "redemption"
    ])
    assert args.research_command == "pages"
    assert args.purpose == "redemption"



def test_research_cli_persists_people_as_candidates_only(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_repository", lambda args: FakeRepository())
    monkeypatch.setattr(cli, "discover_public_people", lambda **kwargs: {
        "record_type": "PUBLIC_DECISION_MAKER_CANDIDATES",
        "source_url": kwargs["page_url"],
        "candidates": [{"full_name": "Alex Example"}],
        "persisted": False,
        "qualification_effect": "NONE",
    })
    args = argparse.Namespace(
        db="test.sqlite3", company_id="company-123", research_command="people-fetch",
        url="https://issuer.example/team", persist=True, actor="test-runner",
    )
    cli._run_research(args)
    result = json.loads(capsys.readouterr().out)
    assert result["candidate_records_persisted"] == 1
    assert result["persisted"] is True
    assert result["qualification_effect"] == "NONE"


def test_research_cli_lists_public_people_candidates(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_repository", lambda args: FakeRepository())
    args = argparse.Namespace(
        db="test.sqlite3", company_id="company-123", research_command="people-candidates",
    )
    cli._run_research(args)
    result = json.loads(capsys.readouterr().out)
    assert result["candidates"][0]["review_status"] == "UNREVIEWED"
    assert result["qualification_effect"] == "NONE"


def test_parser_exposes_people_fetch_and_candidate_listing():
    parser = cli.build_parser()
    args = parser.parse_args([
        "research", "company-123", "people-fetch", "--url",
        "https://issuer.example/team", "--persist",
    ])
    assert args.research_command == "people-fetch"
    assert args.persist is True
    args = parser.parse_args(["research", "company-123", "people-candidates"])
    assert args.research_command == "people-candidates"



def test_contact_cli_explicitly_reviews_public_people_candidate(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_repository", lambda args: FakeRepository())
    monkeypatch.setattr(cli, "_authenticated_reviewer", lambda requested=None: "analyst")
    monkeypatch.setattr(cli, "_authenticated_reviewer", lambda requested=None: "analyst")
    args = argparse.Namespace(
        db="test.sqlite3", contact_command="review-candidate", company_id="company-123",
        candidate_id=42, decision="APPROVE_AS_CONTACT", actor="analyst",
        notes="Confirmed from official leadership page",
    )
    cli._run_contacts(args)
    result = json.loads(capsys.readouterr().out)
    assert result["candidate_id"] == 42
    assert result["contact_inserted"] is True
    assert result["qualification_effect"] == "NONE"


def test_parser_exposes_explicit_candidate_review_command():
    args = cli.build_parser().parse_args([
        "contact", "review-candidate", "company-123", "42",
        "--decision", "REJECT", "--actor", "analyst",
    ])
    assert args.contact_command == "review-candidate"
    assert args.candidate_id == 42
    assert args.decision == "REJECT"
