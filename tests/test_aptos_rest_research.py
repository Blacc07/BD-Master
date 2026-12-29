import pytest
from bd_master.sources.aptos_rest_research import AptosCoinResearch, AptosSourceUnavailable

COIN = "0x1::aptos_coin::AptosCoin"


def test_aptos_coin_metadata_requires_mainnet_and_preserves_identity():
    def fetch(url):
        if url.endswith("/v1"):
            return {"chain_id": "1", "ledger_version": "123"}
        return {"data": {"name": "Aptos Coin", "symbol": "APT", "decimals": 8}}
    adapter = AptosCoinResearch(fetch)
    metadata = adapter.fetch_coin_metadata(COIN)
    assert metadata["name"] == "Aptos Coin"
    assert metadata["symbol"] == "APT"
    assert metadata["decimals"] == 8
    rows = adapter.fetch_coin_observations(COIN)
    assert rows[0].metric_name == "aptos_coin_decimals"
    assert rows[0].value == 8
    assert rows[0].verification_status == "UNVERIFIED"


def test_aptos_coin_rejects_invalid_move_type_before_network_call():
    calls = []
    with pytest.raises(ValueError, match="Move type"):
        AptosCoinResearch(lambda url: calls.append(url)).fetch_coin_metadata("APT")
    assert calls == []


def test_aptos_coin_refuses_non_mainnet_endpoint():
    def fetch(url):
        return {"chain_id": "2"}
    with pytest.raises(AptosSourceUnavailable, match="not mainnet"):
        AptosCoinResearch(fetch).fetch_coin_metadata(COIN)


def test_aptos_missing_coin_resource_is_not_zero_supply():
    def fetch(url):
        return {"chain_id": "1"} if url.endswith("/v1") else None
    assert AptosCoinResearch(fetch).fetch_coin_observations(COIN) == []
