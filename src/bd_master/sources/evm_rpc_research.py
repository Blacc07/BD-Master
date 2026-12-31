"""Read-only public EVM JSON-RPC token contract research.

Only explicitly allowlisted public RPC endpoints are used. The adapter performs
no signing, wallet access, transactions or writes. Public RPC availability and
commercial-use terms must be rechecked before production reliance.
"""
from __future__ import annotations

import json
import math
from decimal import Decimal
import re
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from bd_master.research.market_data import MarketObservation


RPC_ENDPOINTS = {
    "eip155:1": "https://ethereum-rpc.publicnode.com",
    "eip155:56": "https://bsc-rpc.publicnode.com",
    "eip155:8453": "https://base-rpc.publicnode.com",
    "eip155:42161": "https://arbitrum-one-rpc.publicnode.com",
    "eip155:137": "https://polygon-bor-rpc.publicnode.com",
    "eip155:43114": "https://avalanche-c-chain-rpc.publicnode.com",
    "eip155:10": "https://optimism-rpc.publicnode.com",
}
_ADDRESS = re.compile(r"^0x[a-fA-F0-9]{40}$")
MAX_RESPONSE_BYTES = 256_000
TIMEOUT_SECONDS = 10
USER_AGENT = "BD-Master-PublicResearch/0.2 (+https://github.com/Blacc07/BD-Master)"


class EVMSourceUnavailable(RuntimeError):
    pass


def _rpc_post(url: str, payload: dict):
    request = Request(
        url, data=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
        method="POST",
        headers={"User-Agent": USER_AGENT, "Accept": "application/json",
                 "Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        raise EVMSourceUnavailable(f"EVM RPC HTTP error: {exc.code}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise EVMSourceUnavailable(f"EVM RPC unavailable: {exc}") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise EVMSourceUnavailable("EVM RPC response exceeded size limit")
    try:
        result = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EVMSourceUnavailable("EVM RPC returned invalid JSON") from exc
    if not isinstance(result, dict) or result.get("id") != payload["id"]:
        raise EVMSourceUnavailable("EVM RPC response ID/shape mismatch")
    if result.get("error"):
        raise EVMSourceUnavailable("EVM RPC returned an error")
    return result.get("result")


def _hex_int(value, field: str) -> int:
    if not isinstance(value, str) or not re.fullmatch(r"0x[0-9a-fA-F]+", value):
        raise EVMSourceUnavailable(f"Invalid EVM RPC field: {field}")
    return int(value, 16)


class EVMTokenContractResearch:
    """Read chain identity, code and ERC-20 total supply at latest block."""

    provider_id = "publicnode-json-rpc"

    def __init__(self, rpc_call=_rpc_post, endpoints: dict | None = None):
        self._rpc_call = rpc_call
        self._endpoints = dict(RPC_ENDPOINTS if endpoints is None else endpoints)

    def _call(self, url: str, method: str, params: list):
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        return self._rpc_call(url, payload)

    def fetch_token_observations(self, network_id: str, address: str) -> list[MarketObservation]:
        if network_id not in self._endpoints:
            raise ValueError("network is not configured for public EVM RPC research")
        if not isinstance(address, str) or not _ADDRESS.fullmatch(address):
            raise ValueError("address must be an exact 20-byte EVM contract address")
        url = self._endpoints[network_id]
        chain_hex = self._call(url, "eth_chainId", [])
        chain_id = _hex_int(chain_hex, "eth_chainId")
        expected = int(network_id.split(":", 1)[1])
        if chain_id != expected:
            raise EVMSourceUnavailable("RPC endpoint chain ID does not match requested network")
        block_hex = self._call(url, "eth_blockNumber", [])
        block_number = _hex_int(block_hex, "eth_blockNumber")
        code = self._call(url, "eth_getCode", [address, "latest"])
        if not isinstance(code, str) or not re.fullmatch(r"0x(?:[0-9a-fA-F]{2})*", code):
            raise EVMSourceUnavailable("Invalid contract bytecode response")
        if code == "0x":
            return []
        retrieved = datetime.now(timezone.utc).isoformat()
        common = dict(
            network_id=network_id, asset_identifier=address.lower(),
            venue_id="onchain:latest", provider_id=self.provider_id,
            source_url=url, retrieved_at=retrieved,
            verification_status="UNVERIFIED",
        )
        rows = [
            MarketObservation(
                **common, metric_name="evm_contract_bytecode_bytes",
                value=float((len(code) - 2) // 2), unit="bytes",
                period_start=None, period_end=retrieved,
                methodology="eth_getCode at latest block; byte length only, not a security audit.",
            ),
            MarketObservation(
                **common, metric_name="evm_latest_block_number",
                value=float(block_number), unit="block",
                period_start=None, period_end=retrieved,
                methodology="eth_blockNumber from chain-ID-verified public RPC.",
            ),
        ]
        supply_hex = self._call(
            url, "eth_call", [{"to": address, "data": "0x18160ddd"}, "latest"]
        )
        # Non-ERC-20 contracts commonly return empty data for totalSupply().
        # Preserve bytecode/block observations and omit unsupported token metrics.
        if isinstance(supply_hex, str) and re.fullmatch(r"0x[0-9a-fA-F]+", supply_hex):
            supply_raw = _hex_int(supply_hex, "totalSupply")
            decimals_hex = self._call(
                url, "eth_call", [{"to": address, "data": "0x313ce567"}, "latest"]
            )
            if isinstance(decimals_hex, str) and re.fullmatch(r"0x[0-9a-fA-F]+", decimals_hex):
                decimals = _hex_int(decimals_hex, "decimals")
                if decimals > 255:
                    raise EVMSourceUnavailable("ERC-20 decimals outside uint8 range")
                supply = Decimal(f"{supply_raw}e-{decimals}")  # exact coefficient/exponent; no context rounding
                if not supply.is_finite():
                    raise EVMSourceUnavailable("Non-finite ERC-20 total supply")
                rows.append(MarketObservation(
                    **common, metric_name="erc20_total_supply",
                    value=supply, unit="tokens",
                    period_start=None, period_end=retrieved,
                    methodology=f"ERC-20 totalSupply() raw base units {supply_raw} and decimals {decimals} at latest block {block_number}; exact Decimal value persisted; contract-reported supply, not circulating supply.",
                ))
        return rows
