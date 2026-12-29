"""Read-only Solana public JSON-RPC token research."""
from __future__ import annotations
import json, math, re
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from bd_master.research.market_data import MarketObservation

SOLANA_RPC_URL = "https://api.mainnet-beta.solana.com"
TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 512_000
USER_AGENT = "BD-Master-PublicResearch/0.2 (+https://github.com/Blacc07/BD-Master)"
_BASE58 = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
_TOKEN_PROGRAMS = {"TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"}
_BASE58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _valid_pubkey(value: str) -> bool:
    if not _BASE58.fullmatch(value):
        return False
    number = 0
    for char in value:
        number = number * 58 + _BASE58_ALPHABET.index(char)
    decoded = number.to_bytes((number.bit_length() + 7) // 8, "big") if number else b""
    leading_zeros = len(value) - len(value.lstrip("1"))
    return len(decoded) + leading_zeros == 32


class SolanaSourceUnavailable(RuntimeError):
    pass


def _rpc_post(url: str, payload: dict):
    request = Request(url, data=json.dumps(payload, separators=(",", ":")).encode(),
        method="POST", headers={"User-Agent": USER_AGENT, "Accept": "application/json",
        "Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        raise SolanaSourceUnavailable(f"Solana RPC HTTP error: {exc.code}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise SolanaSourceUnavailable(f"Solana RPC unavailable: {exc}") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise SolanaSourceUnavailable("Solana RPC response exceeded size limit")
    try:
        result = json.loads(raw.decode())
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SolanaSourceUnavailable("Solana RPC returned invalid JSON") from exc
    if not isinstance(result, dict) or result.get("id") != payload["id"] or result.get("error"):
        raise SolanaSourceUnavailable("Solana RPC response ID, shape or result error")
    return result.get("result")


class SolanaTokenResearch:
    """Fetch finalized slot and exact SPL token mint supply; never signs or writes."""
    provider_id = "solana-public-json-rpc"

    def __init__(self, rpc_call=_rpc_post, endpoint: str = SOLANA_RPC_URL):
        if not isinstance(endpoint, str) or not endpoint.startswith("https://"):
            raise ValueError("Solana RPC endpoint must use HTTPS")
        self._rpc_call, self.endpoint = rpc_call, endpoint

    def _call(self, method, params):
        return self._rpc_call(self.endpoint, {
            "jsonrpc": "2.0", "id": 1, "method": method, "params": params})

    def fetch_token_observations(self, mint_address: str) -> list[MarketObservation]:
        if not isinstance(mint_address, str) or not _valid_pubkey(mint_address):
            raise ValueError("mint_address must be a base58 Solana public key")
        slot = self._call("getSlot", [{"commitment": "finalized"}])
        if isinstance(slot, bool) or not isinstance(slot, int) or slot < 0:
            raise SolanaSourceUnavailable("Invalid finalized Solana slot")
        account = self._call("getAccountInfo", [
            mint_address, {"encoding": "base64", "commitment": "finalized"}])
        account_value = account.get("value") if isinstance(account, dict) else None
        if account_value is None:
            return []
        if not isinstance(account_value, dict) or account_value.get("owner") not in _TOKEN_PROGRAMS:
            raise SolanaSourceUnavailable("Account is not owned by a recognized SPL Token program")
        supply = self._call("getTokenSupply", [
            mint_address, {"commitment": "finalized"}])
        value = supply.get("value") if isinstance(supply, dict) else None
        if not isinstance(value, dict):
            raise SolanaSourceUnavailable("Unexpected Solana token supply response")
        raw, decimals, ui = value.get("amount"), value.get("decimals"), value.get("uiAmountString")
        if (not isinstance(raw, str) or not raw.isdigit() or isinstance(decimals, bool)
            or not isinstance(decimals, int) or not 0 <= decimals <= 255 or not isinstance(ui, str)):
            raise SolanaSourceUnavailable("Invalid Solana token supply fields")
        try:
            amount = float(ui)
        except ValueError as exc:
            raise SolanaSourceUnavailable("Invalid Solana UI supply") from exc
        if not math.isfinite(amount) or amount < 0:
            raise SolanaSourceUnavailable("Invalid Solana UI supply")
        now = datetime.now(timezone.utc).isoformat()
        common = dict(network_id="solana", asset_identifier=mint_address,
            venue_id="onchain:finalized", provider_id=self.provider_id,
            source_url=self.endpoint, retrieved_at=now, verification_status="UNVERIFIED")
        return [
            MarketObservation(**common, metric_name="solana_finalized_slot",
                value=float(slot), unit="slot", period_start=None, period_end=now,
                methodology="getSlot with finalized commitment; provider-reported slot."),
            MarketObservation(**common, metric_name="solana_token_supply",
                value=amount, unit="tokens", period_start=None, period_end=now,
                methodology=f"getTokenSupply finalized; raw amount {raw}, decimals {decimals}; UI supply is provider-reported."),
        ]
