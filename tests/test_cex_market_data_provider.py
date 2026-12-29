from bd_master.sources.cex_market_data_provider import CEXMarketDataProvider


class FakeExchange:
    def __init__(self, pair_field="product_id", pair="ETH-USD"):
        self.pair_field = pair_field
        self.pair = pair
        self.calls = []

    def fetch_snapshot(self, pair):
        self.calls.append(pair)
        return {
            self.pair_field: self.pair,
            "observed_at": "2026-12-29T12:00:00+00:00",
            "ticker_24h": {
                "last_price": 2500.0, "base_volume": 100.0,
                "quote_volume": 250000.0, "trade_count": 1200,
                "source_url": "https://exchange.example/ticker",
            },
            "order_book": {
                "best_bid": 2499.0, "best_ask": 2501.0, "spread_bps": 8.0,
                "best_bid_quote_notional": 5000.0,
                "best_ask_quote_notional": 4500.0,
                "source_url": "https://exchange.example/book",
            },
        }


def test_cex_adapter_normalizes_ticker_and_level_one_book_with_provenance():
    exchange = FakeExchange()
    provider = CEXMarketDataProvider(
        provider_id="coinbase-exchange-public", venue_id="cex:coinbase",
        adapter=exchange, pair_field="product_id", exact_pair="ETH-USD",
    )
    rows = provider.fetch_observations("eip155:1", "0xasset")
    assert exchange.calls == ["ETH-USD"]
    assert len(rows) == 9
    assert rows[0].network_id == "eip155:1"
    assert rows[0].asset_identifier == "0xasset"
    assert rows[0].venue_id == "cex:coinbase"
    assert rows[0].metric_name == "cex_last_price"
    assert rows[0].value == 2500.0
    assert rows[0].verification_status == "UNVERIFIED"
    assert rows[0].source_url == "https://exchange.example/ticker"
    assert rows[-1].metric_name == "cex_trade_count_24h"


def test_cex_provider_rejects_exchange_response_for_different_pair():
    import pytest
    exchange = FakeExchange(pair="BTC-USD")
    provider = CEXMarketDataProvider(
        provider_id="coinbase-exchange-public", venue_id="cex:coinbase",
        adapter=exchange, pair_field="product_id", exact_pair="ETH-USD",
    )
    with pytest.raises(ValueError, match="exact pair"):
        provider.fetch_observations("eip155:1", "0xasset")


def test_cex_provider_preserves_missing_metrics_as_unavailable():
    exchange = FakeExchange()
    original = exchange.fetch_snapshot

    def missing(pair):
        result = original(pair)
        result["ticker_24h"]["quote_volume"] = None
        return result

    exchange.fetch_snapshot = missing
    provider = CEXMarketDataProvider(
        provider_id="coinbase-exchange-public", venue_id="cex:coinbase",
        adapter=exchange, pair_field="product_id",
    )
    rows = provider.fetch_observations("eip155:1", "0xasset", "ETH-USD")
    quote_volume = next(row for row in rows if row.metric_name == "cex_quote_volume_24h")
    assert quote_volume.value is None
    assert quote_volume.verification_status == "UNAVAILABLE"
