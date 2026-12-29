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
