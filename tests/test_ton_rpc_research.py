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


def test_ton_reads_jetton_master_supply_and_mintable_flag():
    def get_json(url):
        assert "/runGetMethod?" in url
        return {"stack": [["num", "0x1dcd6500"],
                          ["num", "-1"]]}
    rows = TONAccountResearch(get_json).fetch_jetton_master_observations(ADDRESS)
    assert {x.metric_name for x in rows} == {"jetton_total_supply_raw", "jetton_mintable_flag"}
    assert next(x for x in rows if x.metric_name == "jetton_total_supply_raw").value == 500000000
    assert next(x for x in rows if x.metric_name == "jetton_mintable_flag").value == -1
    assert all(x.verification_status == "UNVERIFIED" for x in rows)


def test_ton_jetton_rejects_missing_stack_values():
    with pytest.raises(TONSourceUnavailable, match="incomplete stack"):
        TONAccountResearch(lambda url: {"stack": []}).fetch_jetton_master_observations(ADDRESS)


def test_ton_jetton_rejects_invalid_master_address_before_network_call():
    calls = []
    with pytest.raises(ValueError, match="raw TON"):
        TONAccountResearch(lambda url: calls.append(url)).fetch_jetton_master_observations("invalid")
    assert calls == []



def test_ton_raw_jetton_supply_and_account_balance_keep_large_integer_precision():
    raw = 2**200
    def get_json(url):
        if "/runGetMethod?" in url:
            return {"stack": [["num", str(raw)], ["num", "0"]]}
        if url.endswith("/getMasterchainInfo"):
            return {"last": {"seqno": 1}}
        return {"balance": str(raw)}
    adapter = TONAccountResearch(get_json)
    supply = next(x for x in adapter.fetch_jetton_master_observations(ADDRESS)
                  if x.metric_name == "jetton_total_supply_raw")
    balance = next(x for x in adapter.fetch_account_observations(ADDRESS)
                   if x.metric_name == "ton_account_balance_nanotons")
    assert supply.value == raw
    assert balance.value == raw
