# Public data adapters (v1)

BD Master uses read-only public endpoints. These adapters collect observations;
they do not independently identify companies, infer token ownership, assign
commercial scores, or qualify prospects.

## Binance public spot market data

~~~python
from bd_master.sources.public_market_data import BinanceSpotMarketDataAdapter

# Supply only an exact symbol already attributed to the candidate by evidence.
snapshot = BinanceSpotMarketDataAdapter().fetch_snapshot("BTCUSDT")
~~~

The adapter requests:
- GET /api/v3/ticker/24hr?symbol=... for exchange-reported rolling 24-hour
  last price, base volume, quote volume, and trade count.
- GET /api/v3/depth?symbol=...&limit=100 for a bounded order-book snapshot.

It calculates top-of-book spread in basis points, best-level quote notionals,
and summed quote notional across the returned bid/ask levels. These are
exchange-symbol observations, not company-specific trading metrics. A symbol
must first be attributed to the candidate through independent evidence.
The adapter never searches for symbols or guesses ticker aliases.

## DefiLlama stablecoin supply context

DefiLlamaStablecoinContextAdapter.fetch_latest_context() retrieves the latest
aggregate stablecoin supply value from the public stablecoin chart endpoint.
This is broad market context only. It is explicitly marked
qualification_usable: false and must never populate the Crypto Payments
payment_activity metric. Stablecoin supply is not transaction volume,
merchant payment volume, or proof of customer adoption.

## Reliability and failure handling

- No API key, account, trading permission, or paid service is used.
- Requests use a 10-second timeout and a 2 MB response ceiling.
- Non-JSON, malformed, oversized, invalid, or unavailable responses fail
  closed with PublicDataUnavailable; callers should record the source failure
  and follow the existing bounded retry policy.
- Each observation includes a source URL and observation timestamp.
- The adapters do not convert raw market observations into the qualification
  engine's 0–100 commercial metric scale. A separately documented scoring
  method and evidence-to-company attribution are required before that step.

## Still not implemented

This increment does not yet provide:
- company-to-token/contract attribution or verified contract identity;
- a cross-exchange liquidity view;
- historical time-window aggregation or manipulation/wash-trading detection;
- on-chain payment/merchant transaction measurement;
- funding, team, or public buying-signal extraction;
- end-to-end discovery-signal to company to adapter to decision orchestration.

These are explicit integration gaps, not assumed capabilities.
