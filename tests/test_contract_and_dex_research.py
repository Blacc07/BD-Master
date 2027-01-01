import pytest

from bd_master.sources.contract_and_dex_research import (
    DexScreenerTokenPairs,
    ResearchSourceUnavailable,
    SourcifyContractLookup,
    _finite_nonnegative,
)

ADDRESS = "0x" + "a" * 40


def test_sourcify_verified_contract_records_match_and_provenance():
    adapter = SourcifyContractLookup(
        lambda url, **kwargs: {"match": "exact_match", "name": "ExampleToken"}
    )
    result = adapter.lookup("1", ADDRESS)
    assert result["status"] == "VERIFIED_IN_SOURCIFY"
    assert result["verified"] is True
    assert result["match"] == "exact_match"
    assert result["contract_name"] == "ExampleToken"
    assert result["source_url"].startswith("https://sourcify.dev/server/v2/contract/1/")


def test_sourcify_missing_record_is_not_definitive_invalidity():
    adapter = SourcifyContractLookup(lambda url, **kwargs: None)
    result = adapter.lookup("8453", ADDRESS)
    assert result["status"] == "NOT_FOUND_IN_REGISTRY"
    assert result["verified"] is False
    assert result["is_definitive_invalidity"] is False
    assert "not proof" in result["interpretation"]


@pytest.mark.parametrize("chain,address", [
    ("1.0", ADDRESS),
    ("0", ADDRESS),
    ("1", "0x1234"),
    ("1", "https://example.com"),
])
def test_sourcify_rejects_malformed_identifiers(chain, address):
    with pytest.raises(ValueError):
        SourcifyContractLookup(lambda url: {}).lookup(chain, address)


def test_dexscreener_returns_pair_level_metrics_without_unsafe_summing():
    payload = [{
        "chainId": "ethereum",
        "dexId": "uniswap",
        "pairAddress": "0x" + "b" * 40,
        "url": "https://dexscreener.com/ethereum/example",
        "baseToken": {"address": ADDRESS, "name": "Example", "symbol": "EX"},
        "quoteToken": {"address": "0x" + "c" * 40, "name": "USD Coin", "symbol": "USDC"},
        "priceUsd": "1.25",
        "liquidity": {"usd": 25000},
        "volume": {"h24": 120000},
        "txns": {"h24": {"buys": 120, "sells": 90}},
    }]
    result = DexScreenerTokenPairs(lambda url: payload).fetch_pairs("ethereum", ADDRESS)
    assert result["pair_count"] == 1
    assert result["pairs"][0]["liquidity_usd"] == 25000
    assert result["pairs"][0]["volume_24h_usd"] == 120000
    assert result["pairs"][0]["buys_24h"] == 120
    assert "not prove" in result["qualification_warning"]
    assert "Do not sum" in result["aggregation_warning"]


def test_dexscreener_handles_no_pairs_as_observation_not_invalidity():
    result = DexScreenerTokenPairs(lambda url: []).fetch_pairs("solana", "A" * 32)
    assert result["pair_count"] == 0
    assert result["pairs"] == []


@pytest.mark.parametrize("chain,address", [
    ("Ethereum", ADDRESS),
    ("ethereum/../../bad", ADDRESS),
    ("ethereum", "short"),
    ("ethereum", "https://bad.example"),
])
def test_dexscreener_rejects_malformed_identifiers(chain, address):
    with pytest.raises(ValueError):
        DexScreenerTokenPairs(lambda url: []).fetch_pairs(chain, address)


def test_dexscreener_rejects_malformed_numeric_metrics():
    payload = [{
        "chainId": "ethereum", "pairAddress": "0x" + "1" * 40,
        "baseToken": {"address": ADDRESS},
        "quoteToken": {"address": "0x" + "2" * 40},
        "liquidity": {"usd": "NaN"},
    }]
    with pytest.raises(ResearchSourceUnavailable):
        DexScreenerTokenPairs(lambda url: payload).fetch_pairs("ethereum", ADDRESS)


def test_token_discovery_filters_priority_chains_and_deduplicates_feeds():
    from bd_master.sources.contract_and_dex_research import DexScreenerTokenDiscovery

    address = "0x" + "d" * 40
    profile = {"chainId": "ethereum", "tokenAddress": address,
               "url": "https://dexscreener.com/ethereum/example",
               "description": "Example project", "links": [{"type": "website", "url": "https://example.org"}]}
    boost = {"chainId": "ethereum", "tokenAddress": address, "url": profile["url"]}
    other_chain = {"chainId": "bitcoin", "tokenAddress": "a" * 32}
    responses = {
        "token-profiles": [profile, other_chain],
        "token-boosts/latest": [boost],
        "token-boosts/top": [],
    }

    def fetch(url):
        return next(value for key, value in responses.items() if key in url)

    result = DexScreenerTokenDiscovery(fetch).discover(["ethereum"])
    assert result["candidate_count"] == 1
    candidate = result["candidates"][0]
    assert candidate["token_address"] == address
    assert set(candidate["discovery_signals"]) == {"profiles", "latest_boosts"}
    assert "promotion-biased" in result["coverage_warning"]


def test_token_discovery_never_claims_exhaustive_coverage():
    from bd_master.sources.contract_and_dex_research import DexScreenerTokenDiscovery

    result = DexScreenerTokenDiscovery(lambda url: []).discover(["solana"], include_boosts=False)
    assert result["candidate_count"] == 0
    assert "not exhaustive" in result["coverage_warning"]


@pytest.mark.parametrize("chains", [[], ["Ethereum"], ["bad/slug"]])
def test_token_discovery_rejects_invalid_chain_allowlist(chains):
    from bd_master.sources.contract_and_dex_research import DexScreenerTokenDiscovery

    with pytest.raises(ValueError):
        DexScreenerTokenDiscovery(lambda url: []).discover(chains)


def test_dexscreener_discards_pairs_for_wrong_chain_or_wrong_token_identity():
    from bd_master.sources.contract_and_dex_research import DexScreenerTokenPairs

    wrong_chain = {
        "chainId": "base", "pairAddress": "0x" + "b" * 40,
        "baseToken": {"address": ADDRESS}, "quoteToken": {"address": "0x" + "c" * 40},
    }
    wrong_token = {
        "chainId": "ethereum", "pairAddress": "0x" + "e" * 40,
        "baseToken": {"address": "0x" + "f" * 40},
        "quoteToken": {"address": "0x" + "c" * 40},
    }
    valid = {
        "chainId": "ethereum", "pairAddress": "0x" + "1" * 40,
        "baseToken": {"address": ADDRESS.upper()},
        "quoteToken": {"address": "0x" + "c" * 40},
    }
    result = DexScreenerTokenPairs(lambda url: [wrong_chain, wrong_token, valid]).fetch_pairs(
        "ethereum", ADDRESS
    )
    assert result["pair_count"] == 1
    assert result["pairs"][0]["pair_address"] == valid["pairAddress"]


def test_dexscreener_pair_without_asset_identity_is_not_accepted():
    payload = [{"chainId": "ethereum", "pairAddress": "0x" + "b" * 40}]
    result = DexScreenerTokenPairs(lambda url: payload).fetch_pairs("ethereum", ADDRESS)
    assert result["pair_count"] == 0


@pytest.mark.parametrize("chain,asset", [
    ("sui", "0x2::sui::SUI"),
    ("aptos", "0x1::aptos_coin::AptosCoin"),
])
def test_dexscreener_accepts_move_type_identifiers(chain, asset):
    from bd_master.sources.contract_and_dex_research import DexScreenerTokenPairs

    result = DexScreenerTokenPairs(lambda url: []).fetch_pairs(chain, asset)
    assert result["token_address"] == asset
    assert result["pair_count"] == 0


@pytest.mark.parametrize("field,value", [
    ("priceUsd", "NaN"),
    ("priceUsd", "-1"),
])
def test_dexscreener_rejects_invalid_prices(field, value):
    from bd_master.sources.contract_and_dex_research import DexScreenerTokenPairs, ResearchSourceUnavailable

    pair = {
        "chainId": "ethereum", "pairAddress": "0x" + "1" * 40,
        "baseToken": {"address": ADDRESS},
        "quoteToken": {"address": "0x" + "2" * 40},
        field: value,
    }
    with pytest.raises(ResearchSourceUnavailable):
        DexScreenerTokenPairs(lambda url: [pair]).fetch_pairs("ethereum", ADDRESS)


def test_dexscreener_rejects_fractional_transaction_counts():
    from bd_master.sources.contract_and_dex_research import DexScreenerTokenPairs, ResearchSourceUnavailable

    pair = {
        "chainId": "ethereum", "pairAddress": "0x" + "1" * 40,
        "baseToken": {"address": ADDRESS},
        "quoteToken": {"address": "0x" + "2" * 40},
        "txns": {"h24": {"buys": "1.5"}},
    }
    with pytest.raises(ResearchSourceUnavailable):
        DexScreenerTokenPairs(lambda url: [pair]).fetch_pairs("ethereum", ADDRESS)


def test_dexscreener_preserves_case_sensitive_solana_mint_identity():
    mint = "So11111111111111111111111111111111111111112"
    wrong_case = mint.swapcase()
    payload = [
        {"chainId": "solana", "pairAddress": "wrong", "baseToken": {"address": wrong_case},
         "quoteToken": {"address": "USDC"}, "liquidity": {"usd": 999999}},
        {"chainId": "solana", "pairAddress": "valid", "baseToken": {"address": mint},
         "quoteToken": {"address": "USDC"}, "liquidity": {"usd": 100}},
    ]
    result = DexScreenerTokenPairs(lambda url: payload).fetch_pairs("solana", mint)
    assert result["pair_count"] == 1
    assert result["pairs"][0]["pair_address"] == "valid"


def test_dexscreener_preserves_case_sensitive_move_type_identity():
    asset = "0x2::MyModule::MyCoin"
    wrong_case = "0x2::mymodule::MyCoin"
    payload = [
        {"chainId": "sui", "pairAddress": "wrong", "baseToken": {"address": wrong_case},
         "quoteToken": {"address": "0x2::sui::SUI"}},
        {"chainId": "sui", "pairAddress": "valid", "baseToken": {"address": asset},
         "quoteToken": {"address": "0x2::sui::SUI"}},
    ]
    result = DexScreenerTokenPairs(lambda url: payload).fetch_pairs("sui", asset)
    assert result["pair_count"] == 1
    assert result["pairs"][0]["pair_address"] == "valid"


def test_token_discovery_does_not_merge_case_distinct_solana_mints():
    from bd_master.sources.contract_and_dex_research import DexScreenerTokenDiscovery

    mint = "So11111111111111111111111111111111111111112"
    other = mint.swapcase()
    payload = [
        {"chainId": "solana", "tokenAddress": mint, "url": "https://dexscreener.com/solana/a"},
        {"chainId": "solana", "tokenAddress": other, "url": "https://dexscreener.com/solana/b"},
    ]
    result = DexScreenerTokenDiscovery(lambda url: payload).discover(
        ["solana"], include_boosts=False
    )
    assert result["candidate_count"] == 2
    assert {row["token_address"] for row in result["candidates"]} == {mint, other}


def test_token_discovery_deduplicates_evm_addresses_case_insensitively():
    from bd_master.sources.contract_and_dex_research import DexScreenerTokenDiscovery

    address = "0x" + "aB" * 20
    payload = [
        {"chainId": "ethereum", "tokenAddress": address},
        {"chainId": "ethereum", "tokenAddress": address.lower()},
    ]
    result = DexScreenerTokenDiscovery(lambda url: payload).discover(
        ["ethereum"], include_boosts=False
    )
    assert result["candidate_count"] == 1


@pytest.mark.parametrize("value", [True, False, None])
def test_external_market_metric_parser_rejects_boolean_and_null_values(value):
    with pytest.raises(ResearchSourceUnavailable, match="Invalid numeric field"):
        _finite_nonnegative(value, "volume.h24")


def test_token_discovery_rejects_malformed_chain_specific_asset_identifiers():
    from bd_master.sources.contract_and_dex_research import DexScreenerTokenDiscovery

    payload = [
        {"chainId": "ethereum", "tokenAddress": "not-an-evm-contract"},
        {"chainId": "sui", "tokenAddress": "0x2::bad"},
        {"chainId": "aptos", "tokenAddress": "0x1::aptos_coin"},
    ]
    result = DexScreenerTokenDiscovery(lambda url: payload).discover(
        ["ethereum", "sui", "aptos"], include_boosts=False
    )
    assert result["candidate_count"] == 0


def test_token_discovery_sanitizes_untrusted_candidate_and_project_links():
    from bd_master.sources.contract_and_dex_research import DexScreenerTokenDiscovery

    address = "0x" + "c" * 40
    payload = [{
        "chainId": "ethereum", "tokenAddress": address,
        "url": "javascript:alert(1)",
        "icon": "https://user:pass@assets.example/icon.png",
        "description": "Candidate " * 500,
        "links": [
            {"type": "website", "url": "https://project.example"},
            {"type": "website", "url": "javascript:alert(1)"},
            {"type": "website", "url": "https://user:pass@project.example"},
            {"type": "website", "url": "http://project.example"},
        ],
    }]
    result = DexScreenerTokenDiscovery(lambda url: payload).discover(
        ["ethereum"], include_boosts=False
    )
    candidate = result["candidates"][0]
    assert candidate["url"] is None
    assert candidate["icon"] is None
    assert len(candidate["description"]) == 2000
    assert candidate["links"] == [
        {"type": "website", "label": "", "url": "https://project.example"}
    ]


def test_token_discovery_records_source_provenance_for_each_signal():
    from bd_master.sources.contract_and_dex_research import DexScreenerTokenDiscovery

    address = "0x" + "e" * 40
    payload = [{"chainId": "ethereum", "tokenAddress": address}]
    result = DexScreenerTokenDiscovery(lambda url: payload).discover(
        ["ethereum"], include_boosts=False
    )
    candidate = result["candidates"][0]
    assert candidate["signal_sources"]["profiles"]["source_url"].endswith(
        "/token-profiles/latest/v1"
    )
    assert candidate["signal_sources"]["profiles"]["observed_at"].endswith("+00:00")


def test_promotional_token_discovery_remains_unreviewed_activity_only():
    from bd_master.sources.contract_and_dex_research import DexScreenerTokenDiscovery

    address = "0x" + "f" * 40
    payload = [{"chainId": "ethereum", "tokenAddress": address}]
    result = DexScreenerTokenDiscovery(lambda url: payload).discover(
        ["ethereum"], include_boosts=False
    )
    candidate = result["candidates"][0]
    assert candidate["discovery_signal_interpretation"] == "PROMOTIONAL_OR_PROFILE_VISIBILITY_ONLY"
    assert candidate["qualification_status"] == "REVIEW_REQUIRED"


def test_dex_screener_token_pair_source_caches_duplicate_reads_and_returns_copies():
    calls = []
    payload = [{
        "chainId": "ethereum",
        "baseToken": {"address": "0x" + "a" * 40},
        "quoteToken": {"address": "0x" + "b" * 40},
        "pairAddress": "0x" + "c" * 40,
        "dexId": "test",
        "priceUsd": "1.0",
        "liquidity": {"usd": 100},
        "volume": {"h24": 50},
        "txns": {"h24": {"buys": 2, "sells": 1}},
    }]

    def fetch(url):
        calls.append(url)
        return payload

    source = DexScreenerTokenPairs(fetch_json=fetch)
    first = source.fetch_pairs("ethereum", "0x" + "a" * 40)
    first["pairs"].clear()
    second = source.fetch_pairs("ethereum", "0x" + "a" * 40)
    assert len(calls) == 1
    assert second["pair_count"] == 1
    assert second["observed_at"] == first["observed_at"]


def test_dex_screener_cache_can_be_disabled_for_live_or_test_reads():
    calls = []
    source = DexScreenerTokenPairs(
        fetch_json=lambda url: calls.append(url) or [],
        cache_ttl_seconds=0,
    )
    source.fetch_pairs("ethereum", "0x" + "a" * 40)
    source.fetch_pairs("ethereum", "0x" + "a" * 40)
    assert len(calls) == 2


@pytest.mark.parametrize("ttl, maximum", [(-1, 10), (301, 10), (True, 10), (1, 0), (1, 2049)])
def test_dex_screener_cache_rejects_unsafe_bounds(ttl, maximum):
    with pytest.raises(ValueError):
        DexScreenerTokenPairs(
            fetch_json=lambda url: [],
            cache_ttl_seconds=ttl,
            cache_max_entries=maximum,
        )


@pytest.mark.parametrize(
    "pair_url",
    [
        "javascript:alert(1)",
        "https://user:password@attacker.example/pair",
        "https://attacker.example:8443/pair",
        "http://attacker.example/pair",
    ],
)
def test_dexscreener_pair_provenance_rejects_untrusted_provider_urls(pair_url):
    payload = [{
        "chainId": "ethereum",
        "pairAddress": "0x" + "b" * 40,
        "url": pair_url,
        "baseToken": {"address": ADDRESS},
        "quoteToken": {"address": "0x" + "c" * 40},
        "priceUsd": "1.25",
    }]
    result = DexScreenerTokenPairs(lambda url: payload).fetch_pairs("ethereum", ADDRESS)
    assert result["pair_count"] == 1
    assert result["pairs"][0]["pair_url"] == result["source_url"]


@pytest.mark.parametrize("malformed", [None, "invalid", 17, []])
def test_dexscreener_pair_parser_treats_malformed_nested_metric_objects_as_unavailable(malformed):
    payload = [{
        "chainId": "ethereum",
        "pairAddress": "0x" + "b" * 40,
        "baseToken": {"address": ADDRESS},
        "quoteToken": {"address": "0x" + "c" * 40},
        "liquidity": malformed,
        "volume": malformed,
        "txns": malformed,
    }]
    result = DexScreenerTokenPairs(lambda url: payload).fetch_pairs("ethereum", ADDRESS)
    assert result["pair_count"] == 1
    pair = result["pairs"][0]
    assert pair["liquidity_usd"] is None
    assert pair["volume_24h_usd"] is None
    assert pair["buys_24h"] is None
    assert pair["sells_24h"] is None


def test_dexscreener_pair_parser_rejects_boolean_pair_creation_timestamp():
    payload = [{
        "chainId": "ethereum",
        "pairAddress": "0x" + "b" * 40,
        "baseToken": {"address": ADDRESS},
        "quoteToken": {"address": "0x" + "c" * 40},
        "pairCreatedAt": True,
    }]
    result = DexScreenerTokenPairs(lambda url: payload).fetch_pairs("ethereum", ADDRESS)
    assert result["pairs"][0]["pair_created_at_ms"] is None


def test_dexscreener_market_metrics_preserve_decimal_string_precision():
    from decimal import Decimal
    raw_price = "12345678901234567890.12345678901234567890"
    payload = [{
        "chainId": "ethereum",
        "baseToken": {"address": ADDRESS},
        "quoteToken": {"address": "0x" + "c" * 40},
        "pairAddress": "0x" + "d" * 40,
        "dexId": "precision-test",
        "priceUsd": raw_price,
        "liquidity": {"usd": raw_price},
        "volume": {"h24": raw_price},
        "txns": {"h24": {"buys": 2, "sells": 1}},
    }]
    pair = DexScreenerTokenPairs(lambda url: payload).fetch_pairs(
        "ethereum", ADDRESS
    )["pairs"][0]
    assert pair["price_usd"] == Decimal(raw_price)
    assert pair["liquidity_usd"] == Decimal(raw_price)
    assert pair["volume_24h_usd"] == Decimal(raw_price)


def test_public_json_reader_retries_rate_limit_with_bounded_retry_after(monkeypatch):
    from decimal import Decimal
    from email.message import Message
    from io import BytesIO
    from urllib.error import HTTPError
    import bd_master.sources.contract_and_dex_research as module

    calls = []
    sleeps = []
    class Response:
        headers = {"Content-Type": "application/json"}
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, limit): return b'{"price":1.234567890123456789}'
    def fake_urlopen(request, timeout):
        calls.append(timeout)
        if len(calls) == 1:
            headers = Message()
            headers["Retry-After"] = "0"
            raise HTTPError(request.full_url, 429, "rate limited", headers, BytesIO())
        return Response()
    monkeypatch.setattr(module, "urlopen", fake_urlopen)
    monkeypatch.setattr(module.time, "sleep", sleeps.append)
    result = module._read_json("https://api.example.test/data")
    assert result["price"] == Decimal("1.234567890123456789")
    assert len(calls) == 2
    assert sleeps == [0.0]


def test_public_json_reader_caps_retry_after_and_stops_after_bounded_attempts(monkeypatch):
    from email.message import Message
    from io import BytesIO
    from urllib.error import HTTPError
    import bd_master.sources.contract_and_dex_research as module

    calls = []
    sleeps = []
    def always_throttled(request, timeout):
        calls.append(timeout)
        headers = Message()
        headers["Retry-After"] = "3600"
        raise HTTPError(request.full_url, 429, "rate limited", headers, BytesIO())
    monkeypatch.setattr(module, "urlopen", always_throttled)
    monkeypatch.setattr(module.time, "sleep", sleeps.append)
    with pytest.raises(ResearchSourceUnavailable, match="HTTP error: 429"):
        module._read_json("https://api.example.test/data")
    assert len(calls) == 3
    assert sleeps == [2.0, 2.0]


def test_dexscreener_exact_token_pair_preserves_safe_project_websites_and_social_handles():
    payload = [{
        "chainId": "ethereum",
        "pairAddress": "0x" + "b" * 40,
        "baseToken": {"address": ADDRESS},
        "quoteToken": {"address": "0x" + "c" * 40},
        "info": {
            "websites": [
                {"url": "https://project.example"},
                {"url": "http://insecure.example"},
                {"url": "https://user:pass@unsafe.example"},
            ],
            "socials": [
                {"platform": "telegram", "handle": "projectchat"},
                {"platform": "twitter", "handle": "@project"},
            ],
        },
    }]
    pair = DexScreenerTokenPairs(lambda url: payload).fetch_pairs(
        "ethereum", ADDRESS,
    )["pairs"][0]
    assert pair["project_links"] == [
        {"type": "web", "url": "https://project.example"},
        {"type": "telegram", "handle": "projectchat"},
        {"type": "twitter", "handle": "@project"},
    ]
