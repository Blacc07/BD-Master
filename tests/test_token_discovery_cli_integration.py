from bd_master.__main__ import build_parser


def test_main_cli_exposes_token_discovery_with_safe_defaults():
    args = build_parser().parse_args(["token-discovery"])
    assert args.command == "token-discovery"
    assert args.gecko_pages == 0
    assert args.query == []
    assert args.output is None
    assert args.overwrite is False
    assert args.cex_orderbooks is False
    assert args.attribution_evidence is None
    assert args.company_contacts is False
    assert args.max_attribution_seeds == 20
    assert args.max_dex_market_candidates == 20
    assert args.skip_dex_market_research is False
    assert args.enable_cmc_api is False
    assert args.enable_dextools_api is False
    assert args.max_dex_market_candidates == 20


def test_main_cli_accepts_multiple_token_search_queries():
    args = build_parser().parse_args([
        "token-discovery", "--query", "market maker",
        "--query", "new listing", "--gecko-pages", "2",
    ])
    assert args.query == ["market maker", "new listing"]
    assert args.gecko_pages == 2

def test_main_cli_exposes_persisted_token_review_queue():
    args = build_parser().parse_args(["token-discovery", "--persist", "--db", "research.sqlite3"])
    assert args.persist is True
    assert args.db == "research.sqlite3"

    listing = build_parser().parse_args(["token-candidates", "--limit", "25"])
    assert listing.command == "token-candidates"
    assert listing.limit == 25

    review = build_parser().parse_args(["token-candidates", "set-state", "7", "IN_REVIEW", "--actor", "analyst"])
    assert review.token_candidate_command == "set-state"
    assert review.candidate_id == 7
    assert review.target_state == "IN_REVIEW"


def test_main_cli_exposes_exact_domain_token_company_link():
    args = build_parser().parse_args([
        "token-candidates", "link-company", "7", "company-123",
        "--actor", "reviewer", "--notes", "Official domain confirmed",
    ])
    assert args.command == "token-candidates"
    assert args.token_candidate_command == "link-company"
    assert args.candidate_id == 7
    assert args.company_id == "company-123"
    assert args.actor == "reviewer"


def test_main_cli_exposes_first_party_token_research_and_observations():
    research = build_parser().parse_args([
        "token-candidates", "--db", "research.sqlite3", "research", "12", "--persist",
    ])
    assert research.token_candidate_command == "research"
    assert research.candidate_id == 12
    assert research.persist is True
    assert research.db == "research.sqlite3"

    observations = build_parser().parse_args([
        "token-candidates", "--db", "research.sqlite3", "observations", "--limit", "30",
    ])
    assert observations.token_candidate_command == "observations"
    assert observations.limit == 30



def test_main_cli_exposes_attribution_and_public_company_contact_research():
    args = build_parser().parse_args([
        "token-discovery",
        "--attribution-evidence", "attribution.json",
        "--company-contacts", "--company-seeds", "companies.json",
        "--cex-orderbooks",
    ])
    assert args.attribution_evidence == "attribution.json"
    assert args.company_contacts is True
    assert args.company_seeds == "companies.json"
    assert args.cex_orderbooks is True

def test_main_cli_exposes_company_prospect_csv_export():
    args = build_parser().parse_args([
        "token-discovery", "--company-prospects-csv", "exports/company-prospects.csv",
    ])
    assert args.company_prospects_csv == "exports/company-prospects.csv"

def test_main_cli_exposes_company_payment_research():
    args = build_parser().parse_args([
        "token-discovery", "--company-payment-research",
    ])
    assert args.company_payment_research is True

def test_main_cli_attaches_official_payment_research_to_company_prospect_export(monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace
    from bd_master import __main__ as cli

    class FakeDiscovery:
        def discover(self, **kwargs):
            return SimpleNamespace(
                observed_at="2026-12-30T12:00:00+00:00",
                candidates=[],
                source_status={"dexscreener_profiles": {"status": "OK"}},
            )

    company_report = {
        "companies": [{
            "company_name": "Example Payments",
            "official_website": "https://example.org",
            "company_prospect_status": "ATTRIBUTED_COMPANY_RESEARCH_ONLY",
        }],
        "company_count": 1,
    }
    payment_report = {
        "record_type": "FIRST_PARTY_CRYPTO_PAYMENT_COMPANY_RESEARCH",
        "company_count": 1,
        "companies": [{
            "company_name": "Example Payments",
            "official_website": "https://example.org",
            "payment_provider_candidate": False,
            "potential_crypto_payment_buyer": True,
            "buyer_context_candidate": False,
            "purchase_intent_confirmed": False,
            "qualification_effect": "NONE",
            "qualification_usable": False,
        }],
        "purchase_intent_confirmed": False,
        "qualification_effect": "NONE",
        "qualification_usable": False,
    }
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

    monkeypatch.setattr(cli, "PublicTokenDiscovery", FakeDiscovery)
    monkeypatch.setattr(cli, "PriorityChainDexResearch", FakeDexMarketResearch)
    monkeypatch.setattr(cli, "build_company_prospect_report", lambda *a, **k: company_report)
    calls = []
    def fake_payment_research(companies, **kwargs):
        calls.append((companies, kwargs))
        return payment_report
    monkeypatch.setattr(cli, "research_company_payment_opportunities", fake_payment_research)

    target = tmp_path / "report.json"
    cli.main([
        "token-discovery", "--company-payment-research", "--output", str(target),
    ])
    report = json.loads(target.read_text(encoding="utf-8"))
    assert calls and calls[0][0] == company_report["companies"]
    assert report["company_payment_research"]["company_count"] == 1
    assert report["safety"]["company_payment_research_enabled"] is True
    assert report["safety"]["geckoterminal_enabled"] is False
    assert report["safety"]["coinmarketcap_api_enabled"] is False
    assert report["safety"]["dextools_api_enabled"] is False
    assert report["safety"]["dex_market_research_enabled"] is True
    assert report["dex_market_research"]["record_type"] == "DEX_EXACT_ADDRESS_MARKET_RESEARCH"
    exported_company = report["company_prospects"]["companies"][0]
    assert exported_company["potential_crypto_payment_buyer"] is True
    assert exported_company["crypto_payment_research"]["purchase_intent_confirmed"] is False

def test_company_payment_research_is_enabled_by_default_and_can_be_skipped():
    default_args = build_parser().parse_args(["token-discovery"])
    skipped_args = build_parser().parse_args([
        "token-discovery", "--skip-company-payment-research",
    ])
    assert default_args.company_payment_research is True
    assert skipped_args.company_payment_research is False


def test_token_discovery_parser_allows_gecko_opt_out_and_bounds_company_attribution():
    args = build_parser().parse_args([
        "token-discovery", "--gecko-pages", "0", "--max-attribution-seeds", "17",
    ])
    assert args.gecko_pages == 0
    assert args.max_attribution_seeds == 17
    assert args.enable_cmc_api is False
    assert args.enable_dextools_api is False


def test_token_discovery_parser_requires_explicit_optional_provider_opt_in():
    args = build_parser().parse_args([
        "token-discovery", "--enable-cmc-api", "--enable-dextools-api",
    ])
    assert args.enable_cmc_api is True
    assert args.enable_dextools_api is True


def test_token_discovery_attaches_exact_dex_pool_metrics_before_company_qualification(
    monkeypatch, tmp_path,
):
    import json
    from types import SimpleNamespace
    from bd_master import __main__ as cli

    candidate = {
        "chain_id": "ethereum",
        "token_address": "0x" + "a" * 40,
        "token_name": "Example Token",
        "token_symbol": "EXM",
        "market_observations": {"fdv_usd": 100_000_000},
    }

    class FakeDiscovery:
        def discover(self, **kwargs):
            return SimpleNamespace(
                observed_at="2026-12-31T01:00:00+00:00",
                candidates=[candidate],
                source_status={"dexscreener_profiles": {"status": "OK"}},
            )

    class FakeDexMarketResearch:
        def research_candidate_market_data(self, candidates, *, max_candidates=20):
            assert candidates == [candidate]
            return {
                "record_type": "DEX_EXACT_ADDRESS_MARKET_RESEARCH",
                "candidate_count": 1,
                "supported_candidate_count": 1,
                "researched_candidate_count": 1,
                "source_failures": [],
                "candidates": [{
                    "chain_id": "ethereum",
                    "token_address": candidate["token_address"],
                    "status": "OBSERVED",
                    "observed_at": "2026-12-31T01:00:00+00:00",
                    "source_url": "https://api.dexscreener.com/test",
                    "pair_count": 1,
                    "primary_pair": {
                        "dex_id": "uniswap",
                        "pair_address": "0x" + "b" * 40,
                        "pair_url": "https://dexscreener.com/ethereum/pool",
                        "liquidity_usd": 100_000,
                        "volume_24h_usd": 900_000,
                    },
                    "source_failure": None,
                    "qualification_effect": "NONE",
                    "aggregation_policy": "Highest-liquidity individual pool only; no cross-pool sums.",
                }],
                "qualification_effect": "NONE",
            }

    captured = {}
    def fake_company_report(candidates, company_contact_reports=None, **kwargs):
        captured["candidate"] = candidates[0]
        return {"companies": [], "company_count": 0}

    monkeypatch.setattr(cli, "PublicTokenDiscovery", FakeDiscovery)
    monkeypatch.setattr(cli, "PriorityChainDexResearch", FakeDexMarketResearch)
    monkeypatch.setattr(cli, "build_company_prospect_report", fake_company_report)

    target = tmp_path / "integrated-token-research.json"
    cli.main(["token-discovery", "--output", str(target)])
    report = json.loads(target.read_text(encoding="utf-8"))
    assessed = captured["candidate"]["market_gap_assessment"]
    assert captured["candidate"]["market_observations"]["dex_pool_liquidity_usd"] == 100_000
    assert captured["candidate"]["market_observations"]["dex_pool_volume_24h_usd"] == 900_000
    assert assessed["automated_prospect_decision"]["status"] == "AUTO_QUALIFIED_PROSPECT"
    assert assessed["automated_prospect_decision"]["human_review_required"] is False
    assert assessed["automated_prospect_decision"]["purchase_intent_confirmed"] is False
    assert report["dex_market_research"]["researched_candidate_count"] == 1
    assert report["dex_market_candidates_enriched"] == 1
