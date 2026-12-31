import pytest
from bd_master.sources.sui_rpc_research import SuiCoinResearch, SuiSourceUnavailable

COIN = "0x2::sui::SUI"


def test_sui_rpc_returns_checkpoint_and_coin_supply():
    def rpc(url, request):
        return {
            "sui_getLatestCheckpointSequenceNumber": "12345",
            "suix_getCoinMetadata": {"decimals": 9, "name": "Sui", "symbol": "SUI"},
            "suix_getTotalSupply": {"value": "1000000000000"},
        }[request["method"]]
    rows = SuiCoinResearch(rpc).fetch_coin_observations(COIN)
    assert {r.metric_name for r in rows} == {"sui_latest_checkpoint", "sui_coin_total_supply"}
    assert next(r for r in rows if r.metric_name == "sui_coin_total_supply").value == 1000
    assert all(r.network_id == "sui" and r.verification_status == "UNVERIFIED" for r in rows)


def test_sui_rpc_rejects_noncanonical_move_type_before_call():
    calls = []
    with pytest.raises(ValueError, match="Move type"):
        SuiCoinResearch(lambda url, req: calls.append(req)).fetch_coin_observations("SUI")
    assert calls == []


def test_sui_rpc_missing_coin_metadata_is_not_zero_supply():
    def rpc(url, request):
        return {"sui_getLatestCheckpointSequenceNumber": "10",
                "suix_getCoinMetadata": None}[request["method"]]
    assert SuiCoinResearch(rpc).fetch_coin_observations(COIN) == []


def test_sui_rpc_rejects_malformed_supply():
    def rpc(url, request):
        return {"sui_getLatestCheckpointSequenceNumber": "10",
                "suix_getCoinMetadata": {"decimals": 9},
                "suix_getTotalSupply": {"value": "NaN"}}[request["method"]]
    with pytest.raises(SuiSourceUnavailable, match="total supply"):
        SuiCoinResearch(rpc).fetch_coin_observations(COIN)



def test_sui_supply_preserves_large_raw_integer_exactly():
    from decimal import Decimal
    raw = str(2**200)
    def rpc(url, request):
        return {
            "sui_getLatestCheckpointSequenceNumber": "12345",
            "suix_getCoinMetadata": {"decimals": 9, "name": "Sui", "symbol": "SUI"},
            "suix_getTotalSupply": {"value": raw},
        }[request["method"]]
    row = next(x for x in SuiCoinResearch(rpc).fetch_coin_observations(COIN)
               if x.metric_name == "sui_coin_total_supply")
    assert row.value == Decimal(f"{raw}e-9")
