"""Normalize exact-pair CEX snapshots into provider-neutral observations.

Callers must independently establish network, asset and exact venue pair identity.
Venue-reported trading activity is never attributed to a project or company.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from urllib.parse import urlparse

from bd_master.research.market_data import MarketObservation


class CEXMarketDataProvider:
    """Bridge an existing read-only exchange adapter into the observation model."""

    def __init__(self, *, provider_id: str, venue_id: str, adapter, pair_field: str, exact_pair: str | None = None,
                 base_asset_unit: str = 'BASE_ASSET_UNSPECIFIED',
                 quote_asset_unit: str = 'QUOTE_ASSET_UNSPECIFIED'):
        for name, value in (("provider_id", provider_id), ("venue_id", venue_id),
                            ("pair_field", pair_field)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} is required")
        if not callable(getattr(adapter, "fetch_snapshot", None)):
            raise ValueError("adapter must expose fetch_snapshot")
        adapter_provider_id = getattr(adapter, "provider_id", None)
        if adapter_provider_id is not None and adapter_provider_id != provider_id:
            raise ValueError("provider_id must match the exchange adapter identity")
        self.provider_id = provider_id
        self.venue_id = venue_id
        self._adapter = adapter
        if exact_pair is not None and (not isinstance(exact_pair, str) or not exact_pair.strip()):
            raise ValueError("exact_pair must be a non-empty string when supplied")
        if not all(isinstance(x, str) and x.strip()
                   for x in (base_asset_unit, quote_asset_unit)):
            raise ValueError('base_asset_unit and quote_asset_unit must be non-empty')
        self._pair_field = pair_field
        self._exact_pair = exact_pair
        self._base_asset_unit = base_asset_unit
        self._quote_asset_unit = quote_asset_unit

    def fetch_observations(self, network_id: str, asset_identifier: str,
                           exact_pair: str | None = None) -> list[MarketObservation]:
        exact_pair = exact_pair or self._exact_pair
        if not all(isinstance(x, str) and x.strip()
                   for x in (network_id, asset_identifier, exact_pair)):
            raise ValueError("network, asset and configured exact exchange pair are required")
        snapshot = self._adapter.fetch_snapshot(exact_pair)
        if not isinstance(snapshot, dict) or snapshot.get(self._pair_field) != exact_pair:
            raise ValueError("exchange snapshot does not match the requested exact pair")
        observed_at = snapshot.get("observed_at")
        ticker, book = snapshot.get("ticker_24h"), snapshot.get("order_book")
        if (not isinstance(observed_at, str) or not observed_at.strip()
                or not isinstance(ticker, dict) or not isinstance(book, dict)):
            raise ValueError("exchange snapshot is missing timestamp, ticker or book")
        try:
            timestamp = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("exchange snapshot timestamp must be ISO-8601") from exc
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("exchange snapshot timestamp must include a timezone")
        ticker_url, book_url = ticker.get("source_url"), book.get("source_url")
        for source_url in (ticker_url, book_url):
            if not isinstance(source_url, str):
                raise ValueError("exchange snapshot provenance URLs must use credential-free HTTPS")
            parsed = urlparse(source_url)
            if (parsed.scheme != "https" or not parsed.hostname
                    or parsed.username or parsed.password
                    or parsed.port not in (None, 443)):
                raise ValueError("exchange snapshot provenance URLs must use credential-free HTTPS")
        metrics = [
            (ticker, "last_price", "cex_last_price", self._quote_asset_unit, ticker_url),
            (ticker, "base_volume", "cex_volume_24h", "base_units", ticker_url),
            (book, "best_bid", "cex_best_bid", self._quote_asset_unit + "_per_" + self._base_asset_unit, book_url),
            (book, "best_ask", "cex_best_ask", self._quote_asset_unit + "_per_" + self._base_asset_unit, book_url),
            (book, "spread_bps", "cex_spread_bps", "basis_points", book_url),
            (book, "best_bid_quote_notional", "cex_best_bid_quote_notional", self._quote_asset_unit, book_url),
            (book, "best_ask_quote_notional", "cex_best_ask_quote_notional", self._quote_asset_unit, book_url),
        ]
        if "quote_volume" in ticker:
            metrics.append((ticker, "quote_volume", "cex_quote_volume_24h", self._quote_asset_unit + "/24h", ticker_url))
        if "trade_count" in ticker:
            metrics.append((ticker, "trade_count", "cex_trade_count_24h", "trades/24h", ticker_url))
        for field, metric in (
            ("bid_depth_quote_notional", "cex_bid_depth_quote_notional"),
            ("ask_depth_quote_notional", "cex_ask_depth_quote_notional"),
        ):
            if field in book:
                metrics.append((book, field, metric, self._quote_asset_unit, book_url))
        rows = []
        numeric_values = {}
        for source, field, metric, unit, url in metrics:
            value = source.get(field)
            if value is not None:
                if (isinstance(value, bool) or not isinstance(value, (int, float))
                        or not math.isfinite(float(value))):
                    raise ValueError(f"exchange metric {field} must be finite numeric or unavailable")
                if metric in {"cex_last_price", "cex_best_bid", "cex_best_ask"}:
                    if value <= 0:
                        raise ValueError(f"exchange metric {field} must be positive")
                elif value < 0:
                    raise ValueError(f"exchange metric {field} cannot be negative")
                if metric == "cex_trade_count_24h" and not float(value).is_integer():
                    raise ValueError("exchange trade count must be an integer")
                numeric_values[metric] = float(value)
            period_end = timestamp.isoformat()
            period_start = (
                (timestamp - timedelta(hours=24)).isoformat()
                if metric in {"cex_volume_24h", "cex_quote_volume_24h", "cex_trade_count_24h"}
                else period_end
            )
            rows.append(MarketObservation(
                network_id=network_id, asset_identifier=asset_identifier,
                venue_id=self.venue_id, metric_name=metric, value=value,
                unit=unit, period_start=period_start, period_end=period_end,
                provider_id=self.provider_id, source_url=url,
                retrieved_at=observed_at,
                verification_status="UNVERIFIED" if value is not None else "UNAVAILABLE",
                methodology=f"Read-only exchange-reported exact-pair snapshot for {exact_pair}; "
                            "network and asset identity supplied by caller; "
                            "venue activity does not establish project/company ownership.",
            ))
        bid, ask = numeric_values.get("cex_best_bid"), numeric_values.get("cex_best_ask")
        if bid is not None and ask is not None:
            if bid > ask:
                raise ValueError("exchange best bid cannot exceed best ask")
            reported_spread = numeric_values.get("cex_spread_bps")
            midpoint = (bid + ask) / 2
            implied_spread = ((ask - bid) / midpoint) * 10000 if midpoint else 0.0
            if (reported_spread is not None
                    and abs(reported_spread - implied_spread) > max(2.0, implied_spread * 0.05)):
                raise ValueError("exchange reported spread is inconsistent with best bid and ask")
        return rows
