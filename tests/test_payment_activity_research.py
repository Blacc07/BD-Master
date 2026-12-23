from copy import deepcopy

import pytest

from bd_master.sources.company_wallet_evidence import record_wallet_disclosure
from bd_master.sources.payment_activity_research import (
    PaymentActivityEvidenceError,
    build_wallet_transfer_activity,
)

WALLET = "0x" + "a" * 40
OTHER = "0x" + "b" * 40
TOKEN = "0x" + "c" * 40
TX = "0x" + "1" * 64
BLOCK_HASH = "0x" + "2" * 64
TIME = "2026-12-23T09:00:00+00:00"


def disclosure(**overrides):
    values = {
        "company_name": "Example Payments",
        "official_site_url": "https://example.com",
        "source_page_url": "https://example.com/docs/wallet",
        "source_page_title": "Wallet information",
        "excerpt": f"Our settlement wallet address is {WALLET} for reference only.",
        "observed_at": TIME,
        "chain_id": "1",
        "wallet_address": WALLET,
    }
    values.update(overrides)
    return record_wallet_disclosure(**values)


def transfer(**overrides):
    values = {
        "chain_id": 1,
        "token_contract": TOKEN,
        "from_address": OTHER,
        "to_address": WALLET,
        "raw_amount": "1250000",
        "token_decimals": 6,
        "transaction_hash": TX,
        "block_hash": BLOCK_HASH,
        "block_number": 120,
        "log_index": 0,
        "removed": False,
    }
    values.update(overrides)
    return values


def observation(rows=None, **overrides):
    rows = [transfer()] if rows is None else rows
    values = {
        "source_name": "evm_erc20_transfer_logs",
        "source_url": "https://rpc.example.net",
        "observed_at": TIME,
        "chain_id": 1,
        "token_contract": TOKEN,
        "block_range": {"from": 100, "to": 150},
        "transfer_count": len(rows),
        "transfers": rows,
        "qualification_usable": False,
        "activity_type": "ERC20_TOKEN_TRANSFER",
    }
    values.update(overrides)
    return values


def test_joins_exact_disclosed_wallet_and_preserves_non_payment_status():
    result = build_wallet_transfer_activity(disclosure(), observation())
    assert result["record_type"] == "ATTRIBUTED_WALLET_TRANSFER_ACTIVITY_CANDIDATE"
    assert result["observed_transfer_count"] == 1
    assert result["inbound_transfer_count_relative_to_disclosed_wallet"] == 1
    assert result["observed_raw_amount_sum"] == "1250000"
    assert result["payment_activity_proven"] is False
    assert result["qualification_usable"] is False


def test_counts_repeat_activity_and_deduplicates_same_log():
    first = transfer()
    second = transfer(
        transaction_hash="0x" + "3" * 64,
        block_number=121,
        log_index=1,
        from_address="0x" + "d" * 40,
        raw_amount="2500000",
    )
    result = build_wallet_transfer_activity(disclosure(), observation([first, second, first]))
    assert result["observed_transfer_count"] == 2
    assert result["inbound_transfer_count_relative_to_disclosed_wallet"] == 2
    assert result["distinct_counterparty_address_count"] == 2
    assert result["observed_raw_amount_sum"] == "3750000"


def test_ignores_token_transfers_that_do_not_involve_disclosed_wallet():
    unrelated = transfer(
        from_address="0x" + "e" * 40,
        to_address="0x" + "f" * 40,
        transaction_hash="0x" + "5" * 64,
        log_index=2,
    )
    result = build_wallet_transfer_activity(
        disclosure(), observation([transfer(), unrelated])
    )
    assert result["observed_transfer_count"] == 1
    assert result["distinct_counterparty_address_count"] == 1
    assert result["observed_raw_amount_sum"] == "1250000"


def test_counts_outbound_separately_from_inbound():
    row = transfer(from_address=WALLET, to_address=OTHER)
    result = build_wallet_transfer_activity(disclosure(), observation([row]))
    assert result["outbound_transfer_count_relative_to_disclosed_wallet"] == 1
    assert result["inbound_transfer_count_relative_to_disclosed_wallet"] == 0


def test_rejects_chain_mismatch():
    with pytest.raises(PaymentActivityEvidenceError, match="chain IDs"):
        build_wallet_transfer_activity(disclosure(), observation(chain_id=137))


def test_rejects_token_contract_mismatch():
    with pytest.raises(PaymentActivityEvidenceError, match="token contract"):
        build_wallet_transfer_activity(disclosure(), observation([transfer(token_contract=OTHER)]))


def test_rejects_wallet_disclosure_for_wrong_schema_or_unverified_flag_changed():
    bad = disclosure()
    bad["ownership_cryptographically_verified"] = True
    with pytest.raises(PaymentActivityEvidenceError, match="unverified ownership"):
        build_wallet_transfer_activity(bad, observation())


def test_empty_window_is_explicitly_empty_not_no_payments():
    result = build_wallet_transfer_activity(disclosure(), observation([]))
    assert result["observed_transfer_count"] == 0
    assert "not that no payments occurred" in result["limitations"][-2]


def test_rejects_mismatched_transfer_count():
    with pytest.raises(PaymentActivityEvidenceError, match="transfer_count"):
        build_wallet_transfer_activity(disclosure(), observation([transfer()], transfer_count=4))


def test_rejects_rows_outside_requested_block_range():
    with pytest.raises(PaymentActivityEvidenceError, match="outside"):
        build_wallet_transfer_activity(disclosure(), observation([transfer(block_number=999)]))


def test_rejects_naive_timestamps_and_non_https_sources():
    with pytest.raises(PaymentActivityEvidenceError, match="timezone"):
        build_wallet_transfer_activity(disclosure(), observation(observed_at="2026-12-23T09:00:00"))
    with pytest.raises(PaymentActivityEvidenceError, match="HTTPS"):
        build_wallet_transfer_activity(disclosure(), observation(source_url="http://rpc.example.net"))


def test_does_not_mix_token_decimals():
    second = transfer(transaction_hash="0x" + "4" * 64, log_index=1, token_decimals=18)
    with pytest.raises(PaymentActivityEvidenceError, match="decimals"):
        build_wallet_transfer_activity(disclosure(), observation([transfer(), second]))


def test_rejects_qualification_usable_input():
    with pytest.raises(PaymentActivityEvidenceError, match="non-qualifying"):
        build_wallet_transfer_activity(disclosure(), observation(qualification_usable=True))



def test_daily_utc_buckets_are_built_only_from_block_timestamps():
    first = transfer(block_timestamp_utc="2026-12-22T23:59:00+00:00", block_timestamp_unix=1797983940)
    second = transfer(
        transaction_hash="0x" + "6" * 64, log_index=1,
        block_timestamp_utc="2026-12-23T00:01:00+00:00", block_timestamp_unix=1797984060,
    )
    result = build_wallet_transfer_activity(disclosure(), observation([first, second]))
    assert [row["date_utc"] for row in result["daily_activity_utc"]] == ["2026-12-22", "2026-12-23"]
    assert result["daily_activity_utc"][0]["transfer_count"] == 1
    assert result["daily_activity_status"] == "available_from_verified_block_headers"


def test_rejects_partial_block_timestamp_enrichment():
    first = transfer(block_timestamp_utc="2026-12-23T00:01:00+00:00")
    second = transfer(transaction_hash="0x" + "7" * 64, log_index=1)
    with pytest.raises(PaymentActivityEvidenceError, match="all retained"):
        build_wallet_transfer_activity(disclosure(), observation([first, second]))


def test_joins_contract_reported_metadata_only_when_exact_chain_and_contract_match():
    metadata = {
        "metadata_source": "on_chain_eth_call",
        "source_url": "https://rpc.example.net",
        "observed_at": TIME,
        "chain_id": 1,
        "token_contract": TOKEN,
        "metadata_fields": {"name": "Example USD", "symbol": "EUSD", "decimals": 6},
        "metadata_complete": True,
        "contract_reported_metadata_only": True,
        "qualification_usable": False,
    }
    result = build_wallet_transfer_activity(disclosure(), observation(), metadata)
    assert result["token_metadata"]["metadata_fields"]["symbol"] == "EUSD"
    assert result["token_metadata"]["stablecoin_status_verified"] is False


def test_rejects_contract_metadata_for_another_token():
    metadata = {
        "metadata_source": "on_chain_eth_call", "source_url": "https://rpc.example.net",
        "observed_at": TIME, "chain_id": 1, "token_contract": OTHER,
        "metadata_fields": {"decimals": 6}, "qualification_usable": False,
    }
    with pytest.raises(PaymentActivityEvidenceError, match="does not match"):
        build_wallet_transfer_activity(disclosure(), observation(), metadata)


def test_rejects_decimals_that_conflict_with_on_chain_contract_metadata():
    metadata = {
        "metadata_source": "on_chain_eth_call", "source_url": "https://rpc.example.net",
        "observed_at": TIME, "chain_id": 1, "token_contract": TOKEN,
        "metadata_fields": {"decimals": 18}, "qualification_usable": False,
    }
    with pytest.raises(PaymentActivityEvidenceError, match="decimals"):
        build_wallet_transfer_activity(disclosure(), observation(), metadata)
