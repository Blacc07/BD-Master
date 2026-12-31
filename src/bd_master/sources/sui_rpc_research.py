"""Read-only Sui public JSON-RPC coin metadata and supply research."""
from __future__ import annotations
import json, math, re
from decimal import Decimal
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from bd_master.research.market_data import MarketObservation

SUI_RPC_URL = "https://fullnode.mainnet.sui.io:443"
TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 512_000
USER_AGENT = "BD-Master-PublicResearch/0.2 (+https://github.com/Blacc07/BD-Master)"
_COIN_TYPE = re.compile(r"^0x[0-9a-fA-F]{1,64}::[A-Za-z_][A-Za-z0-9_]*::[A-Za-z_][A-Za-z0-9_]*$")


class SuiSourceUnavailable(RuntimeError):
    pass


def _rpc_post(url, payload):
    request = Request(url, data=json.dumps(payload, separators=(",", ":")).encode(),
        method="POST", headers={"User-Agent": USER_AGENT, "Accept": "application/json",
        "Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        raise SuiSourceUnavailable(f"Sui RPC HTTP error: {exc.code}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise SuiSourceUnavailable(f"Sui RPC unavailable: {exc}") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise SuiSourceUnavailable("Sui RPC response exceeded size limit")
    try:
        result = json.loads(raw.decode())
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SuiSourceUnavailable("Sui RPC returned invalid JSON") from exc
    if not isinstance(result, dict) or result.get("id") != payload["id"] or result.get("error"):
        raise SuiSourceUnavailable("Sui RPC response ID, shape or result error")
    return result.get("result")


class SuiCoinResearch:
    """Fetch exact Move coin type metadata and total supply, without signing."""
    provider_id = "sui-public-json-rpc"

    def __init__(self, rpc_call=_rpc_post, endpoint=SUI_RPC_URL):
        if not isinstance(endpoint, str) or not endpoint.startswith("https://"):
            raise ValueError("Sui RPC endpoint must use HTTPS")
        self._rpc_call, self.endpoint = rpc_call, endpoint

    def _call(self, method, params):
        return self._rpc_call(self.endpoint, {
            "jsonrpc": "2.0", "id": 1, "method": method, "params": params})

    def fetch_coin_observations(self, coin_type: str) -> list[MarketObservation]:
        if not isinstance(coin_type, str) or not _COIN_TYPE.fullmatch(coin_type):
            raise ValueError("coin_type must be an exact fully-qualified Move type")
        checkpoint = self._call("sui_getLatestCheckpointSequenceNumber", [])
        if not isinstance(checkpoint, str) or not checkpoint.isdigit():
            raise SuiSourceUnavailable("Invalid Sui checkpoint response")
        metadata = self._call("suix_getCoinMetadata", [coin_type])
        if metadata is None:
            return []
        if not isinstance(metadata, dict):
            raise SuiSourceUnavailable("Unexpected Sui coin metadata response")
        decimals = metadata.get("decimals")
        if isinstance(decimals, bool) or not isinstance(decimals, int) or not 0 <= decimals <= 255:
            raise SuiSourceUnavailable("Invalid Sui coin decimals")
        total = self._call("suix_getTotalSupply", [coin_type])
        if not isinstance(total, dict) or not isinstance(total.get("value"), str) or not total["value"].isdigit():
            raise SuiSourceUnavailable("Invalid Sui total supply response")
        try:
            amount = Decimal(f"{total['value']}e-{decimals}")
        except (ValueError, OverflowError) as exc:
            raise SuiSourceUnavailable("Invalid Sui total supply value") from exc
        if not amount.is_finite():
            raise SuiSourceUnavailable("Non-finite Sui total supply")
        retrieved = datetime.now(timezone.utc).isoformat()
        common = dict(network_id="sui", asset_identifier=coin_type,
            venue_id="onchain:latest-checkpoint", provider_id=self.provider_id,
            source_url=self.endpoint, retrieved_at=retrieved,
            verification_status="UNVERIFIED")
        return [
            MarketObservation(**common, metric_name="sui_latest_checkpoint",
                value=float(checkpoint), unit="checkpoint", period_start=None,
                period_end=retrieved, methodology="sui_getLatestCheckpointSequenceNumber public RPC."),
            MarketObservation(**common, metric_name="sui_coin_total_supply",
                value=amount, unit="tokens", period_start=None, period_end=retrieved,
                methodology=f"suix_getTotalSupply raw base units {total['value']}; decimals {decimals}; provider-reported supply."),
        ]
