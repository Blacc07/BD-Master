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
    assert {row.metric_name for row in rows} == {"aptos_coin_decimals", "aptos_ledger_version"}
    assert next(row for row in rows if row.metric_name == "aptos_ledger_version").value == 123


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
        return {"chain_id": "1", "ledger_version": "123"} if url.endswith("/v1") else None
    assert AptosCoinResearch(fetch).fetch_coin_observations(COIN) == []


def test_aptos_rejects_missing_or_malformed_ledger_version():
    def fetch(url):
        if url.endswith("/v1"):
            return {"chain_id": "1", "ledger_version": "not-a-number"}
        raise AssertionError("resource must not be requested")
    with pytest.raises(AptosSourceUnavailable, match="ledger identity/version"):
        AptosCoinResearch(fetch).fetch_coin_observations(COIN)


def test_aptos_coin_metadata_preserves_source_url_and_exact_move_type():
    seen = []
    def fetch(url):
        seen.append(url)
        if url.endswith("/v1"):
            return {"chain_id": "1", "ledger_version": "42"}
        return {"data": {"name": "Example", "symbol": "EX", "decimals": 6}}
    metadata = AptosCoinResearch(fetch).fetch_coin_metadata(COIN)
    assert metadata["coin_type"] == COIN
    assert metadata["source_url"] == seen[-1]
    assert metadata["ledger_version"] == 42
    assert "/resource/" in metadata["source_url"]


FA_ADDRESS = "0xabc"


def test_aptos_modern_fungible_asset_metadata_and_observations():
    def fetch(url):
        if url.endswith("/v1"):
            return {"chain_id": "1", "ledger_version": "900"}
        assert "/resource/0x1%3A%3Afungible_asset%3A%3AMetadata" in url
        return {"data": {"name": "Example Asset", "symbol": "EXA", "decimals": 6}}
    adapter = AptosCoinResearch(fetch)
    metadata = adapter.fetch_fungible_asset_metadata(FA_ADDRESS)
    assert metadata["metadata_address"] == FA_ADDRESS
    assert metadata["symbol"] == "EXA"
    assert metadata["decimals"] == 6
    rows = adapter.fetch_fungible_asset_observations(FA_ADDRESS)
    assert {row.metric_name for row in rows} == {"aptos_fa_decimals", "aptos_ledger_version"}
    assert next(row for row in rows if row.metric_name == "aptos_fa_decimals").value == 6


def test_aptos_fungible_asset_rejects_bad_address_before_network_call():
    calls = []
    with pytest.raises(ValueError, match="metadata_address"):
        AptosCoinResearch(lambda url: calls.append(url)).fetch_fungible_asset_metadata("APT")
    assert calls == []


def test_aptos_fungible_asset_missing_resource_is_not_zero_supply():
    def fetch(url):
        return {"chain_id": "1", "ledger_version": "12"} if url.endswith("/v1") else None
    assert AptosCoinResearch(fetch).fetch_fungible_asset_observations(FA_ADDRESS) == []


def test_aptos_fungible_asset_rejects_invalid_decimals():
    def fetch(url):
        return {"chain_id": "1", "ledger_version": "12"} if url.endswith("/v1") else {
            "data": {"name": "Example", "symbol": "EX", "decimals": True}}
    with pytest.raises(AptosSourceUnavailable, match="decimals"):
        AptosCoinResearch(fetch).fetch_fungible_asset_metadata(FA_ADDRESS)
