import pytest

from bd_master.sources.contract_and_dex_research import (
    DexScreenerTokenPairs,
    ResearchSourceUnavailable,
    SourcifyContractLookup,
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
    payload = [{"liquidity": {"usd": "NaN"}}]
    with pytest.raises(ResearchSourceUnavailable):
        DexScreenerTokenPairs(lambda url: payload).fetch_pairs("ethereum", ADDRESS)
