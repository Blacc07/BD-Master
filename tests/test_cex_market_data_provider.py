from bd_master.sources.cex_market_data_provider import CEXMarketDataProvider


class FakeExchange:
    def __init__(self, pair_field="product_id", pair="ETH-USD", provider_id="coinbase-exchange-public"):
        self.provider_id = provider_id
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
        adapter=exchange, pair_field="product_id", exact_pair="ETH-USD", base_asset_unit="ETH", quote_asset_unit="USD",
    )
    rows = provider.fetch_observations("eip155:1", "0xasset")
    assert exchange.calls == ["ETH-USD"]
    assert len(rows) == 9
    assert rows[0].network_id == "eip155:1"
    assert rows[0].asset_identifier == "0xasset"
    assert rows[0].venue_id == "cex:coinbase"
    assert rows[0].metric_name == "cex_last_price"
    assert rows[0].unit == "USD"
    best_bid = next(row for row in rows if row.metric_name == "cex_best_bid")
    best_ask = next(row for row in rows if row.metric_name == "cex_best_ask")
    assert best_bid.unit == best_ask.unit == "USD_per_ETH"
    assert rows[0].value == 2500.0
    assert rows[0].verification_status == "UNVERIFIED"
    assert rows[0].source_url == "https://exchange.example/ticker"
    assert rows[-1].metric_name == "cex_trade_count_24h"
    assert rows[1].metric_name == "cex_volume_24h"
    assert rows[1].unit == "base_units"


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


def test_cex_provider_persists_through_shared_snapshot_collector(tmp_path):
    from bd_master.database.repository import SQLiteRepository
    from bd_master.research.market_snapshot_collector import (
        SnapshotRequest, collect_market_snapshots,
    )

    repository = SQLiteRepository(tmp_path / "cex-market.sqlite")
    provider = CEXMarketDataProvider(
        provider_id="coinbase-exchange-public", venue_id="cex:coinbase",
        adapter=FakeExchange(), pair_field="product_id", exact_pair="ETH-USD",
    )
    result = collect_market_snapshots(repository, [provider], [
        SnapshotRequest("coinbase-exchange-public", "eip155:1", "0xasset")
    ])
    assert result.collected_count == 9
    persisted = repository.list_market_observations(
        network_id="eip155:1", asset_identifier="0xasset"
    )
    assert len(persisted) == 9
    assert {row["provider_id"] for row in persisted} == {"coinbase-exchange-public"}
    assert {row["venue_id"] for row in persisted} == {"cex:coinbase"}


def test_cex_bridge_preserves_multilevel_depth_when_source_exposes_it():
    exchange = FakeExchange(provider_id="binance-public-spot")
    original = exchange.fetch_snapshot

    def with_depth(pair):
        result = original(pair)
        result["order_book"]["bid_depth_quote_notional"] = 25000.0
        result["order_book"]["ask_depth_quote_notional"] = 27000.0
        return result

    exchange.fetch_snapshot = with_depth
    provider = CEXMarketDataProvider(
        provider_id="binance-public-spot", venue_id="cex:binance",
        adapter=exchange, pair_field="product_id", exact_pair="ETH-USD",
        base_asset_unit="ETH", quote_asset_unit="USD",
    )
    rows = provider.fetch_observations("eip155:1", "0xasset")
    bid_depth = next(row for row in rows if row.metric_name == "cex_bid_depth_quote_notional")
    ask_depth = next(row for row in rows if row.metric_name == "cex_ask_depth_quote_notional")
    assert bid_depth.value == 25000.0
    assert ask_depth.value == 27000.0
    assert bid_depth.unit == ask_depth.unit == "USD"


def test_cex_provider_rejects_mislabeled_exchange_adapter():
    import pytest
    with pytest.raises(ValueError, match="must match"):
        CEXMarketDataProvider(
            provider_id="kraken-public-spot", venue_id="cex:kraken",
            adapter=FakeExchange(), pair_field="product_id", exact_pair="ETH-USD",
        )


def test_cex_provider_rejects_negative_or_nonpositive_market_metrics():
    import pytest
    exchange = FakeExchange()
    original = exchange.fetch_snapshot

    def invalid(pair):
        result = original(pair)
        result["ticker_24h"]["base_volume"] = -1
        return result

    exchange.fetch_snapshot = invalid
    provider = CEXMarketDataProvider(
        provider_id="coinbase-exchange-public", venue_id="cex:coinbase",
        adapter=exchange, pair_field="product_id", exact_pair="ETH-USD",
    )
    with pytest.raises(ValueError, match="cannot be negative"):
        provider.fetch_observations("eip155:1", "0xasset")


def test_cex_provider_rejects_inverted_top_of_book():
    import pytest
    exchange = FakeExchange()
    original = exchange.fetch_snapshot

    def inverted(pair):
        result = original(pair)
        result["order_book"]["best_bid"] = 2502
        result["order_book"]["best_ask"] = 2501
        return result

    exchange.fetch_snapshot = inverted
    provider = CEXMarketDataProvider(
        provider_id="coinbase-exchange-public", venue_id="cex:coinbase",
        adapter=exchange, pair_field="product_id", exact_pair="ETH-USD",
    )
    with pytest.raises(ValueError, match="best bid cannot exceed"):
        provider.fetch_observations("eip155:1", "0xasset")


import pytest


@pytest.mark.parametrize(
    "field, value, message",
    [
        ("timestamp", "2026-12-29T12:00:00", "must include a timezone"),
        ("timestamp", "not-a-timestamp", "must be ISO-8601"),
        ("ticker_url", "https://user:secret@exchange.example/ticker", "credential-free HTTPS"),
        ("ticker_url", "http://exchange.example/ticker", "credential-free HTTPS"),
        ("book_url", "https://exchange.example:8443/book", "credential-free HTTPS"),
    ],
)
def test_cex_provider_rejects_invalid_snapshot_timestamp_and_provenance(field, value, message):
    exchange = FakeExchange()
    original = exchange.fetch_snapshot

    def malformed(pair):
        result = original(pair)
        if field == "timestamp":
            result["observed_at"] = value
        elif field == "ticker_url":
            result["ticker_24h"]["source_url"] = value
        else:
            result["order_book"]["source_url"] = value
        return result

    exchange.fetch_snapshot = malformed
    provider = CEXMarketDataProvider(
        provider_id="coinbase-exchange-public", venue_id="cex:coinbase",
        adapter=exchange, pair_field="product_id", exact_pair="ETH-USD",
    )
    with pytest.raises(ValueError, match=message):
        provider.fetch_observations("eip155:1", "0xasset")


@pytest.mark.parametrize("value", [float("inf"), float("nan"), float("-inf")])
def test_cex_provider_rejects_non_finite_market_metrics(value):
    exchange = FakeExchange()
    original = exchange.fetch_snapshot

    def malformed(pair):
        result = original(pair)
        result["ticker_24h"]["last_price"] = value
        return result

    exchange.fetch_snapshot = malformed
    provider = CEXMarketDataProvider(
        provider_id="coinbase-exchange-public", venue_id="cex:coinbase",
        adapter=exchange, pair_field="product_id", exact_pair="ETH-USD",
    )
    with pytest.raises(ValueError, match="finite numeric"):
        provider.fetch_observations("eip155:1", "0xasset")


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda result: result["ticker_24h"].update(trade_count=1.5),
         "trade count must be an integer"),
        (lambda result: result["order_book"].update(spread_bps=80.0),
         "spread is inconsistent"),
    ],
)
def test_cex_provider_rejects_fractional_trade_count_and_inconsistent_spread(mutate, message):
    exchange = FakeExchange()
    original = exchange.fetch_snapshot

    def malformed(pair):
        result = original(pair)
        mutate(result)
        return result

    exchange.fetch_snapshot = malformed
    provider = CEXMarketDataProvider(
        provider_id="coinbase-exchange-public", venue_id="cex:coinbase",
        adapter=exchange, pair_field="product_id", exact_pair="ETH-USD",
    )
    with pytest.raises(ValueError, match=message):
        provider.fetch_observations("eip155:1", "0xasset")


def test_cex_24h_metrics_retain_measurement_window_and_exact_pair_provenance():
    provider = CEXMarketDataProvider(
        provider_id="coinbase-exchange-public", venue_id="cex:coinbase",
        adapter=FakeExchange(), pair_field="product_id", exact_pair="ETH-USD",
    )
    rows = provider.fetch_observations("eip155:1", "0xasset")
    volume = next(row for row in rows if row.metric_name == "cex_volume_24h")
    price = next(row for row in rows if row.metric_name == "cex_last_price")
    assert volume.period_start == "2026-12-28T12:00:00+00:00"
    assert volume.period_end == "2026-12-29T12:00:00+00:00"
    assert price.period_start == price.period_end == "2026-12-29T12:00:00+00:00"
    assert "ETH-USD" in volume.methodology
