"""No-key public market-data adapters with explicit provenance.

These adapters return observations, not qualification scores. They never infer a
company/token relationship: callers must supply an exact, independently sourced
exchange symbol or use the stablecoin aggregate only as broad market context.
"""
from __future__ import annotations

import json
import math
import re
import time
from urllib.parse import urlparse
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


BINANCE_BASE = "https://data-api.binance.vision"
DEFILLAMA_BASE = "https://stablecoins.llama.fi"
USER_AGENT = "BD-Master-PublicResearch/0.1"
TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 2_000_000
_SYMBOL = re.compile(r"^[A-Z0-9]{2,30}$")


class PublicDataUnavailable(RuntimeError):
    """A public source could not provide a usable observation."""


class _SameHostHTTPSRedirectHandler(HTTPRedirectHandler):
    """Allow only same-host HTTPS redirects to standard port 443."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        original = urlparse(req.full_url)
        target = urlparse(newurl)
        try:
            standard_port = target.port in (None, 443)
        except ValueError:
            standard_port = False
        if (target.scheme != "https" or not target.hostname
                or target.hostname.lower() != (original.hostname or "").lower()
                or target.username or target.password or not standard_port):
            raise PublicDataUnavailable(
                "Public data source attempted an unsafe cross-host, non-HTTPS, or non-standard-port redirect"
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def _fetch_json(url: str, *, max_attempts: int = 3, backoff_seconds: float = 0.5) -> object:
    """Fetch JSON with bounded retries for transient network and HTTP failures."""
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or not 1 <= max_attempts <= 5:
        raise ValueError("max_attempts must be an integer from 1 to 5")
    if isinstance(backoff_seconds, bool) or not isinstance(backoff_seconds, (int, float)) or not 0 <= backoff_seconds <= 5:
        raise ValueError("backoff_seconds must be between 0 and 5 seconds")
    request = Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    })
    retryable_http_statuses = {408, 425, 429, 500, 502, 503, 504}
    for attempt in range(max_attempts):
        try:
            with build_opener(_SameHostHTTPSRedirectHandler()).open(request, timeout=TIMEOUT_SECONDS) as response:
                content_type = response.headers.get("Content-Type", "").lower()
                if "json" not in content_type:
                    raise PublicDataUnavailable("Source returned a non-JSON content type")
                raw = response.read(MAX_RESPONSE_BYTES + 1)
            break
        except HTTPError as exc:
            if exc.code not in retryable_http_statuses or attempt + 1 >= max_attempts:
                raise PublicDataUnavailable(f"Public data source unavailable: HTTP {exc.code}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            if attempt + 1 >= max_attempts:
                raise PublicDataUnavailable(f"Public data source unavailable: {exc}") from exc
        time.sleep(min(float(backoff_seconds) * (2 ** attempt), 5.0))
    if len(raw) > MAX_RESPONSE_BYTES:
        raise PublicDataUnavailable("Public data response exceeded the 2 MB limit")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PublicDataUnavailable("Public data source returned invalid JSON") from exc


def _number(value: object, field: str) -> float:
    if isinstance(value, bool):
        raise PublicDataUnavailable(f"Invalid numeric field: {field}")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise PublicDataUnavailable(f"Invalid numeric field: {field}") from exc
    if not math.isfinite(result) or result < 0:
        raise PublicDataUnavailable(f"Invalid non-negative numeric field: {field}")
    return result


class BinanceSpotMarketDataAdapter:
    """Read-only Binance spot ticker and order-book observations.

    The caller must pass a symbol established by attributable evidence. No
    symbol search, token matching, trading, account access, or order placement
    is performed here.
    """

    name = "Binance public spot market data"
    source_reliability = 0.90

    def __init__(self, fetch_json=_fetch_json):
        self._fetch_json = fetch_json

    def fetch_snapshot(self, symbol: str, depth_limit: int = 100) -> dict:
        if not isinstance(symbol, str) or not _SYMBOL.fullmatch(symbol):
            raise ValueError("symbol must be an exact uppercase Binance symbol")
        if isinstance(depth_limit, bool) or depth_limit not in {5, 10, 20, 50, 100, 500, 1000}:
            raise ValueError("depth_limit must be a supported Binance depth limit")

        params = urlencode({"symbol": symbol})
        depth_params = urlencode({"symbol": symbol, "limit": depth_limit})
        ticker_url = f"{BINANCE_BASE}/api/v3/ticker/24hr?{params}"
        book_url = f"{BINANCE_BASE}/api/v3/depth?{depth_params}"
        ticker = self._fetch_json(ticker_url)
        book = self._fetch_json(book_url)
        if not isinstance(ticker, dict) or not isinstance(book, dict):
            raise PublicDataUnavailable("Unexpected Binance response shape")

        bids = book.get("bids")
        asks = book.get("asks")
        if not isinstance(bids, list) or not bids or not isinstance(asks, list) or not asks:
            raise PublicDataUnavailable("Order book has no bid or ask levels")
        bid = _number(bids[0][0], "best_bid")
        ask = _number(asks[0][0], "best_ask")
        bid_qty = _number(bids[0][1], "best_bid_quantity")
        ask_qty = _number(asks[0][1], "best_ask_quantity")
        if bid <= 0 or ask <= 0 or ask < bid:
            raise PublicDataUnavailable("Order book has invalid or crossed best prices")

        midpoint = (bid + ask) / 2
        spread_bps = ((ask - bid) / midpoint) * 10_000
        bid_depth = sum(_number(level[0], "bid_price") * _number(level[1], "bid_quantity") for level in bids)
        ask_depth = sum(_number(level[0], "ask_price") * _number(level[1], "ask_quantity") for level in asks)
        trade_count = _number(ticker.get("count"), "count")
        if not trade_count.is_integer():
            raise PublicDataUnavailable("Invalid integer field: count")
        observed_at = datetime.now(timezone.utc).isoformat()
        return {
            "source_name": self.name,
            "source_reliability": self.source_reliability,
            "symbol": symbol,
            "observed_at": observed_at,
            "ticker_24h": {
                "last_price": _number(ticker.get("lastPrice"), "lastPrice"),
                "base_volume": _number(ticker.get("volume"), "volume"),
                "quote_volume": _number(ticker.get("quoteVolume"), "quoteVolume"),
                "trade_count": int(trade_count),
                "source_url": ticker_url,
                "method": "Binance 24-hour rolling spot ticker; quote volume is exchange-reported",
            },
            "order_book": {
                "best_bid": bid,
                "best_ask": ask,
                "midpoint": midpoint,
                "spread_bps": spread_bps,
                "best_bid_quote_notional": bid * bid_qty,
                "best_ask_quote_notional": ask * ask_qty,
                "bid_depth_quote_notional": bid_depth,
                "ask_depth_quote_notional": ask_depth,
                "depth_limit": depth_limit,
                "source_url": book_url,
                "method": f"Sum(price × quantity) across returned top {depth_limit} bid and ask levels; snapshot only",
            },
            "qualification_warning": (
                "Exchange-level symbol activity is not proof that the symbol belongs to a "
                "candidate company, nor proof of the company's own trading activity. "
                "Require independent identity attribution before using it in qualification."
            ),
        }


class DefiLlamaStablecoinContextAdapter:
    """Fetch broad stablecoin supply context; never label it payment volume."""

    name = "DefiLlama stablecoin supply context"
    source_reliability = 0.85

    def __init__(self, fetch_json=_fetch_json):
        self._fetch_json = fetch_json

    def fetch_latest_context(self) -> dict:
        url = f"{DEFILLAMA_BASE}/stablecoincharts/all"
        rows = self._fetch_json(url)
        if not isinstance(rows, list) or not rows or not isinstance(rows[-1], dict):
            raise PublicDataUnavailable("Unexpected DefiLlama stablecoin chart response")
        latest = rows[-1]
        circulating = latest.get("totalCirculatingUSD")
        value = circulating.get("peggedUSD") if isinstance(circulating, dict) else circulating
        supply_usd = _number(value, "totalCirculatingUSD.peggedUSD")
        timestamp = latest.get("date")
        if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)):
            raise PublicDataUnavailable("Stablecoin chart row has no valid Unix timestamp")
        observed_at = datetime.fromtimestamp(timestamp, timezone.utc).isoformat()
        return {
            "source_name": self.name,
            "source_reliability": self.source_reliability,
            "source_url": url,
            "observed_at": observed_at,
            "stablecoin_supply_usd": supply_usd,
            "method": "Latest aggregate totalCirculatingUSD.peggedUSD value in DefiLlama stablecoin chart",
            "qualification_usable": False,
            "qualification_warning": (
                "Aggregate stablecoin supply is market context only. It is not transaction "
                "volume, merchant payment activity, customer adoption, or evidence about "
                "any individual company."
            ),
        }
