"""Bounded EVM ERC-20 transfer observations; never labels transfers as payments."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import urlparse

TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
_ADDRESS = re.compile(r"^0x[0-9a-fA-F]{40}$")
_HASH = re.compile(r"^0x[0-9a-fA-F]{64}$")


class ChainResearchUnavailable(RuntimeError):
    """The configured public RPC could not provide a trustworthy response."""


def _default_transport(url: str, *, payload: dict[str, Any], timeout: float, max_bytes: int) -> Any:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "BD-Master/0.1 (+read-only research)"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(max_bytes + 1)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ChainResearchUnavailable(f"RPC request failed: {exc}") from exc
    if len(raw) > max_bytes:
        raise ChainResearchUnavailable("RPC response exceeded the configured size limit")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ChainResearchUnavailable("RPC returned invalid JSON") from exc


class EvmErc20TransferResearch:
    """Read-only ERC-20 Transfer log adapter for one explicit chain/token/range.

    Results are token-transfer observations only. They are not evidence of
    merchant acceptance, payment intent, revenue, or company attribution.
    """

    name = "evm_erc20_transfer_logs"
    MAX_BLOCK_SPAN = 2_000
    MAX_LOGS = 5_000
    MAX_RESPONSE_BYTES = 2_000_000

    def __init__(
        self,
        rpc_url: str,
        *,
        chain_id: int,
        transport: Callable[..., Any] | None = None,
        timeout: float = 10.0,
    ):
        parsed = urlparse(rpc_url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("RPC URL must be an HTTPS URL without embedded credentials")
        if not isinstance(chain_id, int) or isinstance(chain_id, bool) or chain_id <= 0:
            raise ValueError("chain_id must be a positive integer")
        if not 0 < timeout <= 30:
            raise ValueError("timeout must be between 0 and 30 seconds")
        self.rpc_url = rpc_url
        self.chain_id = chain_id
        self.transport = transport or _default_transport
        self.timeout = timeout
        self._request_id = 1

    def _rpc(self, method: str, params: list[Any]) -> Any:
        payload = {"jsonrpc": "2.0", "method": method, "params": params, "id": self._request_id}
        self._request_id += 1
        try:
            response = self.transport(
                self.rpc_url, payload=payload, timeout=self.timeout,
                max_bytes=self.MAX_RESPONSE_BYTES,
            )
        except ChainResearchUnavailable:
            raise
        except Exception as exc:
            raise ChainResearchUnavailable(f"RPC transport failed: {exc}") from exc
        if not isinstance(response, dict) or response.get("jsonrpc") != "2.0":
            raise ChainResearchUnavailable("RPC response envelope is malformed")
        if response.get("id") != payload["id"]:
            raise ChainResearchUnavailable("RPC response id does not match request")
        if response.get("error") is not None:
            raise ChainResearchUnavailable(f"RPC error: {response['error']}")
        if "result" not in response:
            raise ChainResearchUnavailable("RPC response has no result")
        return response["result"]

    def fetch_transfers(
        self,
        token_contract: str,
        *,
        from_block: int,
        to_block: int,
        token_decimals: int,
        token_label: str | None = None,
    ) -> dict[str, Any]:
        if not _ADDRESS.fullmatch(token_contract):
            raise ValueError("token_contract must be an exact 20-byte EVM address")
        if any(not isinstance(v, int) or isinstance(v, bool) for v in (from_block, to_block)):
            raise ValueError("block bounds must be integers")
        if from_block < 0 or to_block < from_block:
            raise ValueError("invalid inclusive block range")
        if to_block - from_block + 1 > self.MAX_BLOCK_SPAN:
            raise ValueError(f"block range exceeds {self.MAX_BLOCK_SPAN} blocks")
        if not isinstance(token_decimals, int) or isinstance(token_decimals, bool) or not 0 <= token_decimals <= 36:
            raise ValueError("token_decimals must be an integer from 0 to 36")

        observed_at = datetime.now(timezone.utc).isoformat()
        rpc_chain = self._rpc("eth_chainId", [])
        try:
            actual_chain_id = int(rpc_chain, 16)
        except (TypeError, ValueError) as exc:
            raise ChainResearchUnavailable("RPC returned an invalid chain id") from exc
        if actual_chain_id != self.chain_id:
            raise ChainResearchUnavailable(
                f"RPC chain id mismatch: expected {self.chain_id}, received {actual_chain_id}"
            )

        logs = self._rpc("eth_getLogs", [{
            "fromBlock": hex(from_block),
            "toBlock": hex(to_block),
            "address": token_contract,
            "topics": [TRANSFER_TOPIC],
        }])
        if not isinstance(logs, list):
            raise ChainResearchUnavailable("eth_getLogs result must be an array")
        if len(logs) > self.MAX_LOGS:
            raise ChainResearchUnavailable("RPC returned more logs than the adapter safety limit")

        transfers = []
        for log in logs:
            if not isinstance(log, dict):
                raise ChainResearchUnavailable("RPC returned a malformed log")
            if str(log.get("address", "")).lower() != token_contract.lower():
                raise ChainResearchUnavailable("RPC returned a log from a different contract")
            topics = log.get("topics")
            data = log.get("data")
            if not isinstance(topics, list) or len(topics) != 3 or topics[0] != TRANSFER_TOPIC:
                raise ChainResearchUnavailable("Transfer log has an invalid topic layout")
            if not all(isinstance(t, str) and re.fullmatch(r"0x[0-9a-fA-F]{64}", t) for t in topics):
                raise ChainResearchUnavailable("Transfer log contains malformed topics")
            if not isinstance(data, str) or not re.fullmatch(r"0x[0-9a-fA-F]{64}", data):
                raise ChainResearchUnavailable("Transfer log contains malformed uint256 data")
            tx_hash, block_hash = log.get("transactionHash"), log.get("blockHash")
            if not isinstance(tx_hash, str) or not _HASH.fullmatch(tx_hash):
                raise ChainResearchUnavailable("Transfer log has an invalid transaction hash")
            if not isinstance(block_hash, str) or not _HASH.fullmatch(block_hash):
                raise ChainResearchUnavailable("Transfer log has an invalid block hash")
            try:
                block_number = int(log["blockNumber"], 16)
                log_index = int(log["logIndex"], 16)
            except (KeyError, TypeError, ValueError) as exc:
                raise ChainResearchUnavailable("Transfer log has invalid block/log indexes") from exc
            if not from_block <= block_number <= to_block:
                raise ChainResearchUnavailable("RPC returned a log outside the requested block range")
            raw_amount = int(data, 16)
            if token_decimals:
                amount_decimal = f"{raw_amount // (10 ** token_decimals)}.{raw_amount % (10 ** token_decimals):0{token_decimals}d}"
            else:
                amount_decimal = str(raw_amount)
            transfers.append({
                "chain_id": self.chain_id,
                "token_contract": token_contract.lower(),
                "token_label": token_label,
                "from_address": "0x" + topics[1][-40:].lower(),
                "to_address": "0x" + topics[2][-40:].lower(),
                "raw_amount": str(int(data, 16)),
                "token_decimals": token_decimals,
                "amount_decimal": amount_decimal,
                "transaction_hash": tx_hash.lower(),
                "block_hash": block_hash.lower(),
                "block_number": block_number,
                "log_index": log_index,
                "removed": bool(log.get("removed", False)),
            })

        return {
            "source_name": self.name,
            "source_url": self.rpc_url,
            "observed_at": observed_at,
            "chain_id": self.chain_id,
            "token_contract": token_contract.lower(),
            "block_range": {"from": from_block, "to": to_block},
            "transfer_count": len(transfers),
            "transfers": transfers,
            "qualification_usable": False,
            "activity_type": "ERC20_TOKEN_TRANSFER",
            "interpretation": (
                "Raw token transfer observations only. They do not establish stablecoin status, "
                "merchant wallet ownership, payment intent, customer activity, revenue, or "
                "crypto-payment product adoption."
            ),
            "warnings": [
                "Do not classify transfers as merchant payments without separately verified first-party wallet attribution and payment-use evidence.",
                "Do not feed raw transfer counts or amounts into payment_activity qualification metrics.",
                "Token decimals and label are caller-supplied metadata and are not independently verified by this adapter.",
                "The RPC endpoint is shared/public infrastructure and may be rate-limited or incomplete.",
            ],
        }
