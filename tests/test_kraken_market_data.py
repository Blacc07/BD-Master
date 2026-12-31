import pytest

from bd_master.sources.kraken_market_data import KrakenDataUnavailable, KrakenSpotMarketDataAdapter


def test_kraken_snapshot_normalizes_ticker_and_top_of_book():
    def fetch(url):
        if "/Ticker?" in url:
            return {"XXBTZUSD": {"c": ["65000.0", "1"], "v": ["10", "20"]}}
        return {"XXBTZUSD": {"bids": [["64990", "0.5", "1"]], "asks": [["65010", "0.4", "1"]]}}
    result = KrakenSpotMarketDataAdapter(fetch).fetch_snapshot("XBTUSD", depth=10)
    assert result["provider_id"] == "kraken-public-spot"
    assert result["ticker_24h"]["base_volume"] == 20
    assert result["order_book"]["spread_bps"] == pytest.approx((20 / 65000) * 10000)
    assert result["order_book"]["best_bid_quote_notional"] == 32495
    assert result["qualification_warning"]


def test_kraken_rejects_bad_pair_and_depth_before_fetch():
    calls = []
    adapter = KrakenSpotMarketDataAdapter(lambda url: calls.append(url))
    with pytest.raises(ValueError, match="exact Kraken pair"):
        adapter.fetch_snapshot("BTC USD")
    with pytest.raises(ValueError, match="depth"):
        adapter.fetch_snapshot("XBTUSD", depth=7)
    assert calls == []


def test_kraken_rejects_ambiguous_pair_result():
    def fetch(url):
        if "/Ticker?" in url:
            return {"A": {}, "B": {}}
        return {"A": {"bids": [["1", "1"]], "asks": [["2", "1"]]}}
    with pytest.raises(KrakenDataUnavailable, match="ambiguous"):
        KrakenSpotMarketDataAdapter(fetch).fetch_snapshot("PAIR")


def test_kraken_rejects_crossed_book_and_missing_volume():
    calls = {"count": 0}
    def fetch(url):
        calls["count"] += 1
        if "/Ticker?" in url:
            return {"PAIR": {"c": ["2"], "v": ["1", "1"]}}
        return {"PAIR": {"bids": [["3", "1"]], "asks": [["2", "1"]]}}
    with pytest.raises(KrakenDataUnavailable, match="crossed"):
        KrakenSpotMarketDataAdapter(fetch).fetch_snapshot("PAIR")
