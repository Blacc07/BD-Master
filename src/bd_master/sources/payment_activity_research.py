"""Conservatively join first-party wallet disclosures to raw EVM transfer observations.

This produces an auditable activity candidate only. It never labels transfers as
payments, verifies wallet ownership, or creates qualification-usable metrics.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime

_ADDRESS = re.compile(r"^0x[a-fA-F0-9]{40}$")
_HASH = re.compile(r"^0x[a-fA-F0-9]{64}$")


class PaymentActivityEvidenceError(ValueError):
    """Inputs cannot be safely joined or are missing required provenance."""


def _timestamp(value: object, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise PaymentActivityEvidenceError(f"{field} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise PaymentActivityEvidenceError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise PaymentActivityEvidenceError(f"{field} must include a timezone")
    return parsed.isoformat()


def _https_url(value: object, field: str) -> str:
    from urllib.parse import urlparse
    if not isinstance(value, str):
        raise PaymentActivityEvidenceError(f"{field} must be an HTTPS URL")
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise PaymentActivityEvidenceError(f"{field} must be a credential-free HTTPS URL")
    return value


def build_wallet_transfer_activity(
    wallet_disclosure: dict,
    transfer_observation: dict,
) -> dict:
    """Summarize bounded transfer logs for the exact first-party disclosed wallet.

    The disclosure remains a candidate attribution only. Direction is relative
    to the disclosed address and must not be interpreted as business receipts,
    payouts, customer activity, or payment flows.
    """
    if not isinstance(wallet_disclosure, dict) or not isinstance(transfer_observation, dict):
        raise PaymentActivityEvidenceError("wallet disclosure and transfer observation must be objects")

    if wallet_disclosure.get("evidence_type") != "FIRST_PARTY_WALLET_DISCLOSURE":
        raise PaymentActivityEvidenceError("a first-party wallet disclosure candidate is required")
    if wallet_disclosure.get("attribution_status") != "FIRST_PARTY_DISCLOSURE_CANDIDATE":
        raise PaymentActivityEvidenceError("wallet disclosure status is not a supported candidate")
    if wallet_disclosure.get("ownership_cryptographically_verified") is not False:
        raise PaymentActivityEvidenceError("wallet disclosure must preserve unverified ownership status")
    if wallet_disclosure.get("qualification_usable") is not False:
        raise PaymentActivityEvidenceError("wallet disclosure must remain non-qualifying")

    if transfer_observation.get("activity_type") != "ERC20_TOKEN_TRANSFER":
        raise PaymentActivityEvidenceError("transfer observation must be raw ERC-20 transfer logs")
    if transfer_observation.get("qualification_usable") is not False:
        raise PaymentActivityEvidenceError("raw transfer observation must remain non-qualifying")

    company = wallet_disclosure.get("company_name")
    wallet = wallet_disclosure.get("wallet_address")
    chain = wallet_disclosure.get("chain_id")
    token = transfer_observation.get("token_contract")
    if not isinstance(company, str) or not company.strip():
        raise PaymentActivityEvidenceError("company name is required")
    if not isinstance(wallet, str) or not _ADDRESS.fullmatch(wallet):
        raise PaymentActivityEvidenceError("disclosed wallet address is malformed")
    if not isinstance(chain, str) or not re.fullmatch(r"[1-9][0-9]{0,8}", chain):
        raise PaymentActivityEvidenceError("disclosed chain id is malformed")
    if not isinstance(token, str) or not _ADDRESS.fullmatch(token):
        raise PaymentActivityEvidenceError("observed token contract is malformed")
    if transfer_observation.get("chain_id") != int(chain):
        raise PaymentActivityEvidenceError("wallet disclosure and transfer observation chain IDs do not match")

    disclosure_url = _https_url(wallet_disclosure.get("source_page_url"), "wallet disclosure source_page_url")
    rpc_url = _https_url(transfer_observation.get("source_url"), "transfer observation source_url")
    disclosure_time = _timestamp(wallet_disclosure.get("observed_at"), "wallet disclosure observed_at")
    rpc_time = _timestamp(transfer_observation.get("observed_at"), "transfer observation observed_at")

    block_range = transfer_observation.get("block_range")
    if not isinstance(block_range, dict):
        raise PaymentActivityEvidenceError("bounded block_range metadata is required")
    start, end = block_range.get("from"), block_range.get("to")
    if (not isinstance(start, int) or isinstance(start, bool) or
            not isinstance(end, int) or isinstance(end, bool) or start < 0 or end < start):
        raise PaymentActivityEvidenceError("block_range bounds are invalid")

    transfers = transfer_observation.get("transfers")
    if not isinstance(transfers, list):
        raise PaymentActivityEvidenceError("transfers must be an array")

    seen = set()
    retained = []
    counterparties = set()
    inbound = outbound = 0
    total_raw = 0
    decimals = None
    for item in transfers:
        if not isinstance(item, dict):
            raise PaymentActivityEvidenceError("each transfer must be an object")
        if item.get("chain_id") != int(chain):
            raise PaymentActivityEvidenceError("transfer row chain ID does not match disclosure")
        if str(item.get("token_contract", "")).lower() != token.lower():
            raise PaymentActivityEvidenceError("transfer row token contract does not match observation")
        if not isinstance(item.get("from_address"), str) or not _ADDRESS.fullmatch(item["from_address"]):
            raise PaymentActivityEvidenceError("transfer row has invalid from_address")
        if not isinstance(item.get("to_address"), str) or not _ADDRESS.fullmatch(item["to_address"]):
            raise PaymentActivityEvidenceError("transfer row has invalid to_address")
        tx_hash = item.get("transaction_hash")
        if not isinstance(tx_hash, str) or not _HASH.fullmatch(tx_hash):
            raise PaymentActivityEvidenceError("transfer row has invalid transaction hash")
        block_hash = item.get("block_hash")
        if not isinstance(block_hash, str) or not _HASH.fullmatch(block_hash):
            raise PaymentActivityEvidenceError("transfer row has invalid block hash")
        block = item.get("block_number")
        index = item.get("log_index")
        if (not isinstance(block, int) or isinstance(block, bool) or
                not isinstance(index, int) or isinstance(index, bool) or
                not start <= block <= end or index < 0):
            raise PaymentActivityEvidenceError("transfer row block/log index is outside the requested range")
        raw = item.get("raw_amount")
        if not isinstance(raw, str) or not raw.isdigit():
            raise PaymentActivityEvidenceError("raw_amount must be an unsigned integer string")
        row_decimals = item.get("token_decimals")
        if not isinstance(row_decimals, int) or isinstance(row_decimals, bool) or not 0 <= row_decimals <= 36:
            raise PaymentActivityEvidenceError("token_decimals must be an integer from 0 to 36")
        if decimals is None:
            decimals = row_decimals
        elif decimals != row_decimals:
            raise PaymentActivityEvidenceError("cannot aggregate rows with inconsistent token decimals")
        if item.get("removed") is True:
            continue

        key = (int(chain), tx_hash.lower(), index, token.lower())
        if key in seen:
            continue
        seen.add(key)
        source = item["from_address"].lower()
        destination = item["to_address"].lower()
        # The RPC result contains every transfer for this token in the range.
        # Keep only logs where the exact disclosed address is an endpoint.
        if wallet.lower() not in (source, destination):
            continue
        if source == wallet.lower():
            outbound += 1
            if destination != wallet.lower():
                counterparties.add(destination)
        if destination == wallet.lower():
            inbound += 1
            if source != wallet.lower():
                counterparties.add(source)
        total_raw += int(raw)
        retained.append({
            "chain_id": int(chain),
            "token_contract": token.lower(),
            "transaction_hash": tx_hash.lower(),
            "block_hash": block_hash.lower(),
            "block_number": block,
            "log_index": index,
            "from_address": source,
            "to_address": destination,
            "raw_amount": raw,
            "token_decimals": row_decimals,
        })

    if transfer_observation.get("transfer_count") != len(transfers):
        raise PaymentActivityEvidenceError("transfer_count does not match supplied transfer rows")

    return {
        "record_type": "ATTRIBUTED_WALLET_TRANSFER_ACTIVITY_CANDIDATE",
        "company_name": company.strip(),
        "attribution_status": "FIRST_PARTY_DISCLOSURE_CANDIDATE",
        "wallet_address": wallet.lower(),
        "chain_id": int(chain),
        "token_contract": token.lower(),
        "block_range": {"from": start, "to": end},
        "activity_window": "bounded_block_range_only",
        "observed_transfer_count": len(retained),
        "inbound_transfer_count_relative_to_disclosed_wallet": inbound,
        "outbound_transfer_count_relative_to_disclosed_wallet": outbound,
        "distinct_counterparty_address_count": len(counterparties),
        "observed_raw_amount_sum": str(total_raw),
        "token_decimals": decimals,
        "transfers": retained,
        "provenance": {
            "wallet_disclosure_source_url": disclosure_url,
            "wallet_disclosure_observed_at": disclosure_time,
            "transfer_source_url": rpc_url,
            "transfer_observed_at": rpc_time,
            "transfer_source_name": transfer_observation.get("source_name"),
        },
        "payment_activity_proven": False,
        "customer_adoption_proven": False,
        "merchant_adoption_proven": False,
        "revenue_proven": False,
        "wallet_ownership_cryptographically_verified": False,
        "qualification_usable": False,
        "interpretation": (
            "Repeated raw ERC-20 transfer observations were joined to an exact wallet address "
            "disclosed on a supplied official company domain. This is a candidate association only. "
            "Transfer direction is relative to that address; it does not identify business receipts, "
            "payouts, counterparties as customers, or payment intent."
        ),
        "limitations": [
            "An official-site wallet mention does not prove exclusive control or beneficial ownership.",
            "ERC-20 transfers do not establish that the token is a stablecoin or payment asset.",
            "Transfer counts and raw amounts are not payment counts, payment volume, revenue, or adoption.",
            "Block timestamps are not included by the current RPC adapter; no daily activity buckets are inferred.",
            "An empty result means no matching transfers were returned in this queried block range, not that no payments occurred.",
            "The supplied payment-use disclosure, if any, is separate and is not linked to these transfers by this function.",
        ],
    }
