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
