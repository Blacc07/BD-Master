import json
from decimal import Decimal
from argparse import Namespace
from types import SimpleNamespace

from bd_master import __main__ as cli
from bd_master.research.market_data import MarketObservation


def _observation():
    return MarketObservation(
        network_id="eip155:1",
        asset_identifier="0x" + "a" * 40,
        venue_id="dex:uniswap:" + "b" * 40,
        metric_name="dex_pool_liquidity_usd",
        value=1234.5,
        unit="USD",
        period_start=None,
        period_end="2026-12-29T12:00:00+00:00",
        provider_id="dexscreener",
        source_url="https://api.dexscreener.com/token-pairs/v1/ethereum/token",
        retrieved_at="2026-12-29T12:00:00+00:00",
        verification_status="UNVERIFIED",
        methodology="provider snapshot",
    )


def test_multichain_snapshot_dry_run_never_initializes_or_persists_database(monkeypatch, capsys):
    class Provider:
        def fetch_observations(self, network_id, asset_identifier):
            assert network_id == "eip155:1"
            assert asset_identifier == "0x" + "a" * 40
            return [_observation()]

    monkeypatch.setattr(cli, "DexScreenerMarketDataProvider", Provider)
    monkeypatch.setattr(
        cli, "_repository",
        lambda args: (_ for _ in ()).throw(AssertionError("dry-run must not open the database")),
    )
    cli._run_multichain(Namespace(
        multichain_command="snapshot",
        network_id="eip155:1",
        asset_id="0x" + "a" * 40,
        db="must-not-be-created.sqlite3",
        dry_run=True,
    ))
    result = json.loads(capsys.readouterr().out)
    assert result["dry_run"] is True
    assert result["saved_observation_ids"] == []
    assert result["qualification_effect"] == "NONE"
    assert result["observations"][0]["value"] == 1234.5


def test_multichain_snapshot_parser_requires_exact_network_and_asset():
    parser = cli.build_parser()
    args = parser.parse_args([
        "multichain", "snapshot",
        "--network-id", "eip155:1",
        "--asset-id", "0x" + "a" * 40,
        "--dry-run",
    ])
    assert args.command == "multichain"
    assert args.multichain_command == "snapshot"
    assert args.network_id == "eip155:1"
    assert args.dry_run is True


def test_multichain_discovery_parser_accepts_only_priority_networks():
    parser = cli.build_parser()
    args = parser.parse_args([
        "multichain", "discover",
        "--network-ids", "eip155:1", "solana", "hyperliquid",
        "--profiles-only",
    ])
    assert args.network_ids == ["eip155:1", "solana", "hyperliquid"]
    assert args.profiles_only is True


def test_multichain_snapshot_persists_only_through_bounded_collector(monkeypatch, capsys):
    calls = []
    class Provider:
        def fetch_observations(self, network_id, asset_identifier):
            calls.append((network_id, asset_identifier))
            return [_observation()]

    repository = object()
    collector_calls = []
    monkeypatch.setattr(cli, "DexScreenerMarketDataProvider", Provider)
    monkeypatch.setattr(cli, "_repository", lambda args: repository)

    def collect(repo, providers, requests, *, max_requests):
        collector_calls.append((repo, providers[0], requests, max_requests))
        return SimpleNamespace(
            collected_count=1, saved_observation_ids=(42,), failed_requests=(),
        )

    monkeypatch.setattr(cli, "collect_market_snapshots", collect)
    cli._run_multichain(Namespace(
        multichain_command="snapshot",
        network_id="eip155:1",
        asset_id="0x" + "a" * 40,
        db="bd_master.sqlite3",
        dry_run=False,
    ))
    result = json.loads(capsys.readouterr().out)
    assert collector_calls[0][0] is repository
    assert collector_calls[0][2][0].provider_id == "dexscreener"
    assert collector_calls[0][2][0].network_id == "eip155:1"
    assert collector_calls[0][3] == 1
    assert result["saved_observation_ids"] == [42]
    assert result["qualification_effect"] == "NONE"
    assert len(calls) == 1


def test_geckoterminal_pool_discovery_parser_is_explicit_and_rate_bounded():
    parser = cli.build_parser()
    args = parser.parse_args([
        "multichain", "pool-discover",
        "--network-ids", "eip155:1", "solana",
        "--include-trending",
    ])
    assert args.multichain_command == "pool-discover"
    assert args.network_ids == ["eip155:1", "solana"]
    assert args.include_trending is True
    assert args.max_networks == 3


def test_geckoterminal_pool_discovery_cli_returns_unqualified_candidates(monkeypatch, capsys):
    class Research:
        def discover_geckoterminal_pools(self, network_ids, *, include_trending, max_networks):
            assert network_ids == ["eip155:1"]
            assert include_trending is False
            assert max_networks == 3
            return {
                "candidate_count": 1,
                "candidates": [{
                    "pool_address": "0xpool",
                    "qualification_status": "REVIEW_REQUIRED",
                    "commercial_buying_intent": False,
                }],
            }

    monkeypatch.setattr(cli, "PriorityChainDexResearch", Research)
    cli._run_multichain(Namespace(
        multichain_command="pool-discover",
        network_ids=["eip155:1"],
        include_trending=False,
        max_networks=3,
    ))
    result = json.loads(capsys.readouterr().out)
    assert result["candidate_count"] == 1
    assert result["candidates"][0]["commercial_buying_intent"] is False


def test_multichain_research_parser_bounds_candidate_market_lookups():
    parser = cli.build_parser()
    args = parser.parse_args([
        "multichain", "research",
        "--network-ids", "eip155:1", "solana",
        "--max-candidates", "12",
    ])
    assert args.multichain_command == "research"
    assert args.network_ids == ["eip155:1", "solana"]
    assert args.max_candidates == 12


def test_multichain_research_cli_returns_review_queue_not_qualified_leads(monkeypatch, capsys):
    class Research:
        def research_discovered_candidates(self, network_ids, *, include_boosts, max_candidates):
            assert network_ids == ["eip155:1"]
            assert include_boosts is True
            assert max_candidates == 5
            return {
                "record_type": "MULTICHAIN_TOKEN_RESEARCH_REVIEW_QUEUE",
                "researched_candidate_count": 1,
                "candidates": [{
                    "identity_research": {"status": "UNVERIFIED"},
                    "commercial_qualification": {
                        "status": "NOT_QUALIFIED",
                        "qualification_usable": False,
                    },
                }],
            }

    monkeypatch.setattr(cli, "PriorityChainDexResearch", Research)
    cli._run_multichain(Namespace(
        multichain_command="research",
        network_ids=["eip155:1"],
        profiles_only=False,
        max_candidates=5,
    ))
    result = json.loads(capsys.readouterr().out)
    assert result["record_type"] == "MULTICHAIN_TOKEN_RESEARCH_REVIEW_QUEUE"
    assert result["candidates"][0]["commercial_qualification"]["status"] == "NOT_QUALIFIED"


def test_multichain_research_exports_review_only_dossiers_when_requested(monkeypatch, capsys, tmp_path):
    exported = []
    class Research:
        def research_discovered_candidates(self, network_ids, *, include_boosts, max_candidates):
            return {
                "record_type": "MULTICHAIN_TOKEN_RESEARCH_REVIEW_QUEUE",
                "candidates": [{
                    "prospect_dossier": {
                        "record_type": "BD_MASTER_PROSPECT_RESEARCH_DOSSIER",
                        "lead_status": "RESEARCH_ONLY_REVIEW_REQUIRED",
                        "qualification_usable": False,
                    }
                }],
            }

    def export(result, destination):
        exported.append((result, destination))
        return tmp_path / "dossiers.jsonl"

    monkeypatch.setattr(cli, "PriorityChainDexResearch", Research)
    monkeypatch.setattr(cli, "export_prospect_dossiers", export)
    cli._run_multichain(Namespace(
        multichain_command="research",
        network_ids=["eip155:1"],
        profiles_only=False,
        max_candidates=5,
        export_dossiers_jsonl=str(tmp_path / "requested.jsonl"),
    ))
    output = json.loads(capsys.readouterr().out)
    assert len(exported) == 1
    assert output["dossier_export"] == str(tmp_path / "dossiers.jsonl")


def test_multichain_research_parser_accepts_review_dossier_export_path():
    parser = cli.build_parser()
    args = parser.parse_args([
        "multichain", "research",
        "--network-ids", "eip155:1",
        "--export-dossiers-jsonl", "out/prospects.jsonl",
    ])
    assert args.export_dossiers_jsonl == "out/prospects.jsonl"



def test_multichain_research_cli_serializes_decimal_market_values(monkeypatch, capsys, tmp_path):
    class Research:
        def research_discovered_candidates(self, network_ids, *, include_boosts, max_candidates):
            return {
                "record_type": "MULTICHAIN_TOKEN_RESEARCH_REVIEW_QUEUE",
                "researched_candidate_count": 1,
                "candidates": [{
                    "market_observations": {
                        "liquidity_usd": Decimal("123456789.123456789000000001")
                    }
                }],
            }

    monkeypatch.setattr(cli, "PriorityChainDexResearch", Research)
    cli._run_multichain(Namespace(
        multichain_command="research",
        network_ids=["eip155:1"],
        profiles_only=False,
        max_candidates=5,
        export_dossiers_jsonl=None,
    ))
    result = json.loads(capsys.readouterr().out)
    assert result["candidates"][0]["market_observations"]["liquidity_usd"] == "123456789.123456789000000001"
