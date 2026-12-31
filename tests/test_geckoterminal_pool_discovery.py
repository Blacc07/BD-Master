from bd_master.sources.geckoterminal_pool_discovery import (
    GECKOTERMINAL_BASE, NETWORKS, GeckoTerminalPoolDiscovery,
)


def _payload(network, pool_address="0xpool"):
    return {
        "data": [{
            "id": f"{network}_{pool_address}",
            "attributes": {
                "address": pool_address,
                "name": "TOKEN / USDC",
                "pool_created_at": "2026-12-29T12:00:00Z",
                "reserve_in_usd": "125000.50",
                "volume_usd": {"h24": "42000.25"},
                "base_token_price_usd": "1.25",
                "quote_token_price_usd": "1",
            },
            "relationships": {
                "base_token": {"data": {"id": f"{network}_0xtoken"}},
                "quote_token": {"data": {"id": f"{network}_0xusdc"}},
            },
        }]
    }


class FakeCache:
    def __init__(self):
        self.calls = []
    def fetch_with_metadata(self, url):
        self.calls.append(url)
        network = next(slug for slug in NETWORKS.values() if f"/{slug}/" in url)
        return _payload(network), "2026-12-30T10:00:00+00:00"


def test_new_pool_discovery_returns_chain_attributed_candidates_and_provenance():
    cache = FakeCache()
    result = GeckoTerminalPoolDiscovery.__new__(GeckoTerminalPoolDiscovery)
    result._cache = cache
    result._sleeper = lambda _: None
    result._min_interval_seconds = 6.1
    report = result.discover(["eip155:1", "solana"], include_trending=False)

    assert report["candidate_count"] == 2
    assert report["source_requests"] == 2
    assert len(cache.calls) == 2
    candidate = report["candidates"][0]
    assert candidate["network_id"] in {"eip155:1", "solana"}
    assert candidate["pool_address"] == "0xpool"
    assert candidate["base_token_address"] == "0xtoken"
    assert candidate["quote_token_address"] == "0xusdc"
    assert candidate["qualification_status"] == "REVIEW_REQUIRED"
    assert candidate["commercial_buying_intent"] is False
    assert candidate["signal_sources"][0]["url"].startswith(GECKOTERMINAL_BASE)


def test_new_and_trending_pool_discovery_deduplicates_same_pool():
    cache = FakeCache()
    adapter = GeckoTerminalPoolDiscovery.__new__(GeckoTerminalPoolDiscovery)
    adapter._cache = cache
    adapter._sleeper = lambda _: None
    adapter._min_interval_seconds = 6.1
    report = adapter.discover(["eip155:1"], include_trending=True)
    assert report["source_requests"] == 2
    assert report["candidate_count"] == 1
    assert set(report["candidates"][0]["discovery_signals"]) == {"new_pools", "trending_pools"}


def test_geckoterminal_discovery_rejects_hyperliquid_and_unknown_network_before_calls():
    cache = FakeCache()
    adapter = GeckoTerminalPoolDiscovery.__new__(GeckoTerminalPoolDiscovery)
    adapter._cache = cache
    adapter._sleeper = lambda _: None
    adapter._min_interval_seconds = 6.1
    for network in ("hyperliquid", "bitcoin"):
        try:
            adapter.discover([network])
        except ValueError:
            pass
        else:
            raise AssertionError("unsupported network was accepted")
    assert cache.calls == []


def test_geckoterminal_discovery_bounds_network_count_before_requests():
    cache = FakeCache()
    adapter = GeckoTerminalPoolDiscovery.__new__(GeckoTerminalPoolDiscovery)
    adapter._cache = cache
    adapter._sleeper = lambda _: None
    adapter._min_interval_seconds = 6.1
    try:
        adapter.discover(["eip155:1", "solana"], max_networks=1)
    except ValueError as exc:
        assert "max_networks" in str(exc)
    else:
        raise AssertionError("network limit was not enforced")
    assert cache.calls == []


def test_geckoterminal_network_map_covers_12_dex_networks_but_not_hyperliquid():
    assert len(NETWORKS) == 12
    assert "hyperliquid" not in NETWORKS


def test_geckoterminal_discovery_hard_caps_batches_to_three_networks():
    cache = FakeCache()
    adapter = GeckoTerminalPoolDiscovery.__new__(GeckoTerminalPoolDiscovery)
    adapter._cache = cache
    adapter._sleeper = lambda _: None
    adapter._min_interval_seconds = 6.1
    try:
        adapter.discover(["eip155:1"], max_networks=4)
    except ValueError as exc:
        assert "between 1 and 3" in str(exc)
    else:
        raise AssertionError("unsafe public API batch size was accepted")
    assert cache.calls == []


def test_geckoterminal_provider_is_registered_without_commercial_approval(tmp_path):
    from bd_master.database.repository import SQLiteRepository

    repository = SQLiteRepository(tmp_path / "provider.sqlite")
    with repository._connect() as connection:
        provider = connection.execute(
            "SELECT access_model,commercial_use_status,terms_url FROM data_providers "
            "WHERE provider_id='geckoterminal'"
        ).fetchone()
        endpoint = connection.execute(
            "SELECT endpoint_status,documented_rate_limit FROM provider_endpoints "
            "WHERE endpoint_id='geckoterminal.new-pools.v2'"
        ).fetchone()
    assert provider["access_model"] == "PUBLIC_NO_KEY"
    assert provider["commercial_use_status"] == "REVIEW_REQUIRED"
    assert provider["terms_url"].startswith("https://")
    assert endpoint["endpoint_status"] == "REVIEW_REQUIRED"
    assert "10 calls/minute" in endpoint["documented_rate_limit"]


def test_geckoterminal_requests_are_spaced_to_respect_public_rate_limit():
    calls = []
    delays = []
    def fetch(url):
        calls.append(url)
        network = next(slug for slug in NETWORKS.values() if f"/{slug}/" in url)
        return _payload(network)
    adapter = GeckoTerminalPoolDiscovery(
        fetch_json=fetch, min_interval_seconds=6.0, sleeper=delays.append,
    )
    adapter.discover(["eip155:1", "solana"], include_trending=False)
    assert len(calls) == 2
    assert delays == [6.0]
