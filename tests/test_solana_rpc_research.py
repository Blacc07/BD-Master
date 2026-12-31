import pytest
from bd_master.sources.solana_rpc_research import SolanaSourceUnavailable, SolanaTokenResearch

MINT = "So11111111111111111111111111111111111111112"


def test_solana_rpc_returns_finalized_slot_and_token_supply():
    def rpc(url, request):
        return {
            "getSlot": 123456,
            "getAccountInfo": {"value": {"owner": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "data": ["", "base64"]}},
            "getTokenSupply": {"value": {"amount": "1000000", "decimals": 6, "uiAmountString": "1"}},
        }[request["method"]]
    rows = SolanaTokenResearch(rpc).fetch_token_observations(MINT)
    assert {x.metric_name for x in rows} == {"solana_finalized_slot", "solana_token_supply"}
    assert next(x for x in rows if x.metric_name == "solana_token_supply").value == 1
    assert all(x.network_id == "solana" and x.verification_status == "UNVERIFIED" for x in rows)


def test_solana_rpc_rejects_invalid_mint_before_network_call():
    calls = []
    adapter = SolanaTokenResearch(lambda url, req: calls.append(req))
    with pytest.raises(ValueError, match="base58"):
        adapter.fetch_token_observations("not-a-solana-address")
    assert calls == []


def test_solana_rpc_missing_account_is_not_reported_as_token():
    def rpc(url, request):
        return {"getSlot": 10, "getAccountInfo": {"value": None}}[request["method"]]
    assert SolanaTokenResearch(rpc).fetch_token_observations(MINT) == []


def test_solana_rpc_rejects_invalid_supply_and_never_defaults_to_zero():
    def rpc(url, request):
        return {
            "getSlot": 10,
            "getAccountInfo": {"value": {"owner": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "data": ["", "base64"]}},
            "getTokenSupply": {"value": {"amount": "NaN", "decimals": 6, "uiAmountString": "0"}},
        }[request["method"]]
    with pytest.raises(SolanaSourceUnavailable, match="supply fields"):
        SolanaTokenResearch(rpc).fetch_token_observations(MINT)


def test_solana_rpc_rejects_non_token_program_owned_account():
    def rpc(url, request):
        return {
            "getSlot": 10,
            "getAccountInfo": {"value": {"owner": "11111111111111111111111111111111", "data": ["", "base64"]}},
        }[request["method"]]
    with pytest.raises(SolanaSourceUnavailable, match="SPL Token"):
        SolanaTokenResearch(rpc).fetch_token_observations(MINT)


def test_solana_rpc_validates_decoded_public_key_length():
    calls = []
    adapter = SolanaTokenResearch(lambda url, req: calls.append(req))
    with pytest.raises(ValueError, match="base58"):
        adapter.fetch_token_observations("1111111111111111111111111111111")
    assert calls == []



def test_solana_supply_uses_raw_amount_without_float_rounding():
    from decimal import Decimal
    raw = str(2**200)
    def rpc(url, request):
        return {
            "getSlot": 123,
            "getAccountInfo": {"value": {"owner": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "data": ["", "base64"]}},
            "getTokenSupply": {"value": {"amount": raw, "decimals": 9, "uiAmountString": "display-only"}},
        }[request["method"]]
    row = next(x for x in SolanaTokenResearch(rpc).fetch_token_observations(MINT)
               if x.metric_name == "solana_token_supply")
    assert row.value == Decimal(f"{raw}e-9")
