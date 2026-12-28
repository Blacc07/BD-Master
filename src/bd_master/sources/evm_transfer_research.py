"""Bounded EVM ERC-20 transfer observations; never labels transfers as payments."""
from __future__ import annotations

import json
import re
import time
import urllib.error
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
_ADDRESS = re.compile(r"^0x[0-9a-fA-F]{40}$")
_HASH = re.compile(r"^0x[0-9a-fA-F]{64}$")


class ChainResearchUnavailable(RuntimeError):
    """The configured public RPC could not provide a trustworthy response."""


class _SameHostHTTPSRedirectHandler(HTTPRedirectHandler):
    """Prevent an RPC endpoint from redirecting requests to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        original = urlparse(req.full_url)
        target = urlparse(newurl)
        try:
            standard_port = target.port in (None, 443)
        except ValueError:
            standard_port = False
        if (
            target.scheme != "https" or not target.hostname
            or target.hostname.lower() != (original.hostname or "").lower()
            or target.username or target.password or not standard_port
        ):
            raise ChainResearchUnavailable(
                "RPC endpoint attempted an unsafe cross-host, non-HTTPS, or non-standard-port redirect"
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _default_transport(url: str, *, payload: dict[str, Any], timeout: float, max_bytes: int) -> Any:
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "BD-Master/0.1 (+read-only research)"},
        method="POST",
    )
    retryable_http_statuses = {408, 425, 429, 500, 502, 503, 504}
    for attempt in range(3):
        try:
            with build_opener(_SameHostHTTPSRedirectHandler()).open(request, timeout=timeout) as response:
                content_type = response.headers.get_content_type()
                if content_type not in {"application/json", "application/json-rpc"}:
                    raise ChainResearchUnavailable(
                        f"RPC returned unsupported content type: {content_type}"
                    )
                raw = response.read(max_bytes + 1)
            break
        except ChainResearchUnavailable:
            raise
        except urllib.error.HTTPError as exc:
            if exc.code not in retryable_http_statuses or attempt == 2:
                raise ChainResearchUnavailable(f"RPC request failed: HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt == 2:
                raise ChainResearchUnavailable(f"RPC request failed: {exc}") from exc
        time.sleep(min(0.5 * (2 ** attempt), 5.0))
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
        try:
            standard_port = parsed.port in (None, 443)
        except ValueError:
            standard_port = False
        if (
            parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or not standard_port
        ):
            raise ValueError("RPC URL must be credential-free HTTPS on standard port 443")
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

    @staticmethod
    def _decode_abi_string(value: str) -> str:
        """Decode standard ABI dynamic string or bytes32 token metadata."""
        if not isinstance(value, str) or not re.fullmatch(r"0x(?:[0-9a-fA-F]{2})*", value):
            raise ChainResearchUnavailable("Token metadata call returned malformed ABI data")
        raw = bytes.fromhex(value[2:])
        if not raw:
            raise ChainResearchUnavailable("Token metadata call returned empty ABI data")
        if len(raw) == 32:
            return raw.rstrip(b"\x00").decode("utf-8", errors="strict")
        if len(raw) < 64 or len(raw) % 32:
            raise ChainResearchUnavailable("Token metadata string has an invalid ABI layout")
        offset = int.from_bytes(raw[:32], "big")
        if offset + 32 > len(raw) or offset % 32:
            raise ChainResearchUnavailable("Token metadata string offset is invalid")
        length = int.from_bytes(raw[offset:offset + 32], "big")
        start = offset + 32
        if start + length > len(raw):
            raise ChainResearchUnavailable("Token metadata string length exceeds ABI data")
        return raw[start:start + length].decode("utf-8", errors="strict")

    def fetch_token_metadata(self, token_contract: str) -> dict[str, Any]:
        """Read ERC-20 decimals/name/symbol via eth_call from the exact contract.

        Values are contract-reported metadata, not proof of token legitimacy,
        stablecoin status, issuer identity, or fiat backing.
        """
        if not _ADDRESS.fullmatch(token_contract):
            raise ValueError("token_contract must be an exact 20-byte EVM address")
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

        def call(selector: str):
            return self._rpc("eth_call", [{"to": token_contract, "data": selector}, "latest"])

        errors = {}
        values = {}
        for field, selector in (("name", "0x06fdde03"), ("symbol", "0x95d89b41")):
            try:
                values[field] = self._decode_abi_string(call(selector))
            except (ChainResearchUnavailable, UnicodeDecodeError) as exc:
                values[field] = None
                errors[field] = str(exc)
        try:
            decimals_raw = call("0x313ce567")
            if not isinstance(decimals_raw, str) or not re.fullmatch(r"0x[0-9a-fA-F]{64}", decimals_raw):
                raise ChainResearchUnavailable("Token decimals call returned malformed ABI data")
            decimals = int(decimals_raw, 16)
            if decimals > 36:
                raise ChainResearchUnavailable("Token decimals value exceeds supported range")
            values["decimals"] = decimals
        except ChainResearchUnavailable as exc:
            values["decimals"] = None
            errors["decimals"] = str(exc)

        return {
            "source_name": self.name,
            "source_url": self.rpc_url,
            "observed_at": observed_at,
            "chain_id": self.chain_id,
            "token_contract": token_contract.lower(),
            "metadata_source": "on_chain_eth_call",
            "metadata_fields": values,
            "metadata_complete": all(values.get(key) is not None for key in ("name", "symbol", "decimals")),
            "field_errors": errors,
            "contract_reported_metadata_only": True,
            "stablecoin_status_verified": False,
            "issuer_identity_verified": False,
            "qualification_usable": False,
            "warnings": [
                "Contract-reported name, symbol, and decimals are not independently certified.",
                "Metadata does not prove token legitimacy, stablecoin status, issuer identity, reserves, redemption, or fiat backing.",
                "A malicious or non-standard contract can return misleading metadata.",
            ],
        }

    def _fetch_block_timestamp(self, block_number: int, expected_hash: str) -> dict[str, Any]:
        block = self._rpc("eth_getBlockByNumber", [hex(block_number), False])
        if not isinstance(block, dict):
            raise ChainResearchUnavailable(f"RPC returned no block header for block {block_number}")
        block_hash = block.get("hash")
        if not isinstance(block_hash, str) or not _HASH.fullmatch(block_hash):
            raise ChainResearchUnavailable(f"Block {block_number} has an invalid hash")
        if block_hash.lower() != expected_hash.lower():
            raise ChainResearchUnavailable(
                f"Block hash mismatch at {block_number}; possible reorg or inconsistent RPC response"
            )
        timestamp_hex = block.get("timestamp")
        if not isinstance(timestamp_hex, str) or not re.fullmatch(r"0x[0-9a-fA-F]+", timestamp_hex):
            raise ChainResearchUnavailable(f"Block {block_number} has an invalid timestamp")
        timestamp = int(timestamp_hex, 16)
        try:
            iso = datetime.fromtimestamp(timestamp, timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError) as exc:
            raise ChainResearchUnavailable(f"Block {block_number} timestamp is out of range") from exc
        return {"block_number": block_number, "block_hash": block_hash.lower(),
                "timestamp_unix": timestamp, "timestamp_utc": iso}

    def fetch_transfers(
        self,
        token_contract: str,
        *,
        from_block: int,
        to_block: int,
        token_decimals: int,
        token_label: str | None = None,
        include_block_timestamps: bool = True,
        max_timestamp_blocks: int = 200,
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
        if not isinstance(include_block_timestamps, bool):
            raise ValueError("include_block_timestamps must be a boolean")
        if not isinstance(max_timestamp_blocks, int) or isinstance(max_timestamp_blocks, bool) or not 1 <= max_timestamp_blocks <= 2_000:
            raise ValueError("max_timestamp_blocks must be an integer from 1 to 2000")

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

        block_timestamps = {}
        if include_block_timestamps and transfers:
            expected_hashes = {}
            for transfer in transfers:
                number = transfer["block_number"]
                prior = expected_hashes.setdefault(number, transfer["block_hash"])
                if prior.lower() != transfer["block_hash"].lower():
                    raise ChainResearchUnavailable(
                        f"Conflicting block hashes reported for block {number}"
                    )
            if len(expected_hashes) > max_timestamp_blocks:
                raise ChainResearchUnavailable(
                    f"Timestamp enrichment needs {len(expected_hashes)} block lookups; "
                    f"limit is {max_timestamp_blocks}. Split the block range."
                )
            for number, expected_hash in expected_hashes.items():
                block_timestamps[number] = self._fetch_block_timestamp(number, expected_hash)
            for transfer in transfers:
                transfer["block_timestamp_utc"] = block_timestamps[transfer["block_number"]]["timestamp_utc"]
                transfer["block_timestamp_unix"] = block_timestamps[transfer["block_number"]]["timestamp_unix"]

        return {
            "source_name": self.name,
            "source_url": self.rpc_url,
            "observed_at": observed_at,
            "chain_id": self.chain_id,
            "token_contract": token_contract.lower(),
            "block_range": {"from": from_block, "to": to_block},
            "transfer_count": len(transfers),
            "transfers": transfers,
            "block_timestamps": list(block_timestamps.values()),
            "timestamp_enrichment": "complete" if include_block_timestamps else "disabled",
            "token_metadata": None,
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
