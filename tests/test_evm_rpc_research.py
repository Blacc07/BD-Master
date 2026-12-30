import pytest

from bd_master.sources.evm_rpc_research import (
    EVMSourceUnavailable, EVMTokenContractResearch,
)


ADDRESS = "0x" + "1" * 40


def test_evm_rpc_checks_chain_identity_and_emits_contract_observations():
    def rpc(url, request):
        method = request["method"]
        if method == "eth_call":
            return "0xde0b6b3a7640000" if request["params"][0]["data"] == "0x18160ddd" else "0x12"
        return {
            "eth_chainId": "0x1",
            "eth_blockNumber": "0x123",
            "eth_getCode": "0x60016002",
        }[method]

    adapter = EVMTokenContractResearch(rpc_call=rpc, endpoints={"eip155:1": "https://rpc.example"})
    rows = adapter.fetch_token_observations("eip155:1", ADDRESS)
    assert {row.metric_name for row in rows} == {
        "evm_contract_bytecode_bytes", "evm_latest_block_number", "erc20_total_supply",
    }
    supply = next(row for row in rows if row.metric_name == "erc20_total_supply")
    assert supply.value == 1.0
    assert all(row.verification_status == "UNVERIFIED" for row in rows)
    assert all(row.network_id == "eip155:1" for row in rows)


def test_evm_rpc_rejects_chain_id_mismatch_before_contract_calls():
    calls = []
    def rpc(url, request):
        calls.append(request["method"])
        return "0x38" if request["method"] == "eth_chainId" else "0x1"

    adapter = EVMTokenContractResearch(rpc_call=rpc, endpoints={"eip155:1": "https://rpc.example"})
    with pytest.raises(EVMSourceUnavailable, match="chain ID"):
        adapter.fetch_token_observations("eip155:1", ADDRESS)
    assert calls == ["eth_chainId"]


def test_evm_rpc_empty_code_is_not_reported_as_token():
    def rpc(url, request):
        return {"eth_chainId": "0x1", "eth_blockNumber": "0x1", "eth_getCode": "0x"}[request["method"]]

    adapter = EVMTokenContractResearch(rpc_call=rpc, endpoints={"eip155:1": "https://rpc.example"})
    assert adapter.fetch_token_observations("eip155:1", ADDRESS) == []


def test_evm_rpc_rejects_malformed_bytecode_and_rpc_result():
    def rpc(url, request):
        return {"eth_chainId": "0x1", "eth_blockNumber": "0x1", "eth_getCode": "0xnothex"}[request["method"]]

    adapter = EVMTokenContractResearch(rpc_call=rpc, endpoints={"eip155:1": "https://rpc.example"})
    with pytest.raises(EVMSourceUnavailable, match="bytecode"):
        adapter.fetch_token_observations("eip155:1", ADDRESS)


def test_evm_rpc_does_not_treat_missing_supply_as_zero():
    def rpc(url, request):
        if request["method"] == "eth_chainId":
            return "0x1"
        if request["method"] == "eth_blockNumber":
            return "0x10"
        if request["method"] == "eth_getCode":
            return "0x6000"
        return None

    adapter = EVMTokenContractResearch(rpc_call=rpc, endpoints={"eip155:1": "https://rpc.example"})
    rows = adapter.fetch_token_observations("eip155:1", ADDRESS)
    assert {row.metric_name for row in rows} == {
        "evm_contract_bytecode_bytes", "evm_latest_block_number",
    }


def test_evm_rpc_non_erc20_contract_keeps_chain_observations_without_fake_supply():
    def rpc(url, request):
        return {
            "eth_chainId": "0x1",
            "eth_blockNumber": "0x123",
            "eth_getCode": "0x60016002",
            "eth_call": "0x",
        }[request["method"]]

    adapter = EVMTokenContractResearch(rpc_call=rpc, endpoints={"eip155:1": "https://rpc.example"})
    rows = adapter.fetch_token_observations("eip155:1", ADDRESS)
    assert {row.metric_name for row in rows} == {
        "evm_contract_bytecode_bytes", "evm_latest_block_number",
    }


def test_evm_rpc_supply_observation_retains_exact_raw_uint256_provenance():
    raw = str(2**200)
    def rpc(url, request):
        method = request["method"]
        if method == "eth_call":
            return hex(int(raw)) if request["params"][0]["data"] == "0x18160ddd" else "0x12"
        return {
            "eth_chainId": "0x1",
            "eth_blockNumber": "0x123",
            "eth_getCode": "0x60016002",
        }[method]

    adapter = EVMTokenContractResearch(rpc_call=rpc, endpoints={"eip155:1": "https://rpc.example"})
    row = next(x for x in adapter.fetch_token_observations("eip155:1", ADDRESS) if x.metric_name == "erc20_total_supply")
    from decimal import Decimal
    assert row.value == Decimal(2**200) / (Decimal(10) ** 18)
    assert raw in row.methodology
