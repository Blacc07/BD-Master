"""Read-only Kraken public spot ticker and order-book adapter."""
from __future__ import annotations
import json
import math
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

KRAKEN_BASE = "https://api.kraken.com/0/public"
USER_AGENT = "BD-Master-PublicResearch/0.2"
TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 1_000_000

class KrakenDataUnavailable(RuntimeError):
    pass

def _fetch_json(url: str):
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        raise KrakenDataUnavailable(f"Kraken public API HTTP error: {exc.code}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise KrakenDataUnavailable(f"Kraken public API unavailable: {exc}") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise KrakenDataUnavailable("Kraken response exceeded size limit")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise KrakenDataUnavailable("Kraken returned invalid JSON") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("error"), list):
        raise KrakenDataUnavailable("Kraken returned malformed response")
    if payload["error"]:
        raise KrakenDataUnavailable("Kraken API error: " + "; ".join(str(x) for x in payload["error"]))
    return payload.get("result")

def _positive(value, field):
    if isinstance(value, bool):
        raise KrakenDataUnavailable(f"Invalid numeric field: {field}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise KrakenDataUnavailable(f"Invalid numeric field: {field}") from exc
    if not math.isfinite(number) or number < 0:
        raise KrakenDataUnavailable(f"Invalid non-negative numeric field: {field}")
    return number

class KrakenSpotMarketDataAdapter:
    """Fetch one explicitly supplied Kraken pair; never guesses asset identity."""
    provider_id = "kraken-public-spot"

    def __init__(self, fetch_json=_fetch_json):
        self._fetch_json = fetch_json

    def fetch_snapshot(self, pair: str, depth: int = 100) -> dict:
        if not isinstance(pair, str) or not pair.strip() or len(pair) > 40 or any(c.isspace() for c in pair):
            raise ValueError("pair must be an exact Kraken pair identifier")
        if isinstance(depth, bool) or depth not in {1, 10, 25, 50, 100, 500, 1000}:
            raise ValueError("depth must be a supported Kraken order-book depth")
        ticker_url = KRAKEN_BASE + "/Ticker?" + urlencode({"pair": pair})
        book_url = KRAKEN_BASE + "/Depth?" + urlencode({"pair": pair, "count": depth})
        ticker_result = self._fetch_json(ticker_url)
        book_result = self._fetch_json(book_url)
        if not isinstance(ticker_result, dict) or len(ticker_result) != 1 or not isinstance(book_result, dict) or len(book_result) != 1:
            raise KrakenDataUnavailable("Kraken pair response is ambiguous or malformed")
        ticker = next(iter(ticker_result.values()))
        book = next(iter(book_result.values()))
        if not isinstance(ticker, dict) or not isinstance(book, dict):
            raise KrakenDataUnavailable("Kraken ticker/order book has invalid shape")
        bids, asks = book.get("bids"), book.get("asks")
        if not isinstance(bids, list) or not bids or not isinstance(asks, list) or not asks:
            raise KrakenDataUnavailable("Kraken order book has no bid or ask levels")
        try:
            bid, bid_qty = _positive(bids[0][0], "best_bid"), _positive(bids[0][1], "best_bid_volume")
            ask, ask_qty = _positive(asks[0][0], "best_ask"), _positive(asks[0][1], "best_ask_volume")
            last = _positive(ticker["c"][0], "last_price")
            base_volume = _positive(ticker["v"][1], "volume_24h")
        except (KeyError, IndexError, TypeError) as exc:
            raise KrakenDataUnavailable("Kraken ticker/order book fields are incomplete") from exc
        if bid <= 0 or ask <= 0 or ask < bid:
            raise KrakenDataUnavailable("Kraken order book has invalid or crossed best prices")
        midpoint = (bid + ask) / 2
        observed = datetime.now(timezone.utc).isoformat()
        return {
            "provider_id": self.provider_id, "pair": pair, "observed_at": observed,
            "ticker_24h": {"last_price": last, "base_volume": base_volume,
                "source_url": ticker_url,
                "methodology": "Kraken public Ticker endpoint; v[1] is rolling 24-hour base volume."},
            "order_book": {"best_bid": bid, "best_ask": ask, "midpoint": midpoint,
                "spread_bps": (ask-bid)/midpoint*10000,
                "best_bid_quote_notional": bid*bid_qty, "best_ask_quote_notional": ask*ask_qty,
                "source_url": book_url, "depth": depth,
                "methodology": "Kraken public Depth snapshot; best-level quote notional only, not full executable depth."},
            "qualification_warning": "Kraken pair volume is venue-level activity, not proof of candidate-company trading or ownership. Verify pair base/quote identity independently.",
        }
