import json
from decimal import Decimal
from types import SimpleNamespace

from bd_master.__main__ import build_parser
from bd_master import __main__ as cli


def test_token_discovery_cli_has_safe_free_defaults_and_no_identity_stage():
    args = build_parser().parse_args(["token-discovery"])
    assert args.command == "token-discovery"
    assert args.gecko_pages == 0
    assert args.query == []
    assert args.cex_orderbooks is False
    assert args.max_dex_market_candidates == 20
    assert args.max_project_research_candidates == 150
    assert args.enable_cmc_api is False
    assert args.enable_dextools_api is False
    assert not hasattr(args, "attribution_evidence")
    assert not hasattr(args, "company_seeds")
    assert not hasattr(args, "company_contacts")
    assert not hasattr(args, "max_attribution_seeds")


def test_token_discovery_accepts_multiple_free_discovery_queries():
    args = build_parser().parse_args([
        "token-discovery", "--query", "market maker",
        "--query", "new listing", "--gecko-pages", "2",
    ])
    assert args.query == ["market maker", "new listing"]
    assert args.gecko_pages == 2


def test_token_discovery_runs_project_research_without_company_identity(monkeypatch, tmp_path):
    candidate = {
        "token_name": "Example Protocol",
        "token_symbol": "EXM",
        "chain_id": "eip155:1",
        "token_address": "0x" + "a" * 40,
        "project_url": "https://example.org",
        "market_observations": {"market_cap_usd": Decimal("10000000.125000000000000001")},
    }

    class FakeDiscovery:
        def discover(self, **kwargs):
            return SimpleNamespace(
                observed_at="2026-12-31T12:00:00+00:00",
                candidates=[candidate],
                source_status={"dexscreener_profiles": {"status": "OK"}},
            )

    class FakeDexMarketResearch:
        def research_candidate_market_data(self, candidates, *, max_candidates=20):
            return {
                "record_type": "DEX_EXACT_ADDRESS_MARKET_RESEARCH",
                "candidate_count": len(candidates),
                "supported_candidate_count": 0,
                "researched_candidate_count": 0,
                "source_failures": [],
                "candidates": [],
                "qualification_effect": "NONE",
            }

    project_report = {
        "record_type": "TOKEN_PROJECT_PROSPECT_RESEARCH",
        "prospect_count": 1,
        "projects_researched": 1,
        "prospects": [{"project_name": "Example Protocol"}],
        "safety": {
            "legal_entity_identity_required": False,
            "token_to_company_attribution_required": False,
            "qualification_usable": False,
            "outreach_sent": False,
        },
    }
    calls = []
    def fake_project_research(candidates, **kwargs):
        calls.append((candidates, kwargs))
        return project_report

    monkeypatch.setattr(cli, "PublicTokenDiscovery", FakeDiscovery)
    monkeypatch.setattr(cli, "PriorityChainDexResearch", FakeDexMarketResearch)
    monkeypatch.setattr(cli, "research_token_project_prospects", fake_project_research)

    target = tmp_path / "project-prospects.json"
    cli.main(["token-discovery", "--output", str(target)])
    report = json.loads(target.read_text(encoding="utf-8"))

    assert calls and calls[0][0] == [candidate]
    assert calls[0][1]["max_candidates"] == 150
    assert report["token_project_prospect_research"]["prospect_count"] == 1
    assert report["candidates"][0]["market_observations"]["market_cap_usd"] == "10000000.125000000000000001"
    assert report["safety"]["legal_entity_identity_required"] is False
    assert report["safety"]["token_to_company_attribution_required"] is False
    assert "token_company_attribution" not in report
    assert "company_prospects" not in report


def test_token_discovery_does_not_research_contacts_for_company_identity(monkeypatch, tmp_path):
    candidate = {
        "token_name": "No Official Website",
        "token_symbol": "NOW",
        "chain_id": "eip155:1",
        "token_address": "0x" + "b" * 40,
        "project_url": None,
    }

    class FakeDiscovery:
        def discover(self, **kwargs):
            return SimpleNamespace(
                observed_at="2026-12-31T12:00:00+00:00",
                candidates=[candidate],
                source_status={"dexscreener_profiles": {"status": "OK"}},
            )

    class FakeDexMarketResearch:
        def research_candidate_market_data(self, candidates, *, max_candidates=20):
            return {"record_type": "DEX_EXACT_ADDRESS_MARKET_RESEARCH",
                    "candidate_count": 1, "researched_candidate_count": 0,
                    "source_failures": [], "candidates": [], "qualification_effect": "NONE"}

    monkeypatch.setattr(cli, "PublicTokenDiscovery", FakeDiscovery)
    monkeypatch.setattr(cli, "PriorityChainDexResearch", FakeDexMarketResearch)
    monkeypatch.setattr(cli, "research_token_project_prospects", lambda *a, **k: {
        "record_type": "TOKEN_PROJECT_PROSPECT_RESEARCH",
        "prospect_count": 0, "projects_researched": 0, "prospects": [],
        "safety": {"legal_entity_identity_required": False,
                   "token_to_company_attribution_required": False,
                   "qualification_usable": False, "outreach_sent": False},
    })
    target = tmp_path / "empty.json"
    cli.main(["token-discovery", "--output", str(target)])
    report = json.loads(target.read_text(encoding="utf-8"))
    assert report["token_project_prospect_research"]["prospect_count"] == 0
