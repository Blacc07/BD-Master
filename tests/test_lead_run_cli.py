import argparse
import json
from pathlib import Path

import pytest

from bd_master import __main__ as cli


class FakeRepository:
    def __init__(self):
        self.saved = []

    def list_submissions(self, pipeline):
        return [{
            "opportunity_id": "qualified-1",
            "company_id": "company-1",
            "pipeline": pipeline or "market_making_hft",
            "status": "QUALIFIED_HIGH",
            "outreach_authorized": False,
        }]

    def list_service_prospect_candidates(self, pipeline, diagnostics=None):
        if diagnostics is not None:
            diagnostics.update({"processing_errors": [], "companies_scanned": 2})
        return [{
            "opportunity_id": "candidate-1",
            "company_id": "company-2",
            "pipeline": pipeline or "crypto_payments",
            "status": "REVIEW_REQUIRED",
            "outreach_authorized": False,
        }]

    def save_service_prospect_opportunities(self, prospects):
        self.saved.extend(prospects)
        return len(prospects)


def _args(tmp_path, **overrides):
    values = {
        "db": str(tmp_path / "leads.sqlite3"),
        "config": "config/sources.toml",
        "pipeline": "market_making_hft",
        "actor": "test-run",
        "max_research_companies": 5,
        "max_corroboration_articles": 3,
        "evaluate_reviewed": False,
        "research_contacts": False,
        "max_contact_companies": 5,
        "export_prospects_jsonl": str(tmp_path / "prospects.jsonl"),
        "export_qualified_jsonl": str(tmp_path / "qualified.jsonl"),
        "include_token_discovery": False,
        "include_company_domain_discovery": False,
        "company_domain_pipeline": None,
        "company_domain_max_candidates": 50,
        "company_domain_max_queries": 6,
        "company_domain_search_results_per_query": 10,
        "export_company_domain_prospects_json": None,
        "export_company_domain_prospects_csv": None,
        "token_discovery_gecko_pages": 0,
        "token_discovery_max_attribution_seeds": 20,
        "token_discovery_max_dex_market_candidates": 20,
        "skip_token_discovery_cex_orderbooks": False,
        "token_discovery_cex_slippage_trade_notional_quote": None,
        "token_discovery_enable_cmc_api": False,
        "token_discovery_enable_dextools_api": False,
        "export_token_research_json": None,
        "export_token_company_prospects_csv": None,
        "include_multichain": False,
        "multichain_network_ids": ["eip155:1", "solana"],
        "multichain_max_candidates": 10,
        "multichain_include_geckoterminal": False,
        "export_multichain_dossiers_jsonl": None,
        "fail_on_error": False,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def test_lead_run_combines_discovery_prospects_and_owner_exports(monkeypatch, tmp_path, capsys):
    repo = FakeRepository()
    calls = []

    def fake_run_cycle(repository, **kwargs):
        calls.append(kwargs)
        return {
            "totals": {"rss_signals_discovered": 12},
            "stages": {"rss_discovery": "COMPLETED"},
            "errors": [],
        }

    monkeypatch.setattr(cli, "_repository", lambda args: repo)
    monkeypatch.setattr(cli, "run_cycle", fake_run_cycle)

    cli._run_lead_run(_args(tmp_path))
    result = json.loads(capsys.readouterr().out)

    assert calls == [{
        "config_path": "config/sources.toml",
        "pipeline": "market_making_hft",
        "persist": True,
        "actor": "test-run",
        "max_research_companies": 5,
        "max_corroboration_articles": 3,
        "evaluate_reviewed": False,
        "autonomous": False,
    }]
    assert result["run_status"] == "COMPLETED"
    assert result["qualified_submission_count"] == 1
    assert result["service_prospect_candidate_count"] == 1
    assert result["opportunity_type_counts"] == {"UNSPECIFIED": 1}
    assert result["opportunity_type_filter"] is None
    assert result["outreach_sent"] is False
    assert result["outreach_authorized"] is False
    assert json.loads((tmp_path / "prospects.jsonl").read_text())["status"] == "REVIEW_REQUIRED"
    assert json.loads((tmp_path / "qualified.jsonl").read_text())["status"] == "QUALIFIED_HIGH"


def test_lead_run_reports_partial_when_discovery_has_errors(monkeypatch, tmp_path, capsys):
    repo = FakeRepository()
    monkeypatch.setattr(cli, "_repository", lambda args: repo)
    monkeypatch.setattr(cli, "run_cycle", lambda *a, **k: {
        "totals": {}, "stages": {}, "errors": ["feed unavailable"],
    })

    cli._run_lead_run(_args(tmp_path, export_prospects_jsonl=None, export_qualified_jsonl=None))
    result = json.loads(capsys.readouterr().out)
    assert result["run_status"] == "PARTIAL"
    assert result["discovery"]["errors"] == ["feed unavailable"]


def test_lead_run_can_fail_after_emitting_complete_report(monkeypatch, tmp_path, capsys):
    repo = FakeRepository()
    monkeypatch.setattr(cli, "_repository", lambda args: repo)
    monkeypatch.setattr(cli, "run_cycle", lambda *a, **k: {
        "totals": {}, "stages": {}, "errors": ["feed unavailable"],
    })

    with pytest.raises(SystemExit) as exc:
        cli._run_lead_run(_args(
            tmp_path, export_prospects_jsonl=None, export_qualified_jsonl=None,
            fail_on_error=True,
        ))
    assert exc.value.code == 2
    assert json.loads(capsys.readouterr().out)["run_status"] == "PARTIAL"


def test_lead_run_parser_exposes_bounded_discovery_and_both_owner_exports():
    args = cli.build_parser().parse_args([
        "lead-run",
        "--pipeline", "crypto_payments",
        "--max-research-companies", "7",
        "--research-contacts",
        "--token-discovery-cex-slippage-trade-notional-quote", "1000",
        "--export-prospects-jsonl", "out/prospects.jsonl",
        "--export-qualified-jsonl", "out/qualified.jsonl",
    ])
    assert args.pipeline == "crypto_payments"
    assert args.max_research_companies == 7
    assert args.research_contacts is True
    assert args.token_discovery_cex_slippage_trade_notional_quote == 1000
    assert args.export_prospects_jsonl == "out/prospects.jsonl"
    assert args.export_qualified_jsonl == "out/qualified.jsonl"
    assert args.include_company_domain_discovery is True
    assert args.company_domain_pipeline is None
    assert args.company_domain_max_candidates == 50
    assert args.company_domain_max_queries == 6
    assert args.company_domain_search_results_per_query == 10
    skipped_domains = cli.build_parser().parse_args([
        "lead-run", "--skip-company-domain-discovery",
    ])
    assert skipped_domains.include_company_domain_discovery is False


def test_lead_run_returns_lead_records_in_stdout_when_no_export_paths_given(monkeypatch, tmp_path, capsys):
    repo = FakeRepository()
    monkeypatch.setattr(cli, "_repository", lambda args: repo)
    monkeypatch.setattr(cli, "run_cycle", lambda *a, **k: {
        "totals": {}, "stages": {}, "errors": [],
    })

    cli._run_lead_run(_args(
        tmp_path, export_prospects_jsonl=None, export_qualified_jsonl=None,
    ))
    result = json.loads(capsys.readouterr().out)
    assert result["service_prospect_candidates"][0]["opportunity_id"] == "candidate-1"
    assert result["qualified_submissions"][0]["opportunity_id"] == "qualified-1"


def test_lead_run_filters_distinct_opportunity_type_before_persist_and_export(monkeypatch, tmp_path, capsys):
    repo = FakeRepository()
    candidates = [
        {
            "opportunity_id": "mm-1", "company_id": "co-1",
            "opportunity_type": "market_making", "status": "REVIEW_REQUIRED",
        },
        {
            "opportunity_id": "hft-1", "company_id": "co-1",
            "opportunity_type": "hft", "status": "REVIEW_REQUIRED",
        },
        {
            "opportunity_id": "dex-1", "company_id": "co-2",
            "opportunity_type": "cex_dex_liquidity", "status": "REVIEW_REQUIRED",
        },
    ]
    repo.list_service_prospect_candidates = lambda pipeline, diagnostics=None: candidates
    monkeypatch.setattr(cli, "_repository", lambda args: repo)
    monkeypatch.setattr(cli, "run_cycle", lambda *a, **k: {
        "totals": {}, "stages": {}, "errors": [],
    })

    cli._run_lead_run(_args(
        tmp_path,
        opportunity_type="hft",
        export_prospects_jsonl=str(tmp_path / "hft.jsonl"),
        export_qualified_jsonl=None,
    ))
    result = json.loads(capsys.readouterr().out)
    exported = [
        json.loads(line)
        for line in (tmp_path / "hft.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert [item["opportunity_type"] for item in exported] == ["hft"]
    assert [item["opportunity_id"] for item in repo.saved] == ["hft-1"]
    assert result["service_prospect_candidate_count"] == 1
    assert result["opportunity_type_filter"] == "hft"
    assert result["opportunity_type_counts"] == {"hft": 1}


def test_lead_run_parser_accepts_each_distinct_opportunity_type():
    for opportunity_type in (
        "hft", "market_making", "cex_dex_liquidity", "crypto_payments_integration",
    ):
        args = cli.build_parser().parse_args([
            "lead-run", "--opportunity-type", opportunity_type,
        ])
        assert args.opportunity_type == opportunity_type


def test_lead_run_integrates_bounded_multichain_research_as_separate_review_queue(
    monkeypatch, tmp_path, capsys,
):
    repo = FakeRepository()
    calls = []
    exported = []

    class FakeMultichainResearch:
        def research_discovered_candidates(self, network_ids, **kwargs):
            calls.append((network_ids, kwargs))
            return {
                "record_type": "MULTICHAIN_TOKEN_RESEARCH_REVIEW_QUEUE",
                "network_ids": network_ids,
                "researched_candidate_count": 1,
                "source_failures": [],
                "geckoterminal_research": {
                    "status": "NOT_REQUESTED",
                    "qualification_effect": "NONE",
                },
                "candidates": [{
                    "commercial_qualification": {
                        "status": "NOT_QUALIFIED",
                        "qualification_usable": False,
                    },
                    "prospect_dossier": {
                        "record_type": "BD_MASTER_PROSPECT_RESEARCH_DOSSIER",
                        "qualification_usable": False,
                    },
                }],
            }

    def fake_export(result, destination):
        exported.append((result, destination))
        return tmp_path / "multichain.jsonl"

    monkeypatch.setattr(cli, "_repository", lambda args: repo)
    monkeypatch.setattr(cli, "run_cycle", lambda *a, **k: {
        "totals": {}, "stages": {}, "errors": [],
    })
    monkeypatch.setattr(cli, "PriorityChainDexResearch", FakeMultichainResearch)
    monkeypatch.setattr(cli, "export_prospect_dossiers", fake_export)

    cli._run_lead_run(_args(
        tmp_path,
        include_multichain=True,
        multichain_network_ids=["eip155:1", "solana"],
        multichain_max_candidates=7,
        export_multichain_dossiers_jsonl=str(tmp_path / "multichain.jsonl"),
        export_prospects_jsonl=None,
        export_qualified_jsonl=None,
    ))
    result = json.loads(capsys.readouterr().out)

    assert calls == [(["eip155:1", "solana"], {"max_candidates": 7})]
    assert len(exported) == 1
    assert result["multichain_research"]["record_type"] == "MULTICHAIN_TOKEN_RESEARCH_REVIEW_QUEUE"
    assert result["multichain_research"]["researched_candidate_count"] == 1
    assert result["multichain_research"]["dossier_export"] == str(tmp_path / "multichain.jsonl")
    assert "candidates" not in result["multichain_research"]
    assert result["qualification_note"].find("not qualified submissions") >= 0
    assert result["outreach_sent"] is False


def test_lead_run_marks_partial_when_multichain_source_fails(monkeypatch, tmp_path, capsys):
    class FailedMultichainResearch:
        def research_discovered_candidates(self, network_ids, **kwargs):
            raise RuntimeError("public DEX source unavailable")

    monkeypatch.setattr(cli, "_repository", lambda args: FakeRepository())
    monkeypatch.setattr(cli, "run_cycle", lambda *a, **k: {
        "totals": {}, "stages": {}, "errors": [],
    })
    monkeypatch.setattr(cli, "PriorityChainDexResearch", FailedMultichainResearch)

    cli._run_lead_run(_args(
        tmp_path,
        include_multichain=True,
        export_prospects_jsonl=None,
        export_qualified_jsonl=None,
    ))
    result = json.loads(capsys.readouterr().out)
    assert result["run_status"] == "PARTIAL"
    assert result["multichain_research"]["status"] == "UNAVAILABLE"
    assert "multichain token research failed: RuntimeError" in result["errors"]


def test_lead_run_parser_includes_multichain_by_default_and_allows_explicit_skip():
    parser = cli.build_parser()
    args = parser.parse_args(["lead-run"])
    assert args.include_multichain is True
    assert args.multichain_max_candidates == 10
    assert len(args.multichain_network_ids) == 13
    skipped = parser.parse_args(["lead-run", "--skip-multichain"])
    assert skipped.include_multichain is False


def test_lead_run_token_discovery_reuses_canonical_cli_with_bounded_safe_defaults(
    monkeypatch, tmp_path,
):
    calls = []

    def fake_main(argv):
        calls.append(argv)
        report_path = Path(argv[argv.index("--output") + 1])
        report_path.write_text(json.dumps({
            "candidate_count": 3,
            "source_status": {"dexscreener_profiles": {"status": "OK"}},
            "safety": {
                "outreach_sent": False,
                "paid_services_required": False,
                "qualification_usable": False,
            },
        }), encoding="utf-8")

    monkeypatch.setattr(cli, "main", fake_main)
    report = cli._run_token_discovery_for_lead_run(_args(tmp_path))
    assert report["candidate_count"] == 3
    assert calls[0][:5] == [
        "token-discovery", "--db", str(tmp_path / "leads.sqlite3"),
        "--gecko-pages", "0",
    ]
    assert "--max-attribution-seeds" in calls[0]
    assert calls[0][calls[0].index("--max-attribution-seeds") + 1] == "20"
    assert calls[0][calls[0].index("--max-dex-market-candidates") + 1] == "20"
    assert "--persist" in calls[0]
    assert "--company-contacts" in calls[0]
    assert "--cex-orderbooks" in calls[0]


def test_lead_run_includes_token_discovery_and_reports_unavailable_sources(
    monkeypatch, tmp_path, capsys,
):
    repo = FakeRepository()
    def fake_main(argv):
        report_path = Path(argv[argv.index("--output") + 1])
        report_path.write_text(json.dumps({
            "candidate_count": 1,
            "source_status": {
                "dexscreener_profiles": {"status": "UNAVAILABLE"},
            },
            "dex_market_research": {
                "source_failures": [{
                    "chain_id": "ethereum",
                    "token_address": "0x" + "a" * 40,
                    "error_type": "Timeout",
                }],
            },
            "safety": {
                "outreach_sent": False,
                "paid_services_required": False,
                "qualification_usable": False,
            },
        }), encoding="utf-8")

    monkeypatch.setattr(cli, "_repository", lambda args: repo)
    monkeypatch.setattr(cli, "run_cycle", lambda *a, **k: {
        "totals": {}, "stages": {}, "errors": [],
    })
    monkeypatch.setattr(cli, "main", fake_main)
    cli._run_lead_run(_args(
        tmp_path, include_token_discovery=True, include_multichain=False,
        export_prospects_jsonl=None, export_qualified_jsonl=None,
    ))
    result = json.loads(capsys.readouterr().out)
    assert result["run_status"] == "PARTIAL"
    assert result["token_discovery"]["candidate_count"] == 1
    assert "token discovery source unavailable: dexscreener_profiles" in result["errors"]
    assert any(error.startswith("DEX market research unavailable for ethereum:0x") for error in result["errors"])


def test_lead_run_parser_includes_token_discovery_by_default_and_allows_skip():
    parser = cli.build_parser()
    args = parser.parse_args(["lead-run"])
    assert args.include_token_discovery is True
    assert args.token_discovery_gecko_pages == 0
    assert args.token_discovery_max_attribution_seeds == 20
    assert args.token_discovery_max_dex_market_candidates == 20
    assert args.skip_token_discovery_cex_orderbooks is False
    skipped = parser.parse_args(["lead-run", "--skip-token-discovery"])
    skip_cex = parser.parse_args(["lead-run", "--skip-token-discovery-cex-orderbooks"])
    assert skip_cex.skip_token_discovery_cex_orderbooks is True
    assert skipped.include_token_discovery is False


def test_company_domain_discovery_helper_runs_bounded_free_search_across_both_pipelines(
    monkeypatch, tmp_path,
):
    calls = []

    def fake_main(argv):
        calls.append(argv)
        report_path = Path(argv[argv.index("--output") + 1])
        report_path.write_text(json.dumps({
            "record_type": "DISCOVERED_COMPANY_DOMAIN_PROSPECTS",
            "company_count": 2,
            "service_buyer_research_candidate_count": 1,
            "service_provider_or_competitor_count": 1,
            "identity_research": {
                "identity_candidates_loaded": 2,
                "company_records_created": 0,
            },
            "contact_research": {"channels_found": 3, "failures": []},
            "service_research": {
                "source_status_counts": {"FETCHED": 4},
                "pages_attempted": 5,
                "pages_fetched": 4,
            },
            "web_search": {"candidate_count": 8, "new_candidates_persisted": 6},
            "domain_research": {
                "researched_count": 6,
                "identity_candidates_found": 2,
                "fetch_failed_count": 0,
            },
            "qualification_effect": "NONE",
            "outreach_sent": False,
        }), encoding="utf-8")

    monkeypatch.setattr(cli, "main", fake_main)
    report = cli._run_company_domain_discovery_for_lead_run(_args(tmp_path))
    assert calls[0][0] == "research-discovered-company-domains"
    assert "--web-search" in calls[0]
    assert "--persist" in calls[0]
    assert calls[0][calls[0].index("--max-queries") + 1] == "6"
    assert calls[0][calls[0].index("--search-results-per-query") + 1] == "10"
    assert "--pipeline" not in calls[0]
    assert report["company_count"] == 2
    assert report["web_search"]["new_candidates_persisted"] == 6
    assert report["domain_research"]["identity_candidates_found"] == 2
    assert report["outreach_sent"] is False


def test_lead_run_integrates_company_domain_discovery_and_surfaces_partial_fetches(
    monkeypatch, tmp_path, capsys,
):
    repo = FakeRepository()
    calls = []

    def fake_main(argv):
        calls.append(argv)
        report_path = Path(argv[argv.index("--output") + 1])
        report_path.write_text(json.dumps({
            "record_type": "DISCOVERED_COMPANY_DOMAIN_PROSPECTS",
            "company_count": 1,
            "service_buyer_research_candidate_count": 1,
            "identity_research": {"identity_candidates_loaded": 1, "company_records_created": 0},
            "contact_research": {"channels_found": 0, "failures": []},
            "service_research": {"source_status_counts": {"UNAVAILABLE": 1}},
            "web_search": {"candidate_count": 2, "new_candidates_persisted": 1},
            "domain_research": {
                "researched_count": 1,
                "identity_candidates_found": 1,
                "fetch_failed_count": 1,
            },
        }), encoding="utf-8")

    monkeypatch.setattr(cli, "_repository", lambda args: repo)
    monkeypatch.setattr(cli, "run_cycle", lambda *a, **k: {
        "totals": {}, "stages": {}, "errors": [],
    })
    monkeypatch.setattr(cli, "main", fake_main)
    cli._run_lead_run(_args(
        tmp_path,
        include_company_domain_discovery=True,
        include_token_discovery=False,
        include_multichain=False,
        export_prospects_jsonl=None,
        export_qualified_jsonl=None,
    ))
    result = json.loads(capsys.readouterr().out)
    assert calls and calls[0][0] == "research-discovered-company-domains"
    assert result["company_domain_discovery"]["company_count"] == 1
    assert result["run_status"] == "PARTIAL"
    assert "company-domain first-party fetch failures: 1" in result["errors"]
    assert "company-domain service research unavailable for 1 source checks" in result["errors"]


def test_lead_run_passes_only_explicit_slippage_notional_to_token_discovery(monkeypatch, tmp_path):
    calls = []

    def fake_main(argv):
        calls.append(argv)
        report_path = Path(argv[argv.index("--output") + 1])
        report_path.write_text(json.dumps({
            "candidate_count": 0,
            "source_status": {},
            "safety": {"outreach_sent": False, "paid_services_required": False, "qualification_usable": False},
        }), encoding="utf-8")

    monkeypatch.setattr(cli, "main", fake_main)
    cli._run_token_discovery_for_lead_run(_args(
        tmp_path, token_discovery_cex_slippage_trade_notional_quote=2500,
    ))
    assert "--cex-slippage-trade-notional-quote" in calls[0]
    assert calls[0][calls[0].index("--cex-slippage-trade-notional-quote") + 1] == "2500"
