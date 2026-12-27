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
        "published_at": "2026-12-22T09:00:00+00:00",
    })
    args = type("Args", (), {
        "db": "test.sqlite3",
        "company_id": "company-1",
        "research_command": "hft-corroborate",
        "max_articles": 5,
        "persist": True,
        "actor": "research_automation",
    })()
    cli._run_research(args)
    result = json.loads(capsys.readouterr().out)
    assert result["persisted"] is True
    assert result["qualification_usable"] is False
    assert result["candidates"][0]["candidate"]["freshness"] == "FRESH"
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


def test_hft_corroboration_review_cli_passes_explicit_attestations(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_authenticated_reviewer", lambda requested=None: "analyst-1")
    class ReviewRepository(FakeRepository):
        def review_hft_external_corroboration(self, company_id, candidate_id, decision, reviewer, **kwargs):
            self.review = (company_id, candidate_id, decision, reviewer, kwargs)
            return {"review_id": 4, "corroboration_id": candidate_id, "decision": decision}

    repo = ReviewRepository()
    monkeypatch.setattr(cli, "_repository", lambda args: repo)
    args = type("Args", (), {
        "db": "test.sqlite3",
        "company_id": "company-1",
        "research_command": "hft-review-corroboration",
        "corroboration_id": 7,
        "decision": "APPROVE_AS_EVIDENCE",
        "reviewer": "analyst-1",
        "claim_category": "MARKET_MAKING",
        "metric_name": "liquidity_and_trading_activity",
        "metric_value": 82,
        "method": "Analyst scoring rubric",
        "evidence_confidence": 0.9,
        "confirm_company_attribution": True,
        "confirm_activity_claim_attribution": True,
        "confirm_independent_publisher": True,
        "notes": "Publisher and company checked.",
    })()
    cli._run_research(args)
    result = json.loads(capsys.readouterr().out)
    assert result["decision"] == "APPROVE_AS_EVIDENCE"
    assert repo.review[1] == 7
    assert repo.review[4]["company_attribution_confirmed"] is True
    assert repo.review[4]["activity_claim_attribution_confirmed"] is True
    assert repo.review[4]["independent_publisher_confirmed"] is True


def test_parser_exposes_hft_corroboration_review_command():
    parser = cli.build_parser()
    args = parser.parse_args([
        "research", "company-1", "hft-review-corroboration", "7",
        "--decision", "APPROVE_AS_EVIDENCE", "--reviewer", "analyst-1",
        "--claim-category", "MARKET_MAKING",
        "--metric-name", "liquidity_and_trading_activity",
        "--metric-value", "82", "--method", "Analyst rubric",
        "--evidence-confidence", "0.9",
        "--confirm-company-attribution", "--confirm-activity-claim-attribution",
        "--confirm-independent-publisher",
    ])
    assert args.research_command == "hft-review-corroboration"
    assert args.corroboration_id == 7
    assert args.confirm_independent_publisher is True



def test_hft_corroboration_does_not_use_rss_feed_date_as_article_date(monkeypatch, capsys):
    repo = FakeRepository()
    monkeypatch.setattr(cli, "_repository", lambda args: repo)
    monkeypatch.setattr(cli, "inspect_first_party_page", lambda official, url, purpose: {
        "source_url": url,
        "page_title": "Example Markets provides market making",
        "text": "Example Markets provides market making for institutional venues.",
        "retrieved_at": "2026-12-23T10:00:00Z",
        "published_at": None,
    })
    args = type("Args", (), {
        "db": "test.sqlite3",
        "company_id": "company-1",
        "research_command": "hft-corroborate",
        "max_articles": 5,
        "persist": True,
        "actor": "research_automation",
    })()
    cli._run_research(args)
    result = json.loads(capsys.readouterr().out)
    candidate = result["candidates"][0]["candidate"]
    assert candidate["freshness"] == "UNKNOWN"
    assert candidate["status"] == "PUBLICATION_DATE_UNKNOWN"
    assert candidate["activity_claims"] == []
