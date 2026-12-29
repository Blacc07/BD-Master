"""Read-only TRON full-node account and block research."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from bd_master.research.market_data import MarketObservation


TRON_NODE_URL = "https://api.trongrid.io"
TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 256_000
USER_AGENT = "BD-Master-PublicResearch/0.2 (+https://github.com/Blacc07/BD-Master)"
_BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_HEX_ADDRESS = re.compile(r"^41[0-9a-fA-F]{40}$")


class TRONSourceUnavailable(RuntimeError):
    pass


def _decode_base58check(value: str) -> bytes:
    number = 0
    for char in value:
        if char not in _BASE58:
            raise ValueError("invalid TRON base58check address")
        number = number * 58 + _BASE58.index(char)
    decoded = number.to_bytes((number.bit_length() + 7) // 8, "big") if number else b""
    decoded = b"\x00" * (len(value) - len(value.lstrip("1"))) + decoded
    if len(decoded) != 25:
        raise ValueError("invalid TRON base58check address length")
    payload, checksum = decoded[:-4], decoded[-4:]
    expected = hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4]
    if checksum != expected or payload[0] != 0x41:
        raise ValueError("invalid TRON base58check checksum or network prefix")
    return payload


def _post_json(url: str, payload: dict):
    request = Request(url, data=json.dumps(payload, separators=(",", ":")).encode(),
        method="POST", headers={"User-Agent": USER_AGENT, "Accept": "application/json",
        "Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        raise TRONSourceUnavailable(f"TRON node HTTP error: {exc.code}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise TRONSourceUnavailable(f"TRON node unavailable: {exc}") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise TRONSourceUnavailable("TRON node response exceeded size limit")
    try:
        result = json.loads(raw.decode())
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TRONSourceUnavailable("TRON node returned invalid JSON") from exc
    if not isinstance(result, dict):
        raise TRONSourceUnavailable("TRON node returned unexpected response shape")
    return result


class TRONAccountResearch:
    """Read latest block and exact account balance; no transactions or writes."""

    provider_id = "trongrid-public-fullnode"

    def __init__(self, post_json=_post_json, endpoint: str = TRON_NODE_URL):
        if not isinstance(endpoint, str) or not endpoint.startswith("https://"):
            raise ValueError("TRON endpoint must use HTTPS")
        self._post_json, self.endpoint = post_json, endpoint.rstrip("/")

    def _normalize_address(self, address: str) -> str:
        if not isinstance(address, str):
            raise ValueError("address must be a TRON base58check or hex address")
        if _HEX_ADDRESS.fullmatch(address):
            return address.lower()
        return _decode_base58check(address).hex()

    def _constant_call(self, contract_hex: str, owner_hex: str, selector: str) -> str:
        result = self._post_json(f"{self.endpoint}/wallet/triggerconstantcontract", {
            "owner_address": owner_hex, "contract_address": contract_hex,
            "function_selector": selector, "parameter": "", "visible": False,
        })
        if result.get("result", {}).get("result") is not True:
            raise TRONSourceUnavailable("TRC-20 constant call was not successful")
        values = result.get("constant_result")
        if not isinstance(values, list) or not values or not isinstance(values[0], str):
            raise TRONSourceUnavailable("TRC-20 constant call returned no ABI result")
        raw = values[0]
        if not re.fullmatch(r"[0-9a-fA-F]{64,}", raw):
            raise TRONSourceUnavailable("TRC-20 constant call returned malformed ABI data")
        return raw

    def fetch_trc20_metadata_observations(self, contract_address: str,
                                          owner_address: str) -> list[MarketObservation]:
        """Read TRC-20 name, symbol, decimals and totalSupply from an exact contract."""
        contract_hex = self._normalize_address(contract_address)
        owner_hex = self._normalize_address(owner_address)
        calls = {
            "name": self._constant_call(contract_hex, owner_hex, "06fdde03"),
            "symbol": self._constant_call(contract_hex, owner_hex, "95d89b41"),
            "decimals": self._constant_call(contract_hex, owner_hex, "313ce567"),
            "total_supply": self._constant_call(contract_hex, owner_hex, "18160ddd"),
        }
        def decode_text(raw: str) -> str:
            data = bytes.fromhex(raw)
            if len(data) < 64:
                raise TRONSourceUnavailable("TRC-20 ABI string is truncated")
            offset = int.from_bytes(data[:32], "big")
            if offset + 32 > len(data):
                raise TRONSourceUnavailable("TRC-20 ABI string offset is invalid")
            size = int.from_bytes(data[offset:offset + 32], "big")
            start = offset + 32
            if size > 4096 or start + size > len(data):
                raise TRONSourceUnavailable("TRC-20 ABI string length is invalid")
            try:
                return data[start:start + size].decode("utf-8")
            except UnicodeDecodeError as exc:
                raise TRONSourceUnavailable("TRC-20 ABI string is not UTF-8") from exc
        try:
            name, symbol = decode_text(calls["name"]), decode_text(calls["symbol"])
            decimals = int(calls["decimals"][-64:], 16)
            total_supply = int(calls["total_supply"][-64:], 16)
        except (ValueError, OverflowError) as exc:
            if isinstance(exc, TRONSourceUnavailable):
                raise
            raise TRONSourceUnavailable("TRC-20 ABI metadata is malformed") from exc
        if not name.strip() or not symbol.strip() or decimals > 36:
            raise TRONSourceUnavailable("TRC-20 token metadata is outside accepted bounds")
        retrieved = datetime.now(timezone.utc).isoformat()
        common = dict(network_id="tron", asset_identifier=contract_hex,
            venue_id="onchain:trc20-contract", provider_id=self.provider_id,
            source_url=f"{self.endpoint}/wallet/triggerconstantcontract",
            retrieved_at=retrieved, verification_status="UNVERIFIED")
        return [
            MarketObservation(**common, metric_name="trc20_decimals", value=float(decimals),
                unit="decimal_places", period_start=None, period_end=retrieved,
                methodology="TRON triggerconstantcontract decimals() ABI uint256."),
            MarketObservation(**common, metric_name="trc20_total_supply_raw", value=float(total_supply),
                unit="raw_token_units", period_start=None, period_end=retrieved,
                methodology="TRON triggerconstantcontract totalSupply() ABI uint256; raw units, not adjusted supply."),
        ]

    def fetch_account_observations(self, address: str) -> list[MarketObservation]:
        hex_address = self._normalize_address(address)
        block = self._post_json(f"{self.endpoint}/wallet/getnowblock", {})
        account = self._post_json(f"{self.endpoint}/wallet/getaccount",
            {"address": hex_address, "visible": False})
        try:
            height = int(block["block_header"]["raw_data"]["number"])
            balance = int(account["balance"])
        except (KeyError, TypeError, ValueError) as exc:
            raise TRONSourceUnavailable("TRON block/account response fields are invalid") from exc
        if height < 0 or balance < 0:
            raise TRONSourceUnavailable("TRON block height/account balance cannot be negative")
        retrieved = datetime.now(timezone.utc).isoformat()
        common = dict(network_id="tron", asset_identifier=hex_address,
            venue_id="onchain:account", provider_id=self.provider_id,
            source_url=f"{self.endpoint}/wallet/getaccount", retrieved_at=retrieved,
            verification_status="UNVERIFIED")
        return [
            MarketObservation(**common, metric_name="tron_latest_block_height",
                value=float(height), unit="block", period_start=None, period_end=retrieved,
                methodology="TRON full-node getnowblock block_header.raw_data.number."),
            MarketObservation(**common, metric_name="tron_account_balance_sun",
                value=float(balance), unit="sun", period_start=None, period_end=retrieved,
                methodology="TRON full-node getaccount balance in sun; native TRX only, not TRC-20 balances."),
        ]
