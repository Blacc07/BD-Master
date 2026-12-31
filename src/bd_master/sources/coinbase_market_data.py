"""Read-only Coinbase Exchange public spot ticker and level-1 book adapter."""
from __future__ import annotations
import json
import math
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

COINBASE_BASE = "https://api.exchange.coinbase.com"
USER_AGENT = "BD-Master-PublicResearch/0.2"
TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 1_000_000

class CoinbaseDataUnavailable(RuntimeError):
    pass

def _fetch_json(url: str):
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        raise CoinbaseDataUnavailable(f"Coinbase public API HTTP error: {exc.code}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise CoinbaseDataUnavailable(f"Coinbase public API unavailable: {exc}") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise CoinbaseDataUnavailable("Coinbase response exceeded size limit")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CoinbaseDataUnavailable("Coinbase returned invalid JSON") from exc

def _number(value, field):
    if isinstance(value, bool):
        raise CoinbaseDataUnavailable(f"Invalid numeric field: {field}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise CoinbaseDataUnavailable(f"Invalid numeric field: {field}") from exc
    if not math.isfinite(number) or number < 0:
        raise CoinbaseDataUnavailable(f"Invalid non-negative numeric field: {field}")
    return number

class CoinbaseExchangeMarketDataAdapter:
    """Fetch an exact Coinbase product ID; never guesses a project's token mapping."""
    provider_id = "coinbase-exchange-public"

    def __init__(self, fetch_json=_fetch_json):
        self._fetch_json = fetch_json

    def fetch_snapshot(self, product_id: str) -> dict:
        if (not isinstance(product_id, str) or not product_id or len(product_id) > 40
                or any(c.isspace() for c in product_id) or "/" in product_id):
            raise ValueError("product_id must be an exact Coinbase product identifier")
        base = COINBASE_BASE + "/products/" + product_id
        stats_url, book_url = base + "/stats", base + "/book?level=1"
        stats, book = self._fetch_json(stats_url), self._fetch_json(book_url)
        if not isinstance(stats, dict) or not isinstance(book, dict):
            raise CoinbaseDataUnavailable("Coinbase returned malformed stats or book")
        bids, asks = book.get("bids"), book.get("asks")
        if not isinstance(bids, list) or not bids or not isinstance(asks, list) or not asks:
            raise CoinbaseDataUnavailable("Coinbase book has no bid or ask")
        try:
            bid = _number(bids[0][0], "best_bid")
            bid_qty = _number(bids[0][1], "best_bid_size")
            ask = _number(asks[0][0], "best_ask")
            ask_qty = _number(asks[0][1], "best_ask_size")
            last = _number(stats["last"], "last")
            volume = _number(stats["volume"], "volume_24h")
        except (KeyError, IndexError, TypeError) as exc:
            raise CoinbaseDataUnavailable("Coinbase response fields are incomplete") from exc
        if bid <= 0 or ask <= 0 or ask < bid:
            raise CoinbaseDataUnavailable("Coinbase order book has invalid or crossed prices")
        midpoint = (bid + ask) / 2
        return {
            "provider_id": self.provider_id, "product_id": product_id,
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "ticker_24h": {"last_price": last, "base_volume": volume, "source_url": stats_url,
                "methodology": "Coinbase Exchange product stats; volume is provider-reported 24-hour base volume."},
            "order_book": {"best_bid": bid, "best_ask": ask, "midpoint": midpoint,
                "spread_bps": (ask-bid)/midpoint*10000,
                "best_bid_quote_notional": bid*bid_qty, "best_ask_quote_notional": ask*ask_qty,
                "source_url": book_url, "methodology": "Coinbase level-1 book snapshot; top-level quote notional only."},
            "qualification_warning": "Exchange product activity does not prove ownership or trading by a prospect company. Verify base and quote assets independently.",
        }
