import pytest

from bd_master.sources.ton_rpc_research import TONAccountResearch, TONSourceUnavailable

ADDRESS = "0:" + "a" * 64


def test_ton_rpc_returns_masterchain_and_account_observations():
    def get_json(url):
        if url.endswith("/getMasterchainInfo"):
            return {"last": {"seqno": 12345}}
        return {"balance": "1000000000"}
    rows = TONAccountResearch(get_json).fetch_account_observations(ADDRESS)
    assert {row.metric_name for row in rows} == {
        "ton_masterchain_seqno", "ton_account_balance_nanotons",
    }
    assert next(row for row in rows if row.metric_name == "ton_account_balance_nanotons").value == 1_000_000_000
    assert all(row.network_id == "ton" and row.verification_status == "UNVERIFIED" for row in rows)


def test_ton_rejects_invalid_address_before_network_call():
    calls = []
    with pytest.raises(ValueError, match="raw TON"):
        TONAccountResearch(lambda url: calls.append(url)).fetch_account_observations("EQInvalid")
    assert calls == []


def test_ton_rejects_malformed_masterchain_response():
    def get_json(url):
        return {} if url.endswith("/getMasterchainInfo") else {"balance": "10"}
    with pytest.raises(TONSourceUnavailable, match="fields are invalid"):
        TONAccountResearch(get_json).fetch_account_observations(ADDRESS)


def test_ton_negative_balance_is_not_accepted():
    def get_json(url):
        return {"last": {"seqno": 1}} if url.endswith("/getMasterchainInfo") else {"balance": "-1"}
    with pytest.raises(TONSourceUnavailable, match="cannot be negative"):
        TONAccountResearch(get_json).fetch_account_observations(ADDRESS)
