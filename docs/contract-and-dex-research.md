# Contract identity and DEX market research (v1)

This increment adds two read-only adapters. Inputs must be exact chain/address
identifiers already connected to a candidate by attributable evidence.

## Sourcify contract lookup

Sourcify's v2 contract lookup is queried once per supplied EVM contract:
`GET https://sourcify.dev/server/v2/contract/{chainId}/{address}`.

A successful lookup records that Sourcify has a verified-contract record and
retains the match type when provided. A 404 becomes
`NOT_FOUND_IN_REGISTRY`; it is deliberately not a definitive invalidity or
fraud result. A Sourcify verification record proves source/bytecode
correspondence under its match criteria, not who owns or operates the contract.

Only individual candidate contracts should be queried. Sourcify explicitly
prohibits crawling its single-contract API for bulk downloads; use its published
dataset for legitimate bulk research.

## DEX Screener token-pair observations

The adapter calls
`GET /token-pairs/v1/{chainId}/{tokenAddress}` for an exact token address and
returns pair-level liquidity, 24-hour volume, buy/sell counts, and pair links.
It does not search by token name or ticker.

Pair data must remain pair-level. Do not blindly sum liquidity or volume across
pools: quote assets, duplicated routing, and pool overlap can distort totals.
An empty pair list is a missing market-data observation, not proof of invalidity.

DEX pair activity is not proof of company ownership, centralized-exchange
activity, or market-making activity. A separate evidence-backed attribution
step is mandatory before company-level use.

## Source and operating constraints

- Both APIs are public and require no API key for these lookups.
- Requests use a descriptive User-Agent, 10-second timeout, and 2 MB response cap.
- Responses include source URLs and observation timestamps.
- Missing/invalid responses fail closed or produce a non-definitive not-found
  state; no fabricated metric is substituted.
- No scoring, qualification, or company attribution is performed here.

## Remaining integration gaps

This is not yet a full identity or payment pipeline. Still required:
- official project/company source cross-check for the chain and contract;
- chain registry and contract deployment/code checks using a trusted RPC/explorer;
- proxy/implementation and token-standard analysis;
- longitudinal liquidity/volume and manipulation checks;
- on-chain merchant/payment activity measurement;
- connection from discovered company to attributable chain/address, metrics,
  decision engine, persistence, and internal submission.
