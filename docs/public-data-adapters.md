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

## Company-specific commercial adapter contract (research-only)

The optional provider-neutral contract in `bd_master.sources.commercial`
accepts typed observations with an exact company ID, pipeline, dimension,
structured value, source name/group, HTTPS source URL, exact excerpt, and
timezone-aware observation time. The bounded runner validates company and
pipeline attribution, rejects duplicate dimension/source records, isolates
provider errors per company, and reports failures as `UNAVAILABLE` rather
than converting them to zero values.

The orchestration integration is deliberately report-only:
- adapter calls are bounded by the cycle's `max_research_companies` limit;
- observations are not persisted as evidence or commercial metrics;
- observations do not enter qualification, scoring, or internal submissions;
- adapter-supplied attribution cannot mark an observation qualification-usable;
- no provider is configured by default (`NOT_CONFIGURED`).

This is an adapter interface and safety boundary, **not a live commercial data
source**. A provider must be implemented and reviewed independently before
it can be configured. Do not add credentials or enable provider calls in
production as part of this interface-only increment.

### Minimum evidence requirements before a provider can be accepted

**HFT / liquidity**
- A public exchange symbol, company press release, or aggregate order book is
  not proof that the company owns or controls an exchange account.
- Account-control evidence must independently link the legal company identity
  to the exact exchange account or an authoritative account registry.
- Trading-activity evidence must independently establish actual activity by
  that same company-controlled account over a defined, timestamped window.
- Account control and trading activity require distinct external source groups.
- Exchange-wide order-book and trade observations remain market context. They
  may only be associated with the company after the independent attribution
  requirements above are satisfied; they are not themselves proof of company
  activity or HFT/market-making.

**Crypto payments**
- A payment-product page establishes product fit only, not live customer usage.
- Payment activity must come from an independently attributable merchant,
  processor, settlement, or transaction record that links the company (or
  verified merchant account) to actual commercial payment use.
- Raw token transfers, wallet mentions, token supply, and exchange volume do
  not establish merchant acceptance, payment intent, revenue, or adoption.
- Any derived metric must state its measurement window, units, coverage,
  source limitations, and reproducible calculation method.

**Shared provider acceptance**
- Read-only access; documented source terms and permitted use.
- Explicit company/entity attribution method and known false-positive modes.
- HTTPS-only transport with validated redirects, DNS/IP protections against
  SSRF, bounded response size/timeouts, content-type checks, rate limits, and
  bounded retries for transient failures only.
- Exact source URL, retrieval/observation timestamps, source group, excerpt or
  auditable record reference, and explicit `UNKNOWN`/`UNAVAILABLE` states.
- Sanitized fixtures for valid, ambiguous, stale, conflicting, empty, and
  unavailable responses, plus controlled read-only smoke tests.
- No metric or qualification integration until a separate reviewed promotion
  path and acceptance tests prove provenance, freshness, units, and idempotency.

The current interface does not implement these provider-specific checks and
must not be represented as satisfying them. The source-specific gaps below
remain open until an actual provider is selected, implemented, and tested.
