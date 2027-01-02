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
    assert args.max_project_research_candidates == 20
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
    assert calls[0][1]["max_candidates"] == 20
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


def test_basket_mode_processes_twenty_then_remaining_five_then_refills_when_empty(monkeypatch, tmp_path):
    discovery_calls = []
    research_batches = []
    discovery_generation = {"value": 0}

    def make_candidate(index):
        return {
            "token_name": f"Project {index}",
            "token_symbol": f"P{index}",
            "chain_id": "eip155:1",
            "token_address": "0x" + f"{index:040x}",
            "links": [{"type": "telegram", "url": f"https://t.me/project{index}"}],
            "market_observations": {"liquidity_usd": 1000},
        }

    class FakeDiscovery:
        def discover(self, **kwargs):
            discovery_calls.append(kwargs)
            generation = discovery_generation["value"]
            discovery_generation["value"] += 1
            start = generation * 100
            candidates = [make_candidate(start + index) for index in range(25)]
            return SimpleNamespace(
                observed_at=f"2026-12-31T{10 + generation:02d}:00:00+00:00",
                candidates=candidates,
                source_status={"fake_source": {"status": "OK"}},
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

    def fake_project_research(candidates, **kwargs):
        research_batches.append([item["token_address"] for item in candidates])
        projects = [{
            "chain_id": item["chain_id"],
            "token_address": item["token_address"],
            "prospect_status": "NO_SERVICE_RELEVANT_WEAKNESS_FOUND",
        } for item in candidates]
        return {
            "record_type": "TOKEN_PROJECT_PROSPECT_RESEARCH",
            "prospect_count": 0,
            "projects_researched": len(projects),
            "projects": projects,
            "prospects": [],
            "safety": {"qualification_usable": False, "outreach_sent": False},
        }

    monkeypatch.setattr(cli, "PublicTokenDiscovery", FakeDiscovery)
    monkeypatch.setattr(cli, "PriorityChainDexResearch", FakeDexMarketResearch)
    monkeypatch.setattr(cli, "research_token_project_prospects", fake_project_research)

    db = tmp_path / "basket.sqlite3"
    for run_number, expected_researched, expected_pending in (
        (1, 20, 5),
        (2, 5, 0),
        (3, 20, 5),
    ):
        target = tmp_path / f"basket-run-{run_number}.json"
        cli.main([
            "token-discovery", "--basket", "--persist", "--db", str(db),
            "--max-project-research-candidates", "20",
            "--output", str(target),
        ])
        report = json.loads(target.read_text(encoding="utf-8"))
        assert report["token_project_prospect_research"]["projects_researched"] == expected_researched
        assert report["enrichment_queue"]["claimed_count"] == expected_researched
        assert report["enrichment_queue"]["pending_remaining"] == expected_pending

    assert len(discovery_calls) == 2
    assert [len(batch) for batch in research_batches] == [20, 5, 20]
    assert len(set(research_batches[0] + research_batches[1])) == 25
    assert set(research_batches[0] + research_batches[1]).isdisjoint(research_batches[2])


def test_basket_mode_requires_persistence(tmp_path):
    import pytest

    with pytest.raises(SystemExit) as error:
        cli.main(["token-discovery", "--basket", "--db", str(tmp_path / "basket.sqlite3")])
    assert error.value.code == 2


def test_dex_market_research_join_is_case_insensitive_for_evm_addresses_and_merges_links():
    candidate = {
        "chain_id": "ethereum",
        "token_address": "0xAbCd000000000000000000000000000000000000",
        "links": [{"type": "telegram", "url": "https://t.me/existing"}],
        "market_observations": {},
    }
    market_report = {
        "candidates": [{
            "chain_id": "ethereum",
            "token_address": "0xabcd000000000000000000000000000000000000",
            "status": "OBSERVED",
            "observed_at": "2027-01-01T00:00:00+00:00",
            "source_url": "https://api.dexscreener.com/token-pairs/v1/ethereum/token",
            "pair_count": 1,
            "primary_pair": {
                "liquidity_usd": 1000, "volume_24h_usd": 5000,
                "pair_url": "https://dexscreener.com/ethereum/pair",
                "pair_address": "0x" + "b" * 40, "dex_id": "uniswap",
            },
            "project_links": [
                {"type": "web", "url": "https://project.example"},
                {"type": "telegram", "handle": "projectchat"},
            ],
        }],
    }
    assert cli._attach_dex_market_research_to_token_candidates([candidate], market_report) == 1
    assert candidate["dex_market_research"]["status"] == "OBSERVED"
    assert {"type": "web", "url": "https://project.example"} in candidate["links"]
    assert {"type": "telegram", "handle": "projectchat"} in candidate["links"]
    assert candidate["market_observations"]["dex_pool_liquidity_usd"] == 1000



def test_market_history_collection_persists_exact_asset_snapshots_before_loading(monkeypatch, tmp_path):
    candidate = {
        "chain_id": "eip155:1",
        "token_address": "0x" + "c" * 40,
    }
    history_rows = [{"metric_name": "dex_volume_24h_usd", "metric_value": "100"}]

    class FakeRepository:
        def __init__(self):
            self.reads = []

        def list_market_observations(self, *, network_id, asset_identifier, limit):
            self.reads.append((network_id, asset_identifier, limit))
            return history_rows

    repository = FakeRepository()
    provider = object()
    collected = []

    class CollectionResult:
        collected_count = 3
        saved_observation_ids = (1, 2, 3)
        failed_requests = ()

    monkeypatch.setattr(cli, "_repository", lambda args: repository)
    monkeypatch.setattr(cli, "DexScreenerMarketDataProvider", lambda: provider)

    def fake_collect(repo, providers, requests, *, max_requests):
        collected.append((repo, providers, requests, max_requests))
        return CollectionResult()

    monkeypatch.setattr(cli, "collect_market_snapshots", fake_collect)
    args = SimpleNamespace(db=str(tmp_path / "state.sqlite3"), persist=True)

    history, status, collection = cli._load_token_market_history(args, [candidate, candidate])

    assert status == "AVAILABLE"
    assert history == {f"eip155:1|{candidate['token_address']}": history_rows}
    assert repository.reads == [("eip155:1", candidate["token_address"], 5000)]
    assert len(collected) == 1
    assert collected[0][0] is repository
    assert collected[0][1] == [provider]
    assert len(collected[0][2]) == 1
    assert collected[0][3] == 1
    assert collection["status"] == "COMPLETED"
    assert collection["requested_count"] == 1
    assert collection["collected_count"] == 3
    assert collection["saved_count"] == 3


def test_market_history_collection_does_not_persist_in_dry_run(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(cli, "collect_market_snapshots", lambda *args, **kwargs: calls.append(args))
    args = SimpleNamespace(db=str(tmp_path / "missing.sqlite3"), persist=False)

    history, status, collection = cli._load_token_market_history(args, [{
        "chain_id": "eip155:1", "token_address": "0x" + "d" * 40,
    }])

    assert history == {}
    assert status == "DATABASE_NOT_AVAILABLE"
    assert collection["status"] == "NOT_REQUESTED"
    assert calls == []



def test_market_history_collection_normalizes_discovery_chain_slugs(monkeypatch, tmp_path):
    candidate = {
        "chain_id": "ethereum",
        "token_address": "0x" + "e" * 40,
    }
    requested = []

    class FakeRepository:
        def list_market_observations(self, *, network_id, asset_identifier, limit):
            requested.append(("read", network_id, asset_identifier))
            return [{"network_id": network_id, "asset_identifier": asset_identifier}]

    repository = FakeRepository()

    class CollectionResult:
        collected_count = 0
        saved_observation_ids = ()
        failed_requests = ()

    def fake_collect(repo, providers, requests, *, max_requests):
        requested.append(("collect", requests[0].network_id, requests[0].asset_identifier))
        return CollectionResult()

    monkeypatch.setattr(cli, "_repository", lambda args: repository)
    monkeypatch.setattr(cli, "DexScreenerMarketDataProvider", lambda: object())
    monkeypatch.setattr(cli, "collect_market_snapshots", fake_collect)
    args = SimpleNamespace(db=str(tmp_path / "state.sqlite3"), persist=True)

    history, status, collection = cli._load_token_market_history(args, [candidate])

    assert status == "AVAILABLE"
    assert list(history) == [f"eip155:1|{candidate['token_address']}"]
    assert requested == [
        ("collect", "eip155:1", candidate["token_address"]),
        ("read", "eip155:1", candidate["token_address"]),
    ]



def test_market_history_collection_enriches_candidate_links_from_exact_pair_metadata(monkeypatch, tmp_path):
    candidate = {"chain_id": "eip155:1", "token_address": "0x" + "f" * 40}
    source_url = "https://api.dexscreener.com/token-pairs/v1/ethereum/" + candidate["token_address"]

    class FakeRepository:
        def list_market_observations(self, *, network_id, asset_identifier, limit):
            return [{"network_id": network_id, "asset_identifier": asset_identifier}]

    class FakeProvider:
        def __init__(self):
            self.link_metadata_by_asset = {
                ("eip155:1", candidate["token_address"]): {
                    "source_url": source_url,
                    "links": [{
                        "type": "website", "url": "https://project.example",
                        "source_url": source_url, "source_type": "DEXSCREENER_TOKEN_PAIR_METADATA",
                    }, {
                        "type": "telegram", "handle": "projectchat",
                        "source_url": source_url, "source_type": "DEXSCREENER_TOKEN_PAIR_METADATA",
                    }],
                },
            }

    class CollectionResult:
        collected_count = 1
        saved_observation_ids = (1,)
        failed_requests = ()

    monkeypatch.setattr(cli, "_repository", lambda args: FakeRepository())
    monkeypatch.setattr(cli, "DexScreenerMarketDataProvider", FakeProvider)
    monkeypatch.setattr(cli, "collect_market_snapshots", lambda *args, **kwargs: CollectionResult())
    args = SimpleNamespace(db=str(tmp_path / "state.sqlite3"), persist=True)

    history, status, collection = cli._load_token_market_history(args, [candidate])

    assert status == "AVAILABLE"
    assert len(history) == 1
    assert {item["type"] for item in candidate["links"]} == {"website", "telegram"}
    assert candidate["source_urls"] == [source_url]
    assert collection["link_candidates_enriched"] == 1
