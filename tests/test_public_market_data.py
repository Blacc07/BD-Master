from bd_master.sources.public_market_data import (
    BinanceSpotMarketDataAdapter,
    DefiLlamaStablecoinContextAdapter,
    PublicDataUnavailable,
)

import pytest


def test_binance_snapshot_calculates_spread_and_depth_with_provenance():
    responses = iter([
        {"lastPrice": "101", "volume": "12", "quoteVolume": "1200", "count": 45},
        {"bids": [["100", "2"], ["99", "3"]], "asks": [["102", "1.5"], ["103", "2"]]},
    ])
    result = BinanceSpotMarketDataAdapter(lambda url: next(responses)).fetch_snapshot("ABCUSDT")
    assert result["symbol"] == "ABCUSDT"
    assert result["order_book"]["spread_bps"] == pytest.approx(198.0198)
    assert result["order_book"]["bid_depth_quote_notional"] == 497
    assert result["order_book"]["ask_depth_quote_notional"] == 359
    assert result["ticker_24h"]["quote_volume"] == 1200
    assert result["ticker_24h"]["source_url"].startswith("https://data-api.binance.vision/")
    assert "not proof" in result["qualification_warning"]


@pytest.mark.parametrize("symbol", ["abcusdt", "ABC-USDT", "", "A", "A/B"])
def test_binance_rejects_malformed_symbol_inputs(symbol):
    with pytest.raises(ValueError):
        BinanceSpotMarketDataAdapter(lambda url: {}).fetch_snapshot(symbol)


def test_binance_rejects_invalid_order_book():
    responses = iter([
        {"lastPrice": "1", "volume": "1", "quoteVolume": "1", "count": 1},
        {"bids": [["102", "1"]], "asks": [["101", "1"]]},
    ])
    with pytest.raises(PublicDataUnavailable):
        BinanceSpotMarketDataAdapter(lambda url: next(responses)).fetch_snapshot("ABCUSDT")


def test_defillama_is_explicitly_context_only_not_payment_activity():
    adapter = DefiLlamaStablecoinContextAdapter(
        lambda url: [{"date": 1798000000, "totalCirculatingUSD": {"peggedUSD": 123456.0}}]
    )
    result = adapter.fetch_latest_context()
    assert result["stablecoin_supply_usd"] == 123456.0
    assert result["qualification_usable"] is False
    assert "not transaction" in result["qualification_warning"]
    assert result["source_url"] == "https://stablecoins.llama.fi/stablecoincharts/all"


def test_defillama_rejects_missing_supply_value():
    adapter = DefiLlamaStablecoinContextAdapter(
        lambda url: [{"date": 1798000000, "totalCirculatingUSD": {}}]
    )
    with pytest.raises(PublicDataUnavailable):
        adapter.fetch_latest_context()


def test_binance_depth_limit_is_allowlisted():
    with pytest.raises(ValueError):
        BinanceSpotMarketDataAdapter(lambda url: {}).fetch_snapshot("ABCUSDT", depth_limit=37)



def test_public_api_redirect_handler_allows_only_same_host_https_standard_port():
    from urllib.request import Request
    from bd_master.sources.public_market_data import _SameHostHTTPSRedirectHandler

    handler = _SameHostHTTPSRedirectHandler()
    request = Request("https://data-api.binance.vision/api/v3/ticker")
    redirected = handler.redirect_request(
        request, None, 301, "Moved", {}, "https://data-api.binance.vision/v2/ticker",
    )
    assert redirected.full_url == "https://data-api.binance.vision/v2/ticker"


@pytest.mark.parametrize("target", [
    "https://attacker.example/collect",
    "http://data-api.binance.vision/api/v3/ticker",
    "https://data-api.binance.vision:8443/api/v3/ticker",
    "https://user:pass@data-api.binance.vision/api/v3/ticker",
])
def test_public_api_redirect_handler_rejects_unsafe_redirect_targets(target):
    from urllib.request import Request
    from bd_master.sources.public_market_data import (
        PublicDataUnavailable, _SameHostHTTPSRedirectHandler,
    )

    handler = _SameHostHTTPSRedirectHandler()
    request = Request("https://data-api.binance.vision/api/v3/ticker")
    with pytest.raises(PublicDataUnavailable, match="unsafe"):
        handler.redirect_request(request, None, 302, "Found", {}, target)


def test_binance_rejects_boolean_numeric_fields():
    responses = iter([
        {"lastPrice": "101", "volume": "12", "quoteVolume": True, "count": 45},
        {"bids": [["100", "2"]], "asks": [["102", "1"]]},
    ])
    with pytest.raises(PublicDataUnavailable, match="numeric field"):
        BinanceSpotMarketDataAdapter(lambda url: next(responses)).fetch_snapshot("ABCUSDT")


def test_binance_rejects_fractional_trade_counts():
    responses = iter([
        {"lastPrice": "101", "volume": "12", "quoteVolume": "1200", "count": 45.5},
        {"bids": [["100", "2"]], "asks": [["102", "1"]]},
    ])
    with pytest.raises(PublicDataUnavailable, match="integer field"):
        BinanceSpotMarketDataAdapter(lambda url: next(responses)).fetch_snapshot("ABCUSDT")
