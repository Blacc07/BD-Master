from bd_master import token_discovery_cli as cli


def test_standalone_token_discovery_parser_defaults_to_bounded_exact_market_research():
    args = cli.build_parser().parse_args([])
    assert args.gecko_pages == 0
    assert args.max_attribution_seeds == 20
    assert args.max_dex_market_candidates == 20
    assert args.skip_dex_market_research is False
    assert args.enable_cmc_api is False
    assert args.enable_dextools_api is False


def test_standalone_cli_attaches_pool_metrics_without_project_volume_substitution():
    candidate = {
        "chain_id": "ethereum",
        "token_address": "0x" + "a" * 40,
        "market_observations": {"fdv_usd": 500_000_000},
    }
    report = {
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
                "volume_24h_usd": 800_000,
            },
            "qualification_effect": "NONE",
        }],
    }
    attached = cli.attach_dex_market_research([candidate], report)
    assert attached == 1
    assert candidate["market_observations"]["dex_pool_liquidity_usd"] == 100_000
    assert candidate["market_observations"]["dex_pool_volume_24h_usd"] == 800_000
    assert candidate["market_gap_assessment"]["automated_prospect_decision"]["status"] == "AUTO_QUALIFIED_PROSPECT"
    assert candidate["market_gap_assessment"]["automated_prospect_decision"]["human_review_required"] is False
    assert candidate["market_gap_assessment"]["metrics_used"]["volume_24h_usd"] is None
