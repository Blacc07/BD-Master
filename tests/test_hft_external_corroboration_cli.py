import json

from bd_master import __main__ as cli


class FakeRepository:
    def __init__(self):
        self.saved = []

    def get_company(self, company_id):
        return {
            "company_id": company_id,
            "name": "Example Markets",
            "website": "https://company.example.com",
        }

    def list_hft_external_corroboration(self, company_id):
        return []

    def list_company_discovery_signals(self, company_id):
        return [{
            "article_url": "https://industry.example.net/story/example-markets",
            "published_at": "2026-12-22T09:00:00Z",
        }]

    def save_hft_external_corroboration(self, company_id, candidate, actor):
        self.saved.append((company_id, candidate, actor))
        return 7


def test_hft_corroboration_cli_fetches_and_persists_nonqualifying_candidates(monkeypatch, capsys):
    repo = FakeRepository()
    monkeypatch.setattr(cli, "_repository", lambda args: repo)
    monkeypatch.setattr(cli, "inspect_first_party_page", lambda official, url, purpose: {
        "source_url": url,
        "page_title": "Example Markets provides market making",
        "text": "Example Markets provides market making for institutional venues.",
        "retrieved_at": "2026-12-23T10:00:00Z",
    })
    args = type("Args", (), {
        "db": "test.sqlite3",
        "company_id": "company-1",
        "research_command": "hft-corroborate",
        "max_articles": 5,
        "persist": True,
        "actor": "test-runner",
    })()
    cli._run_research(args)
    result = json.loads(capsys.readouterr().out)
    assert result["persisted"] is True
    assert result["qualification_usable"] is False
    assert result["candidates"][0]["corroboration_id"] == 7
    assert repo.saved[0][2] == "test-runner"


def test_hft_corroboration_cli_lists_saved_candidates(monkeypatch, capsys):
    class ListingRepository(FakeRepository):
        def list_hft_external_corroboration(self, company_id):
            return [{"corroboration_id": 3, "review_status": "UNREVIEWED"}]

    monkeypatch.setattr(cli, "_repository", lambda args: ListingRepository())
    args = type("Args", (), {
        "db": "test.sqlite3",
        "company_id": "company-1",
        "research_command": "hft-corroboration",
    })()
    cli._run_research(args)
    result = json.loads(capsys.readouterr().out)
    assert result["candidates"][0]["corroboration_id"] == 3
    assert result["qualification_usable"] is False


def test_parser_exposes_hft_external_corroboration_commands():
    parser = cli.build_parser()
    args = parser.parse_args([
        "research", "company-1", "hft-corroborate",
        "--max-articles", "8", "--persist",
    ])
    assert args.research_command == "hft-corroborate"
    assert args.max_articles == 8
    assert args.persist is True
    args = parser.parse_args(["research", "company-1", "hft-corroboration"])
    assert args.research_command == "hft-corroboration"
