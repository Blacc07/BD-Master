import pytest
from bd_master.sources.tron_rpc_research import TRONAccountResearch, TRONSourceUnavailable

HEX = "41" + "a" * 40


def test_tron_rpc_returns_block_and_native_account_balance():
    def post(url, payload):
        if url.endswith("getnowblock"):
            return {"block_header": {"raw_data": {"number": 1234}}}
        assert payload == {"address": HEX, "visible": False}
        return {"balance": 1000000}
    rows = TRONAccountResearch(post).fetch_account_observations(HEX)
    assert {row.metric_name for row in rows} == {
        "tron_latest_block_height", "tron_account_balance_sun",
    }
    assert next(row for row in rows if row.metric_name == "tron_account_balance_sun").value == 1000000
    assert all(row.network_id == "tron" and row.verification_status == "UNVERIFIED" for row in rows)


def test_tron_rejects_bad_address_before_network_call():
    calls = []
    with pytest.raises(ValueError, match="base58check"):
        TRONAccountResearch(lambda url, payload: calls.append(url)).fetch_account_observations("not-an-address")
    assert calls == []


def test_tron_rejects_negative_or_malformed_block_values():
    def post(url, payload):
        if url.endswith("getnowblock"):
            return {"block_header": {"raw_data": {"number": -1}}}
        return {"balance": 0}
    with pytest.raises(TRONSourceUnavailable, match="cannot be negative"):
        TRONAccountResearch(post).fetch_account_observations(HEX)


def test_tron_native_balance_does_not_claim_trc20_token_balances():
    def post(url, payload):
        if url.endswith("getnowblock"):
            return {"block_header": {"raw_data": {"number": 5}}}
        return {"balance": 0, "trc20": [{"token": "ignored"}]}
    rows = TRONAccountResearch(post).fetch_account_observations(HEX)
    assert len(rows) == 2
    assert all("TRC-20" in row.methodology or "block_header" in row.methodology for row in rows)


def test_tron_missing_account_balance_is_not_coerced_to_zero():
    def post(url, payload):
        if url.endswith("getnowblock"):
            return {"block_header": {"raw_data": {"number": 10}}}
        return {}
    with pytest.raises(TRONSourceUnavailable, match="fields are invalid"):
        TRONAccountResearch(post).fetch_account_observations(HEX)


def _abi_string(value):
    raw = value.encode()
    padded = raw + b"\x00" * ((32 - len(raw) % 32) % 32)
    return (32).to_bytes(32, "big") + len(raw).to_bytes(32, "big") + padded


def test_tron_reads_trc20_metadata_and_raw_supply():
    selectors = {"06fdde03": _abi_string("Example Token").hex(),
                 "95d89b41": _abi_string("EXT").hex(),
                 "313ce567": (18).to_bytes(32, "big").hex(),
                 "18160ddd": (123456789).to_bytes(32, "big").hex()}
    def post(url, payload):
        assert url.endswith("/wallet/triggerconstantcontract")
        return {"result": {"result": True},
                "constant_result": [selectors[payload["function_selector"]]]}
    rows = TRONAccountResearch(post).fetch_trc20_metadata_observations(HEX, HEX)
    assert {x.metric_name for x in rows} == {"trc20_decimals", "trc20_total_supply_raw"}
    assert next(x for x in rows if x.metric_name == "trc20_decimals").value == 18
    assert next(x for x in rows if x.metric_name == "trc20_total_supply_raw").value == 123456789
    assert all(x.verification_status == "UNVERIFIED" for x in rows)


def test_tron_trc20_rejects_failed_constant_call():
    def post(url, payload):
        return {"result": {"result": False}, "constant_result": []}
    with pytest.raises(TRONSourceUnavailable, match="not successful"):
        TRONAccountResearch(post).fetch_trc20_metadata_observations(HEX, HEX)


def test_tron_trc20_rejects_invalid_contract_before_network_call():
    calls = []
    with pytest.raises(ValueError):
        TRONAccountResearch(lambda url, payload: calls.append(url)).fetch_trc20_metadata_observations("bad", HEX)
    assert calls == []



def test_tron_raw_supply_and_balance_keep_large_integer_precision():
    raw = 2**200
    selectors = {"06fdde03": _abi_string("Example Token").hex(),
                 "95d89b41": _abi_string("EXT").hex(),
                 "313ce567": (18).to_bytes(32, "big").hex(),
                 "18160ddd": raw.to_bytes(32, "big").hex()}
    def post(url, payload):
        if url.endswith("triggerconstantcontract"):
            return {"result": {"result": True},
                    "constant_result": [selectors[payload["function_selector"]]]}
        if url.endswith("getnowblock"):
            return {"block_header": {"raw_data": {"number": 10}}}
        return {"balance": raw}
    adapter = TRONAccountResearch(post)
    supply = next(x for x in adapter.fetch_trc20_metadata_observations(HEX, HEX)
                  if x.metric_name == "trc20_total_supply_raw")
    balance = next(x for x in adapter.fetch_account_observations(HEX)
                   if x.metric_name == "tron_account_balance_sun")
    assert supply.value == raw
    assert balance.value == raw
