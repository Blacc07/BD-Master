"""Normalize read-only CEX snapshots into the shared observation contract."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
from urllib.parse import urlsplit

from bd_master.research.market_data import MarketObservation


def _utc(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("snapshot timestamp must be a timezone-aware ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("snapshot timestamp must be a timezone-aware ISO-8601 string") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("snapshot timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def normalize_spot_snapshot(snapshot: dict, *, network_id: str, exchange_id: str, asset_identifier: str,
                             quote_currency: str) -> list[MarketObservation]:
    """Convert a single exchange/product snapshot; never infer asset or quote identity."""
    if not isinstance(snapshot, dict):
        raise ValueError("snapshot must be a mapping")
    if any(not isinstance(value, str) or not value.strip()
           for value in (network_id, exchange_id, asset_identifier, quote_currency)):
        raise ValueError("exchange, exact asset identifier and quote currency are required")
    provider = snapshot.get("provider_id")
    observed_at = snapshot.get("observed_at")
    ticker = snapshot.get("ticker_24h")
    book = snapshot.get("order_book")
    if not isinstance(provider, str) or not isinstance(observed_at, str):
        raise ValueError("snapshot provider and observation timestamp are required")
    if not isinstance(ticker, dict) or not isinstance(book, dict):
        raise ValueError("snapshot must contain ticker_24h and order_book")
    source_urls = (ticker.get("source_url"), book.get("source_url"))
    for source_url in source_urls:
        if not isinstance(source_url, str):
            raise ValueError("ticker and order-book source URLs must be credential-free HTTPS")
        parsed_url = urlsplit(source_url)
        try:
            valid_port = parsed_url.port in (None, 443)
        except ValueError:
            valid_port = False
        if (parsed_url.scheme != "https" or not parsed_url.hostname
                or parsed_url.username or parsed_url.password or not valid_port):
            raise ValueError("ticker and order-book source URLs must be credential-free HTTPS")
    end = _utc(observed_at)
    bid, ask = book.get("best_bid"), book.get("best_ask")
    if bid is not None and (isinstance(bid, bool) or not isinstance(bid, (int, float))
                            or not math.isfinite(float(bid)) or bid <= 0):
        raise ValueError("best_bid must be a finite positive number or unavailable")
    if ask is not None and (isinstance(ask, bool) or not isinstance(ask, (int, float))
                            or not math.isfinite(float(ask)) or ask <= 0):
        raise ValueError("best_ask must be a finite positive number or unavailable")
    if bid is not None and ask is not None and bid > ask:
        raise ValueError("best_bid cannot exceed best_ask")
    # Derive midpoint and spread from the same top-of-book snapshot so
    # provider-supplied inconsistent derived fields cannot corrupt analysis.
    if bid is not None and ask is not None:
        midpoint = (float(bid) + float(ask)) / 2
        book = dict(book, midpoint=midpoint,
                    spread_bps=((float(ask) - float(bid)) / midpoint) * 10000)
    volume = ticker.get("base_volume")
    if volume is not None and (isinstance(volume, bool) or not isinstance(volume, (int, float))
                               or not math.isfinite(float(volume)) or volume < 0):
        raise ValueError("base_volume must be finite and non-negative or unavailable")
    start = (end - timedelta(hours=24)).isoformat()
    end_text = end.isoformat()
    rows = []

    def add(metric: str, value, unit: str, period_start=None, period_end=None, methodology=""):
        if value is None:
            return
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(float(value))):
            raise ValueError(f"{metric} must be finite numeric or unavailable")
        rows.append(MarketObservation(
            network_id=network_id,
            asset_identifier=asset_identifier,
            venue_id=exchange_id,
            metric_name=metric,
            value=float(value),
            unit=unit,
            period_start=period_start,
            period_end=period_end,
            provider_id=provider,
            source_url=str((ticker if metric in {"cex_last_price", "cex_volume_24h"} else book).get("source_url", "")),
            retrieved_at=end_text,
            verification_status="UNVERIFIED",
            methodology=methodology,
        ))

    add("cex_last_price", ticker.get("last_price"), f"{quote_currency}_per_base",
        methodology="Exchange-reported last trade; exact product mapping supplied by caller.")
    add("cex_volume_24h", ticker.get("base_volume"), "base_units",
        start, end_text, "Exchange-reported rolling 24-hour base volume.")
    add("cex_best_bid", book.get("best_bid"), f"{quote_currency}_per_base")
    add("cex_best_ask", book.get("best_ask"), f"{quote_currency}_per_base")
    add("cex_midpoint", book.get("midpoint"), f"{quote_currency}_per_base")
    add("cex_spread_bps", book.get("spread_bps"), "basis_points")
    add("cex_best_bid_quote_notional", book.get("best_bid_quote_notional"), quote_currency)
    add("cex_best_ask_quote_notional", book.get("best_ask_quote_notional"), quote_currency)
    return rows
