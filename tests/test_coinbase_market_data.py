import pytest

from bd_master.sources.coinbase_market_data import CoinbaseDataUnavailable, CoinbaseExchangeMarketDataAdapter


def test_coinbase_snapshot_returns_independent_ticker_and_book():
    def fetch(url):
        if url.endswith("/stats"):
            return {"last": "100", "volume": "250"}
        return {"bids": [["99", "2"]], "asks": [["101", "3"]]}
    result = CoinbaseExchangeMarketDataAdapter(fetch).fetch_snapshot("BTC-USD")
    assert result["provider_id"] == "coinbase-exchange-public"
    assert result["ticker_24h"]["base_volume"] == 250
    assert result["order_book"]["spread_bps"] == pytest.approx(200)
    assert result["order_book"]["best_ask_quote_notional"] == 303
    assert result["qualification_warning"]


def test_coinbase_rejects_invalid_product_id_without_network_call():
    calls = []
    adapter = CoinbaseExchangeMarketDataAdapter(lambda url: calls.append(url))
    with pytest.raises(ValueError, match="exact Coinbase"):
        adapter.fetch_snapshot("BTC USD")
    assert calls == []


def test_coinbase_rejects_crossed_or_empty_book():
    def fetch(url):
        if url.endswith("/stats"):
            return {"last": "100", "volume": "250"}
        return {"bids": [["101", "2"]], "asks": [["100", "3"]]}
    with pytest.raises(CoinbaseDataUnavailable, match="crossed"):
        CoinbaseExchangeMarketDataAdapter(fetch).fetch_snapshot("BTC-USD")


def test_coinbase_does_not_coerce_missing_volume_to_zero():
    def fetch(url):
        if url.endswith("/stats"):
            return {"last": "100"}
        return {"bids": [["99", "2"]], "asks": [["101", "3"]]}
    with pytest.raises(CoinbaseDataUnavailable, match="incomplete"):
        CoinbaseExchangeMarketDataAdapter(fetch).fetch_snapshot("BTC-USD")
