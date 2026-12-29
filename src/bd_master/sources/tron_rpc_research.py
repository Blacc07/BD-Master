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

    def fetch_account_observations(self, address: str) -> list[MarketObservation]:
        if not isinstance(address, str):
            raise ValueError("address must be a TRON base58check or hex address")
        if _HEX_ADDRESS.fullmatch(address):
            hex_address = address.lower()
        else:
            hex_address = _decode_base58check(address).hex()
        block = self._post_json(f"{self.endpoint}/wallet/getnowblock", {})
        account = self._post_json(f"{self.endpoint}/wallet/getaccount",
            {"address": hex_address, "visible": False})
        try:
            height = int(block["block_header"]["raw_data"]["number"])
            balance = int(account.get("balance", 0))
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
