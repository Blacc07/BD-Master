"""Read-only Hyperliquid perpetual market research adapter.

Uses the public /info endpoint only. No wallet, signing, order placement or
transaction functionality is present.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from bd_master.research.market_data import MarketObservation


INFO_URL = "https://api.hyperliquid.xyz/info"
USER_AGENT = "BD-Master-PublicResearch/0.2 (+https://github.com/Blacc07/BD-Master)"
TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 2_000_000


class HyperliquidSourceUnavailable(RuntimeError):
    pass


def _post_info(payload: dict):
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    request = Request(
        INFO_URL, data=body, method="POST",
        headers={"User-Agent": USER_AGENT, "Accept": "application/json",
                 "Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        raise HyperliquidSourceUnavailable(f"Hyperliquid public info HTTP error: {exc.code}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise HyperliquidSourceUnavailable(f"Hyperliquid public info unavailable: {exc}") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise HyperliquidSourceUnavailable("Hyperliquid response exceeded 2 MB")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HyperliquidSourceUnavailable("Hyperliquid returned invalid JSON") from exc


def _number(value, field: str, *, allow_negative: bool = False) -> float | None:
    if value is None:
        return None
    # bool is an int subclass in Python; it must never become a plausible
    # provider-reported price, funding rate, volume or open-interest value.
    if isinstance(value, bool):
        raise HyperliquidSourceUnavailable(f"Invalid Hyperliquid field: {field}")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise HyperliquidSourceUnavailable(f"Invalid Hyperliquid field: {field}") from exc
    if not math.isfinite(result) or (result < 0 and not allow_negative):
        raise HyperliquidSourceUnavailable(f"Invalid Hyperliquid field: {field}")
    return result


class HyperliquidPerpetualMarkets:
    """Fetch public perpetual metadata and contexts for one exact coin name."""

    provider_id = "hyperliquid"
    source_url = INFO_URL

    def __init__(self, post_json=_post_info):
        self._post_json = post_json

    def fetch_observations(self, coin: str) -> list[MarketObservation]:
        if not isinstance(coin, str) or not coin.strip() or len(coin) > 64:
            raise ValueError("coin must be an exact non-empty Hyperliquid asset name")
        payload = self._post_json({"type": "metaAndAssetCtxs"})
        if not isinstance(payload, list) or len(payload) != 2:
            raise HyperliquidSourceUnavailable("Unexpected Hyperliquid metaAndAssetCtxs response")
        meta, contexts = payload
        universe = meta.get("universe") if isinstance(meta, dict) else None
        if not isinstance(universe, list) or not isinstance(contexts, list) or len(universe) != len(contexts):
            raise HyperliquidSourceUnavailable("Hyperliquid metadata/context shape mismatch")
        matches = [
            (asset, context) for asset, context in zip(universe, contexts)
            if isinstance(asset, dict) and asset.get("name") == coin
        ]
        if len(matches) != 1:
            return []
        asset, context = matches[0]
        if not isinstance(context, dict):
            raise HyperliquidSourceUnavailable("Unexpected Hyperliquid asset context")
        retrieved = datetime.now(timezone.utc).isoformat()
        fields = (
            ("markPx", "perp_mark_price", "USD_per_contract"),
            ("oraclePx", "perp_oracle_price", "USD_per_contract"),
            ("funding", "perp_funding_rate", "rate_per_hour"),
            ("openInterest", "perp_open_interest", "contracts"),
            ("dayNtlVlm", "perp_notional_volume_24h", "USD"),
        )
        rows = []
        for field, metric, unit in fields:
            value = _number(context.get(field), field, allow_negative=(field == "funding"))
            if value is None:
                continue
            rows.append(MarketObservation(
                network_id="hyperliquid",
                asset_identifier=coin,
                venue_id=f"hyperliquid-perp:{coin}",
                metric_name=metric,
                value=value,
                unit=unit,
                period_start=None,
                period_end=retrieved,
                provider_id=self.provider_id,
                source_url=self.source_url,
                retrieved_at=retrieved,
                verification_status="UNVERIFIED",
                methodology=f"Hyperliquid public metaAndAssetCtxs field {field}; provider-reported value.",
            ))
        return rows
