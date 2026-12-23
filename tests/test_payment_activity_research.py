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
