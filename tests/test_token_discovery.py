import pytest

from bd_master.sources.token_discovery import PublicTokenDiscovery


def test_dexscreener_profile_normalizes_token_and_keeps_nonqualifying_boundary():
    payload = [{
        "chainId": "solana", "tokenAddress": "MintABC", "url": "https://dexscreener.com/solana/abc",
        "description": "A new project", "links": [{"type": "website", "url": "https://project.example"}]
    }]
    adapter = PublicTokenDiscovery(fetch_json=lambda url: payload)
    rows = adapter.dexscreener_profiles()
    assert rows[0]["chain_id"] == "solana"
    assert rows[0]["token_address"] == "MintABC"
    assert rows[0]["links"][0]["url"] == "https://project.example"
    assert rows[0]["qualification_usable"] is False


def test_pair_search_extracts_market_context_without_claiming_company_activity():
    payload = {"pairs": [{
        "chainId": "base", "dexId": "uniswap", "url": "https://dexscreener.com/base/pair",
        "pairAddress": "Pair1", "baseToken": {"address": "Token1", "name": "Alpha", "symbol": "ALP"},
        "liquidity": {"usd": 125000}, "volume": {"h24": 42000}, "fdv": 900000
    }]}
    adapter = PublicTokenDiscovery(fetch_json=lambda url: payload)
    row = adapter.dexscreener_search("ALP")[0]
    assert row["token_address"] == "Token1"
    assert row["market_observations"]["dex_pool_liquidity_usd"] == 125000
    assert row["market_observations"]["dex_pool_volume_24h_usd"] == 42000
    assert "liquidity_usd" not in row["market_observations"]
    assert "volume_24h_usd" not in row["market_observations"]
    assert row["qualification_usable"] is False


def test_geckoterminal_pool_resolves_included_base_token():
    payload = {
        "data": [{
            "id": "eth_0xpool", "attributes": {
                "name": "ALPHA / USDC", "address": "0xpool",
                "pool_created_at": "2026-12-30T10:00:00Z", "reserve_in_usd": "90000",
                "volume_usd": {"h24": "25000"}
            },
            "relationships": {"base_token": {"data": {"id": "eth_0xtoken"}}}
        }],
        "included": [{"id": "eth_0xtoken", "attributes": {
            "address": "0xtoken", "name": "Alpha", "symbol": "ALP"
        }}]
    }
    adapter = PublicTokenDiscovery(fetch_json=lambda url: payload)
    row = adapter.geckoterminal_new_pools()[0]
    assert row["token_address"] == "0xtoken"
    assert row["market_observations"]["reserve_usd"] == 90000
    assert row["market_observations"]["dex_pool_liquidity_usd"] == 90000
    assert row["market_observations"]["dex_pool_volume_24h_usd"] == 25000
    assert "geckoterminal_new_pool" in row["signals"]


def test_discover_deduplicates_across_sources_and_preserves_source_status():
    calls = []
    def fetch(url):
        calls.append(url)
        if "token-profiles" in url:
            return [{"chainId": "base", "tokenAddress": "0xabc"}]
        if "token-boosts" in url:
            return [{"chainId": "base", "tokenAddress": "0xabc", "amount": 5}]
        return {"data": []}
    batch = PublicTokenDiscovery(fetch_json=fetch).discover()
    assert len(batch.candidates) == 1
    assert set(batch.candidates[0]["signals"]) == {
        "dexscreener_token_profile", "dexscreener_latest_boost", "dexscreener_top_boost"
    }
    assert batch.source_status["dexscreener_profiles"]["status"] == "OK"


def test_discover_isolates_source_failure():
    def fetch(url):
        if "token-profiles" in url:
            raise RuntimeError("secret-bearing exception text must not be surfaced")
        return []
    batch = PublicTokenDiscovery(fetch_json=fetch).discover()
    assert batch.source_status["dexscreener_profiles"] == {
        "status": "UNAVAILABLE", "error": "RuntimeError"
    }
    assert batch.source_status["dexscreener_latest_boosts"]["status"] == "OK"


def test_invalid_query_and_page_are_rejected():
    adapter = PublicTokenDiscovery(fetch_json=lambda url: [])
    import pytest
    with pytest.raises(ValueError):
        adapter.dexscreener_search(" ")
    with pytest.raises(ValueError):
        adapter.geckoterminal_new_pools(11)


def test_dextools_free_hotpairs_requires_key_and_keeps_only_reported_market_facts():
    calls = []
    payload = [{
        "address": "PoolABC", "exchangeName": "Uniswap V3",
        "creationTime": "2026-12-29T09:00:00Z", "rank": 3, "fee": 0.003,
        "mainToken": {"address": "0xABC", "name": "Acme", "symbol": "ACM"}
    }]

    def fetch_with_headers(url, headers):
        calls.append((url, headers))
        return payload

    adapter = PublicTokenDiscovery(
        fetch_json=lambda url: [],
        fetch_json_with_headers=fetch_with_headers,
        environ={"DEXTOOLS_API_KEY": "free-key"},
    )
    rows = adapter.dextools_hotpairs("base")
    assert rows[0]["token_address"] == "0xABC"
    assert rows[0]["market_observations"]["rank"] == 3
    assert "liquidity_usd" not in rows[0]["market_observations"]
    assert calls[0][1] == {"X-API-Key": "free-key"}


def test_optional_free_key_sources_are_reported_as_skipped_not_failed():
    batch = PublicTokenDiscovery(
        fetch_json=lambda url: {"data": {"tks": []}},
        environ={},
    ).discover(cmc_queries=("stablecoin",), gecko_pages=0)
    assert batch.source_status["coingecko_demo_api"]["status"] == "SKIPPED_LICENSE_POLICY"
    assert batch.source_status["pumpfun_recent_tokens"]["status"] == "SKIPPED_PAID_OR_UNDOCUMENTED"
    assert batch.source_status["dextools_hotpairs"]["status"] == "SKIPPED_NOT_OPTED_IN"
    assert batch.source_status["coinmarketcap_dex_search"]["status"] == "SKIPPED_NOT_OPTED_IN"
    assert batch.source_status["geckoterminal_new_pools"]["status"] == "SKIPPED_NOT_OPTED_IN"


def test_pumpfun_undocumented_frontend_feed_is_disabled_under_zero_cost_policy():
    from bd_master.sources.token_discovery import TokenDiscoveryUnavailable

    adapter = PublicTokenDiscovery(fetch_json=lambda url: pytest.fail("must not call an undocumented endpoint"))
    with pytest.raises(TokenDiscoveryUnavailable, match="Developer API requires a paid subscription"):
        adapter.pumpfun_latest_tokens()


def test_coinmarketcap_free_basic_key_uses_authenticated_endpoint_without_logging_key():
    calls = []
    payload = {"data": {"tks": [{
        "plt": "ethereum", "addr": "0xabc", "n": "Acme", "s": "ACM",
        "pc24h": -4.2, "liq": 9000, "v24h": 12000
    }]}}

    def fetch_with_headers(url, headers):
        calls.append((url, headers))
        return payload

    adapter = PublicTokenDiscovery(
        fetch_json=lambda url: {},
        fetch_json_with_headers=fetch_with_headers,
        environ={"CMC_API_KEY": "free-basic-key"},
    )
    rows = adapter.coinmarketcap_dex_search("ACM")
    assert rows[0]["token_address"] == "0xabc"
    assert rows[0]["market_observations"]["price_change_24h_pct"] == -4.2
    assert rows[0]["market_observations"]["dex_market_liquidity_usd"] == 9000
    assert rows[0]["market_observations"]["dex_market_volume_24h_usd"] == 12000
    assert "liquidity_usd" not in rows[0]["market_observations"]
    assert "volume_24h_usd" not in rows[0]["market_observations"]
    assert "/public-api/" not in calls[0][0]
    assert calls[0][1] == {"X-CMC_PRO_API_KEY": "free-basic-key"}


def test_cross_source_chain_aliases_deduplicate_same_evm_token():
    def fetch(url):
        if "/latest/dex/search" in url:
            return {"pairs": [{
                "chainId": "ethereum", "dexId": "uniswap", "url": "https://dexscreener.com/ethereum/pair",
                "pairAddress": "Pool1", "baseToken": {
                    "address": "0xABC", "name": "Acme", "symbol": "ACM"
                }, "liquidity": {"usd": 1000}, "volume": {"h24": 500}
            }]}
        return []

    def fetch_with_headers(url, headers):
        return {"data": {"tks": [{
            "plt": "ether", "addr": "0xabc", "n": "Acme", "s": "ACM"
        }]}}

    batch = PublicTokenDiscovery(
        fetch_json=fetch,
        fetch_json_with_headers=fetch_with_headers,
        environ={"CMC_API_KEY": "free-basic-key"},
    ).discover(
        search_queries=("ACM",), cmc_queries=("ACM",), gecko_pages=1,
        enable_cmc_api=True,
    )
    assert len(batch.candidates) == 1
    assert batch.candidates[0]["chain_id"] == "ethereum"
    assert set(batch.candidates[0]["signals"]) == {
        "dexscreener_pair_search", "coinmarketcap_dex_search"
    }


def test_binance_public_orderbook_calculates_spread_and_one_percent_depth():
    payload = {
        "bids": [["99", "100"], ["98.5", "50"], ["97", "1000"]],
        "asks": [["101", "80"], ["101.5", "40"], ["103", "900"]],
    }
    adapter = PublicTokenDiscovery(fetch_json=lambda url: payload)
    result = adapter.cex_orderbook_snapshot("binance", "ACMEUSDT")
    assert result["best_bid"] == 99
    assert result["best_ask"] == 101
    assert result["mid_price"] == 100
    assert result["spread_bps"] == 200
    assert result["bid_notional_within_1pct_usd"] == 9900
    assert result["ask_notional_within_1pct_usd"] == 8080
    assert result["total_notional_within_1pct_usd"] == 17980
    assert result["bid_quote_notional_within_50bps"] == 0
    assert result["ask_quote_notional_within_50bps"] == 0
    assert result["total_quote_notional_within_100bps"] == 17980
    assert result["total_quote_notional_within_200bps"] == 26965
    assert result["depth_band"] == "THIN"
    assert result["qualification_effect"] == "NONE"


def test_coinbase_public_orderbook_endpoint_is_read_only_and_normalized():
    calls = []
    def fetch(url):
        calls.append(url)
        return {"bids": [["10", "20"]], "asks": [["10.1", "30"]]}
    result = PublicTokenDiscovery(fetch_json=fetch).cex_orderbook_snapshot("coinbase", "ACME-USD")
    assert "/products/ACME-USD/book?level=2" in calls[0]
    assert result["spread_bps"] > 0
    assert result["bid_notional_within_1pct_usd"] == 200
    assert result["ask_notional_within_1pct_usd"] == 303


def test_orderbook_rejects_invalid_symbols_exchanges_and_crossed_books():
    import pytest
    adapter = PublicTokenDiscovery(fetch_json=lambda _url: {"bids": [["10", "1"]], "asks": [["9", "1"]]})
    with pytest.raises(ValueError):
        adapter.cex_orderbook_snapshot("binance", "bad symbol")
    with pytest.raises(ValueError):
        adapter.cex_orderbook_snapshot("other", "ACMEUSDT")
    with pytest.raises(Exception, match="crossed or locked"):
        adapter.cex_orderbook_snapshot("binance", "ACMEUSDT")


def test_cex_orderbook_research_is_bounded_and_reports_per_exchange_failures():
    calls = []
    def fetch(url):
        calls.append(url)
        if "BADUSDT" in url or "BAD-USD" in url:
            raise TimeoutError("no data")
        return {"bids": [["10", "10"]], "asks": [["10.1", "10"]]}
    report = PublicTokenDiscovery(fetch_json=fetch).cex_orderbook_research(
        ["ACME", "BAD", "ACME", "x" * 30], max_symbols=3,
    )
    assert len(calls) == 4
    assert report["snapshot_count"] == 2
    assert len(report["errors"]) == 2
    assert report["safety"]["read_only"] is True
    assert report["safety"]["orders_placed"] is False


def test_cex_orderbook_snapshots_attach_to_token_and_recompute_prospect_assessment():
    from bd_master.sources.token_discovery import PublicTokenDiscovery
    candidates = [{
        "token_symbol": "ACM",
        "market_observations": {"market_cap_usd": 50_000_000, "volume_24h_usd": 1_000_000},
    }]
    report = {"snapshots": [{
        "symbol": "ACMUSDT",
        "spread_bps": 250,
        "total_notional_within_1pct_usd": 10_000,
    }]}
    attached = PublicTokenDiscovery.attach_cex_orderbook_research(
        candidates, report, observed_at="2026-12-30T12:00:00+00:00",
    )
    assert attached == 1
    assert candidates[0]["market_observations"]["cex_spread_bps_max"] == 250
    assert candidates[0]["market_observations"]["cex_depth_1pct_usd_min"] == 10_000
    assert candidates[0]["market_observations"]["cex_asset_mapping_verified"] is False
    assert candidates[0]["market_observations"]["cex_asset_mapping_status"] == "SYMBOL_ONLY_UNVERIFIED"
    assert not any(
        row["code"] == "CEX_WIDE_SPREAD_OR_THIN_DEPTH"
        for row in candidates[0]["market_gap_assessment"]["signals"]
    )


def test_token_discovery_cli_accepts_optional_cex_orderbooks_and_slippage_notional():
    from bd_master.token_discovery_cli import build_parser
    args = build_parser().parse_args([
        "--cex-orderbooks", "--cex-slippage-trade-notional-quote", "1000",
    ])
    assert args.cex_orderbooks is True
    assert args.cex_slippage_trade_notional_quote == 1000


def test_cex_ticker_collision_prevents_ambiguous_candidate_attachment():
    candidates = [
        {"token_symbol": "SAME", "market_observations": {}},
        {"token_symbol": "SAME", "market_observations": {}},
    ]
    report = {"snapshots": [{
        "symbol": "SAMEUSDT", "spread_bps": 400,
        "total_notional_within_1pct_usd": 1000,
    }]}
    attached = PublicTokenDiscovery.attach_cex_orderbook_research(candidates, report)
    assert attached == 0
    assert all("cex_orderbook_snapshots" not in row["market_observations"] for row in candidates)


def test_optional_key_providers_are_not_called_without_explicit_opt_in_even_when_keys_exist():
    calls = []
    def fetch(url):
        calls.append(url)
        if "token-profiles" in url or "token-boosts" in url:
            return []
        return {"data": {"tks": []}}

    adapter = PublicTokenDiscovery(
        fetch_json=fetch,
        fetch_json_with_headers=lambda url, headers: calls.append(url) or {"data": {"tks": []}},
        environ={"CMC_API_KEY": "free-key", "DEXTOOLS_API_KEY": "free-key"},
    )
    batch = adapter.discover(gecko_pages=0)
    assert batch.source_status["coinmarketcap_dex_search"]["status"] == "SKIPPED_NOT_OPTED_IN"
    assert batch.source_status["dextools_hotpairs"]["status"] == "SKIPPED_NOT_OPTED_IN"
    assert not any("public-api.coinmarketcap.com" in url or "public-api.dextools.io" in url for url in calls)


def test_optional_key_providers_run_only_after_explicit_opt_in_and_key_presence():
    calls = []
    def fetch(url):
        calls.append(url)
        if "token-profiles" in url or "token-boosts" in url:
            return []
        return {"data": {"tks": []}}

    def fetch_with_headers(url, headers):
        calls.append(url)
        assert headers
        if "coinmarketcap" in url:
            return {"data": {"tks": []}}
        return []

    adapter = PublicTokenDiscovery(
        fetch_json=fetch,
        fetch_json_with_headers=fetch_with_headers,
        environ={"CMC_API_KEY": "free-key", "DEXTOOLS_API_KEY": "free-key"},
    )
    batch = adapter.discover(
        gecko_pages=0, cmc_queries=("ACM",),
        enable_cmc_api=True, enable_dextools_api=True,
    )
    assert batch.source_status["coinmarketcap_dex_search:ACM"]["status"] == "OK"
    assert batch.source_status["dextools_hotpairs:ether"]["status"] == "OK"


def test_orderbook_slippage_requires_explicit_quote_notional_and_uses_visible_vwap():
    payload = {
        "bids": [["99", "100"], ["98.5", "50"], ["97", "1000"]],
        "asks": [["101", "80"], ["101.5", "40"], ["103", "900"]],
    }
    adapter = PublicTokenDiscovery(fetch_json=lambda _url: payload)
    unknown = adapter.cex_orderbook_snapshot("binance", "ACMEUSDT")
    assert unknown["slippage_estimates"]["status"] == "UNKNOWN_TRADE_NOTIONAL_NOT_SUPPLIED"

    estimated = adapter.cex_orderbook_snapshot(
        "binance", "ACMEUSDT", slippage_trade_notional_quote=1000,
    )["slippage_estimates"]
    assert estimated["status"] == "ESTIMATED"
    assert estimated["quote_asset"] == "USDT"
    assert estimated["buy"]["status"] == "ESTIMATED"
    assert estimated["sell"]["status"] == "ESTIMATED"
    assert estimated["buy"]["slippage_bps_vs_mid"] == 100
    assert estimated["sell"]["slippage_bps_vs_mid"] == 100


def test_orderbook_slippage_does_not_extrapolate_beyond_visible_depth():
    payload = {"bids": [["99", "1"]], "asks": [["101", "1"]]}
    result = PublicTokenDiscovery(fetch_json=lambda _url: payload).cex_orderbook_snapshot(
        "binance", "ACMEUSDT", slippage_trade_notional_quote=1_000_000,
    )["slippage_estimates"]
    assert result["status"] == "INSUFFICIENT_VISIBLE_DEPTH"
    assert result["buy"]["slippage_bps_vs_mid"] is None
    assert result["sell"]["slippage_bps_vs_mid"] is None



def test_orderbook_research_rejects_invalid_slippage_notional_before_network_calls():
    calls = []
    adapter = PublicTokenDiscovery(fetch_json=lambda url: calls.append(url) or {
        "bids": [["10", "1"]], "asks": [["10.1", "1"]],
    })
    with pytest.raises(ValueError, match="positive finite quote amount"):
        adapter.cex_orderbook_research(["ACME"], slippage_trade_notional_quote=0)
    assert calls == []
