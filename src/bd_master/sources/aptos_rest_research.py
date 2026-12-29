"""Read-only Aptos REST research for exact legacy CoinInfo types."""
from __future__ import annotations
import json, re
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
from bd_master.research.market_data import MarketObservation

APTOS_REST_URL = "https://fullnode.mainnet.aptoslabs.com/v1"
TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 512_000
USER_AGENT = "BD-Master-PublicResearch/0.2 (+https://github.com/Blacc07/BD-Master)"
_COIN_TYPE = re.compile(r"^(0x[0-9a-fA-F]{1,64})::([A-Za-z_][A-Za-z0-9_]*)::([A-Za-z_][A-Za-z0-9_]*)$")


class AptosSourceUnavailable(RuntimeError):
    pass


def _read_json(url):
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise AptosSourceUnavailable(f"Aptos REST HTTP error: {exc.code}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise AptosSourceUnavailable(f"Aptos REST unavailable: {exc}") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise AptosSourceUnavailable("Aptos REST response exceeded size limit")
    try:
        return json.loads(raw.decode())
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AptosSourceUnavailable("Aptos REST returned invalid JSON") from exc


class AptosCoinResearch:
    """Read ledger identity and CoinInfo metadata for exact legacy coin type."""
    provider_id = "aptos-public-rest"

    def __init__(self, fetch_json=_read_json, endpoint=APTOS_REST_URL):
        if not isinstance(endpoint, str) or not endpoint.startswith("https://"):
            raise ValueError("Aptos REST endpoint must use HTTPS")
        self._fetch_json, self.endpoint = fetch_json, endpoint.rstrip("/")

    def fetch_coin_observations(self, coin_type: str) -> list[MarketObservation]:
        match = _COIN_TYPE.fullmatch(coin_type) if isinstance(coin_type, str) else None
        if not match:
            raise ValueError("coin_type must be an exact fully-qualified Move type")
        address, module, struct = match.groups()
        ledger = self._fetch_json(self.endpoint)
        if not isinstance(ledger, dict) or not isinstance(ledger.get("chain_id"), str):
            raise AptosSourceUnavailable("Invalid Aptos ledger identity response")
        if ledger["chain_id"] != "1":
            raise AptosSourceUnavailable("Aptos endpoint is not mainnet chain ID 1")
        resource_type = f"0x1::coin::CoinInfo<{address}::{module}::{struct}>"
        url = (f"{self.endpoint}/accounts/{quote(address, safe='')}/resource/"
               f"{quote(resource_type, safe='')}")
        resource = self._fetch_json(url)
        if resource is None:
            return []
        data = resource.get("data") if isinstance(resource, dict) else None
        if not isinstance(data, dict):
            raise AptosSourceUnavailable("Unexpected Aptos CoinInfo resource")
        name, symbol, decimals = data.get("name"), data.get("symbol"), data.get("decimals")
        if not isinstance(name, str) or not isinstance(symbol, str):
            raise AptosSourceUnavailable("Aptos CoinInfo name/symbol missing")
        if isinstance(decimals, bool) or not isinstance(decimals, int) or not 0 <= decimals <= 255:
            raise AptosSourceUnavailable("Invalid Aptos CoinInfo decimals")
        retrieved = datetime.now(timezone.utc).isoformat()
        common = dict(network_id="aptos", asset_identifier=f"{address}::{module}::{struct}",
            venue_id="onchain:ledger", provider_id=self.provider_id, source_url=url,
            retrieved_at=retrieved, verification_status="UNVERIFIED")
        return [
            MarketObservation(**common, metric_name="aptos_coin_decimals",
                value=float(decimals), unit="decimals", period_start=None, period_end=retrieved,
                methodology="Aptos legacy CoinInfo resource; decimals field."),
            MarketObservation(**common, metric_name="aptos_coin_name_length",
                value=float(len(name)), unit="characters", period_start=None, period_end=retrieved,
                methodology="Aptos legacy CoinInfo resource; name length only."),
            MarketObservation(**common, metric_name="aptos_coin_symbol_length",
                value=float(len(symbol)), unit="characters", period_start=None, period_end=retrieved,
                methodology="Aptos legacy CoinInfo resource; symbol length only."),
        ]
