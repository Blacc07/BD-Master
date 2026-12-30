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
    assert row["market_observations"]["liquidity_usd"] == 125000
    assert row["market_observations"]["volume_24h_usd"] == 42000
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
    ).discover(cmc_queries=("stablecoin",), gecko_pages=1)
    assert batch.source_status["coingecko_demo_api"]["status"] == "SKIPPED_LICENSE_POLICY"
    assert batch.source_status["dextools_hotpairs"]["status"] == "SKIPPED_NO_KEY"
    assert batch.source_status["coinmarketcap_dex_search"]["status"] == "SKIPPED_NO_KEY"


def test_pumpfun_recent_tokens_preserve_only_reported_values_without_fabricating_liquidity():
    payload = [{
        "mint": "PumpMintABC",
        "name": "Acme Launch",
        "symbol": "ACME",
        "description": "A Solana launchpad project",
        "website": "https://acme.example",
        "twitter": "https://x.com/acme",
        "telegram": "https://t.me/acme",
        "created_timestamp": 1767000000000,
        "usd_market_cap": 125000,
        "reply_count": 42,
        "is_currently_live": True,
        "complete": False,
        "raydium_pool": None,
    }]
    adapter = PublicTokenDiscovery(fetch_json=lambda url: payload)
    row = adapter.pumpfun_latest_tokens()[0]
    assert row["chain_id"] == "solana"
    assert row["token_address"] == "PumpMintABC"
    assert row["project_url"] == "https://acme.example"
    assert row["market_observations"]["pumpfun_reported_market_cap_usd"] == 125000
    assert "liquidity_usd" not in row["market_observations"]
    assert "volume_24h_usd" not in row["market_observations"]
    assert row["qualification_usable"] is False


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
    assert rows[0]["market_observations"]["liquidity_usd"] == 9000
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
    ).discover(search_queries=("ACM",), cmc_queries=("ACM",), gecko_pages=1)
    assert len(batch.candidates) == 1
    assert batch.candidates[0]["chain_id"] == "ethereum"
    assert set(batch.candidates[0]["signals"]) == {
        "dexscreener_pair_search", "coinmarketcap_dex_search"
    }
