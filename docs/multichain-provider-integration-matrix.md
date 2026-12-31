# Priority-chain provider integration and commercial-use matrix

**Scope:** the 13 priority networks only. **Budget:** $0. **Research boundary:** read-only public endpoints; no wallet credentials, signing, transactions or paid enrichment.

This matrix distinguishes code integration from operational and legal approval. A public endpoint or successful test is not proof of an unlimited quota or commercial-use permission. Unless an authoritative provider terms page has been reviewed and recorded with a date, commercial-use status remains **REVIEW_REQUIRED**. Do not promote any provider to a production dependency based only on this matrix.

| Network | Network ID | Implemented source paths | Actual available data in current code | Not covered / important limitation | Current status |
|---|---|---|---|---|---|
| Ethereum | `eip155:1` | PublicNode JSON-RPC; DEX Screener | Chain ID, block height, bytecode, ERC-20 supply/decimals; address-driven DEX pair snapshots | No full indexer, holder distribution, issuer proof or historical candles | PARTIALLY_SUPPORTED |
| Solana | `solana` | Public Solana JSON-RPC; DEX Screener | Finalized slot, mint/account ownership checks, SPL supply; address-driven DEX pair snapshots | No transaction indexer, holders or issuer proof | PARTIALLY_SUPPORTED |
| BNB Smart Chain | `eip155:56` | PublicNode JSON-RPC; DEX Screener | Chain ID, block height, bytecode, ERC-20 supply/decimals; DEX pair snapshots | No full indexer or historical candles | PARTIALLY_SUPPORTED |
| Base | `eip155:8453` | PublicNode JSON-RPC; DEX Screener | Chain ID, block height, bytecode, ERC-20 supply/decimals; DEX pair snapshots | No full indexer or historical candles | PARTIALLY_SUPPORTED |
| Arbitrum One | `eip155:42161` | PublicNode JSON-RPC; DEX Screener | Chain ID, block height, bytecode, ERC-20 supply/decimals; DEX pair snapshots | No full indexer or historical candles | PARTIALLY_SUPPORTED |
| Polygon PoS | `eip155:137` | PublicNode JSON-RPC; DEX Screener | Chain ID, block height, bytecode, ERC-20 supply/decimals; DEX pair snapshots | Polygon zkEVM and other Polygon networks are not implied | PARTIALLY_SUPPORTED |
| TRON | `tron` | TRON full-node API; DEX Screener | Latest block height, native TRX account balance, TRC-20 name/symbol/decimals/raw total supply for exact contract and caller addresses; DEX pair snapshots | TRC-20 decimals and raw totalSupply() now supported for a supplied exact contract address; transfers, holders and token discovery not yet integrated | PARTIALLY_SUPPORTED |
| Avalanche C-Chain | `eip155:43114` | PublicNode JSON-RPC; DEX Screener | Chain ID, block height, bytecode, ERC-20 supply/decimals; DEX pair snapshots | No full indexer or historical candles | PARTIALLY_SUPPORTED |
| TON | `ton` | TON Center v2; DEX Screener | Masterchain sequence, raw-format account balance, Jetton raw total supply and mintable flag for exact master address; DEX pair snapshots | Jetton master raw total_supply and mintable flag now supported for an exact master address; decimals, transfers, holders and token discovery not integrated | PARTIALLY_SUPPORTED |
| Sui | `sui` | Sui public fullnode; DEX Screener | Latest checkpoint, exact Move coin metadata and total supply; DEX pair snapshots | No transaction history or holder analytics | PARTIALLY_SUPPORTED |
| Aptos | `aptos` | Aptos REST; DEX Screener | Ledger version, legacy CoinInfo metadata, Fungible Asset metadata decimals; DEX pair snapshots | Supply, balances, holders and transaction history not integrated | PARTIALLY_SUPPORTED |
| OP Mainnet | `eip155:10` | PublicNode JSON-RPC; DEX Screener | Chain ID, block height, bytecode, ERC-20 supply/decimals; DEX pair snapshots | No full indexer or historical candles | PARTIALLY_SUPPORTED |
| Hyperliquid | `hyperliquid` | Native public info endpoint; DEX Screener | Perpetual mark/oracle prices, funding, open interest, 24h notional volume; DEX pair snapshots | No order-book depth snapshots, liquidation history or historical candles | PARTIALLY_SUPPORTED |

## Provider terms and zero-budget controls

| Provider / endpoint family | Access model currently used | Key / paid dependency | Quota and availability | Commercial-use / retention decision |
|---|---|---|---|---|
| DEX Screener public API | Public HTTP API | No paid key used by adapter | Endpoint-specific limits can change; adapter must handle 429 and outages | REVIEW_REQUIRED; verify current API terms and attribution before production |
| PublicNode RPC | Public HTTPS JSON-RPC | No paid key used by adapter | Public best-effort service; no guaranteed SLA | REVIEW_REQUIRED; verify endpoint terms, quotas and commercial-use permission |
| Solana public RPC | Public HTTPS JSON-RPC | No paid key used by adapter | Public shared endpoint; rate-limited | REVIEW_REQUIRED; verify current terms and quotas |
| TRON Grid public node | Public HTTPS full-node API | Adapter currently sends no API key | Public endpoint may throttle or require key under current policy | REVIEW_REQUIRED; verify current key/quota and commercial-use terms |
| TON Center v2 | Public HTTPS API | Adapter currently sends no API key | Public endpoint may throttle or change anonymous access | REVIEW_REQUIRED; verify current key/quota and commercial-use terms |
| Sui public fullnode | Public HTTPS JSON-RPC | No paid key used by adapter | Public shared endpoint; rate-limited | REVIEW_REQUIRED; verify current endpoint policy |
| Aptos public REST | Public HTTPS REST | No paid key used by adapter | Public shared endpoint; rate-limited | REVIEW_REQUIRED; verify current endpoint policy |
| Hyperliquid public info API | Public HTTPS POST | No paid key used by adapter | Public API limits apply; no SLA | REVIEW_REQUIRED; verify current API terms and data-use policy |
| Coinbase Exchange public market data | Public HTTPS | No paid key for public market data | Endpoint/product-specific limits | REVIEW_REQUIRED; verify current terms and commercial-use conditions |
| Kraken public market data | Public HTTPS | No paid key for public market data | Endpoint-specific rate limits | REVIEW_REQUIRED; verify current terms and commercial-use conditions |

## Release controls

1. A network is only `PARTIALLY_SUPPORTED` when an adapter exists; this does not mean the source is continuously available or commercially approved.
2. The provider registry must record provider identity, access model, commercial-use status, endpoint, quota notes and last successful retrieval. Unknown terms remain `REVIEW_REQUIRED`.
3. No paid API, paid enrichment, purchased contact data or credentialed scraping is permitted under the $0 constraint.
4. Cache requests, apply per-provider rate limits/backoff, and preserve 429/5xx/source-unavailable evidence. Never convert missing data to zero.
5. Keep observations `UNVERIFIED` until identity and source corroboration are completed. An RPC response is not proof of project ownership or commercial demand.
6. Before production use, an operator must record a dated review of each provider's official terms, quotas, attribution, retention and commercial-use permission. If terms are ambiguous, disable that provider for production and use another permitted source.
7. Do not advertise 30-day historical coverage until the application has collected and retained at least 30 days of timestamped observations or has a permitted historical source. Current rolling 24-hour aggregates are not historical candles.

## Remaining engineering and operational work

The following capabilities are already implemented in the current main tree and should not be treated as unbuilt tasks: TRC-20 contract metadata and raw supply reads; TON Jetton master metadata and raw supply reads; bounded operator-invoked market snapshot collection; and normalized DEX observation persistence.

The remaining work is primarily acceptance and measured coverage:

- Run the manual live-source smoke workflow and retain per-provider success, throttle, empty-result and error evidence.
- Complete dated provider-terms, quota, attribution, retention and commercial-use reviews before enabling each provider for production.
- Expand actual metric coverage beyond the 13 priority networks only when a free public adapter, exact-identity validation, rate-limit handling and regression tests exist. A registry entry is not an integrated adapter.
- Accumulate historical observations through operator-controlled collection; do not claim historical coverage until timestamps demonstrate it.
- Keep observations unverified until exact asset identity and source provenance are established. Attach token-level market gaps to companies only after first-party chain-and-contract attribution; never infer a missing payment capability or buying mandate from absent data.
- Complete the four-opportunity real-prospect shadow trial and reconcile lead exports against evidence and qualification decisions.


### TRON TRC-20 and TON Jetton contract reads

The TRON adapter now supports read-only `triggerconstantcontract` calls for TRC-20 `name()`, `symbol()`, `decimals()` and `totalSupply()`. It validates Base58Check or hex contract and caller addresses, validates ABI response shape and bounds dynamic string decoding, and records raw total supply separately from decimals. No token transfers, signing or transaction submission are performed.

The TON adapter now supports read-only `runGetMethod(get_jetton_data)` for an exact raw-format Jetton master address. It extracts raw total supply and the TVM mintable flag from the stack, validates the stack types and values, and does not infer decimal-adjusted supply or user activity. Both adapters retain `UNVERIFIED` status pending independent contract/project identity verification.


### Operator-invoked historical snapshot collection

`bd_master.research.market_snapshot_collector.collect_market_snapshots` now provides a bounded collection primitive. It accepts explicit provider/network/asset requests, enforces a configurable request cap, rejects duplicate or unconfigured providers, validates every observation against the exact requested identity, records per-request failures, and persists valid observations through the repository with freshness metadata. A malformed batch is rejected as a whole for that request.

The collector deliberately has no background schedule and performs no automatic token discovery. Operators control cadence and asset selection; repeated invocations create timestamped history in the append-only observation store. Historical coverage accumulates only after successful collection over time. It does not fabricate backfill or imply 30-day coverage. Provider and network registry foreign keys remain mandatory.


### Normalized DEX observation bridge

`DexScreenerMarketDataProvider` implements the provider-neutral `MarketDataProvider` contract and converts exact-token pair snapshots into append-only `MarketObservation` rows. It emits separate pair-level observations for price, reported liquidity, 24-hour volume and buy/sell transaction counts, retaining venue/pair identity, provider ID, source URL and retrieval timestamp. Missing provider metrics are persisted as `None` with `UNAVAILABLE`, never coerced to zero.

The initial adapter allowlist maps the 13 canonical Chain Registry network IDs (including EIP-155 CAIP-style IDs for EVM networks) to DEX Screener slugs. This is a query allowlist, not proof that all networks have equal token coverage or that DEX Screener returns a pair for every token. Pair results remain `UNVERIFIED` and do not establish token ownership, project identity, executable depth, or commercial demand. A zero-pair response means only that this endpoint returned no matching pair for the supplied identifier at that time.

The bridge can be passed to `collect_market_snapshots` as a provider with explicit `SnapshotRequest("dexscreener", network_id, asset_identifier)` values. Persistence still requires the network and provider to be present in the database registries. No automatic discovery schedule or qualification side effect is introduced.


The repository now idempotently seeds DEX Screener's provider and token-pair endpoint metadata. Both records begin with `REVIEW_REQUIRED`; no terms URL, commercial-use approval, attribution status or rate-limit value is fabricated. The seed uses insert-if-absent semantics so a later human review decision is not overwritten on database initialization. Until that review is completed, the integration is technically testable but must not be represented as commercially cleared.


### Normalized CEX observation bridge

`CEXMarketDataProvider` now adapts the existing read-only Coinbase, Kraken and Binance snapshot adapters to the same `MarketDataProvider` contract used by DEX research. The caller must configure an exact exchange pair identifier and explicitly provide the independently verified chain and asset identity. The bridge normalizes last price, 24-hour base/quote volume when available, trade count when available, best bid/ask, spread in basis points and top-of-book quote notionals. It retains venue, source URL and retrieval time, and marks source observations `UNVERIFIED` until independently corroborated.

The provider is compatible with the bounded snapshot collector when an exact pair is configured at construction. It does not discover symbols, infer token identity from tickers, compare unrelated quote currencies, or attribute venue-wide activity to a project. Coinbase/Kraken/Binance public adapters remain separate venue implementations; Binance is optional, not the system's market-data centre. Full-depth execution cost and 30-day history are not inferred from a level-1 snapshot or a 24-hour ticker.


CEX adapter configuration must also specify the base-asset and quote-asset units for each exact pair. When these are not known, the bridge retains explicit `*_UNSPECIFIED` units, preventing unlike quote currencies from being silently treated as comparable. Cross-venue price dispersion is meaningful only when the network, asset identity, measurement period and quote unit align.

The CEX bridge also persists multi-level bid/ask quote-notional depth when a source adapter exposes it (currently the Binance adapter); Coinbase's level-1 book and the current Kraken bridge do not claim equivalent full-depth coverage. Depth values retain their configured quote currency and are not extrapolated from best-level size.


## Cross-venue CEX comparison timing

Spot-price comparisons align observations by network, exact asset identifier, metric and quote unit, then require their retrieval timestamps to fall within a configurable maximum snapshot-age window (default: 120 seconds). If timestamps are missing, invalid or outside that window, the group is marked `TIME_MISMATCH` and no price-dispersion figure is calculated. This avoids presenting stale or asynchronous prices as a simultaneous cross-venue comparison. Period-based metrics retain their exact measurement-period identity.


## CEX observation normalization details

- Price, best-bid and best-ask units use the common `{QUOTE}_per_base` convention so adapters can compare the same quote currency without embedding exchange-specific ticker symbols in the unit.
- Base volume uses `{BASE}/24h` or the normalized `base_units` convention; quote volume and quote-denominated depth use the quote currency.
- A CEX snapshot with a negative volume/depth/spread, non-positive price, or crossed top-of-book (bid above ask) is rejected rather than stored as valid market evidence.
- The exact exchange product and network/asset mapping remain caller-supplied configuration. The adapter does not infer token-contract identity from a ticker symbol; operators must independently verify the mapping before treating CEX observations as evidence about a token.


### Snapshot collector input hardening

The operator-invoked snapshot collector validates its freshness window before any provider call (1 second to 31 days, integer only) and rejects provider objects that do not implement the required fetch contract. Request bounds, duplicate identities and observation/request identity checks remain enforced. This prevents malformed collection settings from reaching persistence and makes provider configuration errors fail before network access.


### Non-EVM token identity matching

DEX pair matching now preserves case for non-EVM identifiers, including Solana public keys and Move type identifiers used by Sui/Aptos. EVM hex addresses remain case-insensitive. This distinction is enforced both at the source-response filter and at the provider-to-observation bridge, preventing a case-folded non-EVM identifier from being mistaken for the requested asset.


### DEX snapshot input validation

The DEX Screener adapter now rejects timestamps without an explicit timezone, malformed or credential-bearing source URLs, negative/non-finite/non-numeric metric values, and fractional transaction counts. Missing metrics remain null and are persisted as UNAVAILABLE; they are never converted to zero. Cross-venue spot comparisons also reject timezone-naive retrieval timestamps as TIME_MISMATCH.


### Token discovery identity and provenance hardening

DEX Screener discovery deduplicates EVM hexadecimal addresses case-insensitively but preserves exact case for Solana and other non-EVM identifiers. The normalized DEX observation adapter now requires the official `api.dexscreener.com` HTTPS host (port 443/default, no embedded credentials), rather than accepting an arbitrary HTTPS URL as provider provenance. Regression tests cover case-distinct Solana mint identifiers, EVM case normalization and forged source hosts.


### Provider-neutral snapshot persistence boundary

Before any batch is persisted, the collector now validates every observation's exact provider/network/asset identity, credential-free HTTPS source URL, timezone-aware retrieval timestamp and timezone-aware measurement-period bounds. One invalid row rejects that request's entire observation batch, while independent requests continue; valid batches can still be saved. This prevents malformed or misattributed provider records from entering the shared market-observation store.


Measurement-period validation now also rejects non-string period bounds and reversed ranges (`period_start` after `period_end`) before persistence. This protects downstream 7/30-day activity calculations from malformed provider windows.


External DEX numeric parsing rejects JSON booleans and nulls instead of allowing Python's boolean-as-integer behavior to turn `true` into a plausible `1.0` market metric. Missing provider fields are handled explicitly as unavailable by the adapter.


### CEX adapter validation

The provider-neutral CEX bridge now validates timezone-aware ISO-8601 snapshot timestamps, credential-free HTTPS provenance URLs (including rejecting nonstandard ports), and finite numeric market values before creating observations. It continues to preserve missing metrics as unavailable and rejects inverted best bid/ask. This validation applies to the common bridge for Coinbase, Kraken and other configured public exchange adapters.


The SQLite persistence layer independently repeats measurement-period validation, so callers that bypass the snapshot collector cannot insert naive, malformed or reversed measurement windows. The database boundary remains authoritative rather than relying on one orchestration path.


CEX normalization also rejects fractional 24-hour trade counts and checks provider-reported spread basis points against the spread implied by best bid/ask (with a small rounding tolerance). This prevents inconsistent book snapshots from being used in venue comparisons.


### DEX token discovery feed hardening

The discovery adapter now validates EVM candidate IDs as 20-byte hexadecimal contract addresses and Sui/Aptos candidates as Move type identifiers. Candidate project URLs, icons and social/website links are retained only when they are credential-free HTTPS URLs on the default HTTPS port; untrusted links are dropped and descriptions are bounded. Each discovery signal carries its endpoint URL and observation timestamp. This is still a promotion/profile feed, not exhaustive token discovery, issuer verification or proof of buyer intent. Boost/paid-promotion appearance must never be interpreted as willingness to buy BD Master services.

Official endpoint reference: https://docs.dexscreener.com/api/reference (latest profiles and boost feeds; documented 60 requests/minute). Provider commercial-use and redistribution terms remain REVIEW_REQUIRED pending a dated legal/terms review.


Candidate records from profile and boost feeds are explicitly marked `PROMOTIONAL_OR_PROFILE_VISIBILITY_ONLY`, `commercial_buying_intent=false` and `qualification_status=REVIEW_REQUIRED`. Repeated appearances from one feed are deduplicated. Neither a paid boost nor a token profile is evidence that its issuer wants to purchase market-making, HFT or payment-card services.


### Market observation time integrity

The shared snapshot collector rejects provider timestamps more than five minutes in the future and rejects measurement windows ending materially after their retrieval timestamp. This check occurs before persistence and applies to every provider adapter, not only DEX Screener. It prevents future-dated source data from appearing fresh or contaminating time-series analysis. Historical observations remain allowed when their period boundaries are timezone-aware and ordered.


### Exact asset identifier validation at the DEX boundary

Before any DEX Screener lookup, the adapter validates the requested asset identifier against its network format: EVM networks require a 20-byte hexadecimal contract address; Solana requires a base58 mint-like identifier; TRON requires a Base58Check-style `T` address shape; Sui and Aptos require Move type identifiers. TON and Hyperliquid currently retain bounded provider-specific identifiers and should not be treated as canonicalized until dedicated format adapters are implemented. Invalid identifiers fail before network access. This prevents malformed symbols, truncated addresses and cross-network identifiers from being mistaken for exact token identity.


### Free-source request efficiency

DEX Screener token-pair and discovery adapters now use a bounded per-adapter in-memory GET cache (default 15-second TTL, 256 entries; configurable within strict bounds and disableable with TTL zero). Cached payloads are deep-copied to prevent callers mutating shared cache state. This reduces repeated identical requests while keeping market snapshots short-lived. It is not a substitute for a provider-wide distributed rate limiter; parallel independent adapter instances/processes still need orchestration-level quota coordination.

Cached observations preserve the original cache-fill retrieval timestamp rather than refreshing `observed_at` on cache hits. This prevents repeated reads of a cached payload from making old market data appear newly retrieved.


Cross-venue comparisons now retain all observations for audit but exclude rows explicitly marked `STALE` or `UNAVAILABLE` from price dispersion. The comparison output lists eligible venues and observations, counts excluded rows, and returns `INSUFFICIENT_FRESH_DATA` rather than manufacturing a multi-venue comparison when fewer than two eligible venues remain. Stale historical rows cannot dominate a current price comparison.


If every observation in a comparison is stale, the comparison status is explicitly `STALE` (not `UNAVAILABLE`). If stale/unavailable rows leave fewer than two eligible venues, the status is `INSUFFICIENT_FRESH_DATA`; the original rows and exclusion reasons remain in the result for audit.


DEX pair provenance URLs returned inside provider payloads are treated as untrusted. Only credential-free HTTPS links on the default HTTPS port are retained; otherwise the adapter falls back to the exact API endpoint that supplied the pair. Regression coverage includes JavaScript URLs, HTTP, embedded credentials and nonstandard ports.


Hyperliquid native perpetual numeric parsing also rejects JSON booleans explicitly; Python would otherwise coerce `true`/`false` to `1.0`/`0.0`. This protects mark/oracle price, funding, open interest and notional volume from malformed provider payloads.


### DEX observation persistence path

The priority-chain research service now exposes `persist_dex_market_observations(repository, network_id, token_identifier)`. It fetches exact-token DEX pair metrics, normalizes source-attributed observations, and appends them through the repository's `save_market_observations` contract. Empty responses remain empty (no synthetic zero observations); stored rows remain `UNVERIFIED` and this method has no qualification, CRM, outreach or trading side effects. The database requires the provider/network registry entries to exist before persistence. This provides a tested collection-to-evidence-store path, not historical backfill or proof of issuer identity.


DEX pair ingestion treats malformed nested `liquidity`, `volume` and `txns` containers as unavailable metrics rather than crashing or converting them to zero. Pair-creation timestamps are retained only as positive integer milliseconds (booleans rejected). This protects partial public responses and preserves the unknown-vs-zero distinction.


### Exact EVM token-supply precision

ERC-20 `totalSupply()` is a uint256. Normalizing that value through binary float can silently lose integer precision. The market-observation contract now accepts finite `Decimal` values and the EVM adapter scales raw base units using decimal arithmetic; SQLite persistence serializes the exact decimal string. This remains contract-reported total supply, not circulating supply, and does not establish issuer ownership or token legitimacy.


A follow-up precision review also removed a subtle Decimal-context rounding risk: ERC-20 supply normalization now constructs the decimal coefficient/exponent directly from the raw uint256 and decimals, rather than dividing under the process Decimal precision context. This preserves every significant digit for large token supplies.


### Exact non-EVM quantity handling

Token quantities and native account balances are integer-backed on several priority networks. Solana SPL mint supply and Sui coin supply are now normalized from raw integer base units with `Decimal` coefficient/exponent construction, not binary floating-point UI values. TON Jetton raw supply and nanotons, and TRON TRC-20 raw supply and native sun balances, remain Python integers end-to-end. This preserves large on-chain integers (including values beyond IEEE-754 exact-integer range) through observation creation and SQLite's decimal-string serialization. Raw-unit metrics remain explicitly raw and are not mislabeled as human-adjusted token supply.

The general provider comparison routine also retains original numeric values and uses decimal arithmetic for its 1% discrepancy test; it no longer rounds uint256-derived observations through `float` before deciding whether sources disagree.


### Exact DEX decimal ingestion and comparison

The DEX Screener JSON reader now parses JSON decimal numbers as `Decimal` and validates non-negative market metrics without converting them through binary floating point. Exact decimal strings are retained for USD price, pool liquidity and 24-hour volume. The provider-neutral DEX bridge accepts these finite Decimal values, and both provider-disagreement and cross-venue price-dispersion checks use sufficient local Decimal precision for large values. This prevents a large numeric magnitude from hiding a meaningful difference during comparison. Integer transaction counts remain integers; malformed, non-finite, negative and boolean metrics remain rejected. These changes improve numeric fidelity, not source verification or commercial-use approval.


Aptos DEX token-pair lookup accepts both legacy Move Coin type tags and modern Fungible Asset Metadata object addresses. These are distinct asset identity forms; callers must supply the exact metadata object address or exact Move type rather than a ticker or display symbol. This is lookup compatibility only and does not establish issuer ownership.


### Public-provider resilience

The shared public JSON reader now retries transient HTTP 429 and selected 5xx responses at most twice after the initial attempt. It uses a bounded delay (maximum two seconds per retry), honors numeric `Retry-After` values only within that cap, and then returns a typed source-unavailable error rather than looping. Network-level URL/timeout failures also receive bounded retries. This is best-effort resilience, not a provider SLA or a substitute for endpoint-specific quota monitoring; caching remains enabled at the adapter layer.


### Persistent provider quota gate

A SQLite-backed quota ledger now atomically reserves request slots by provider, endpoint and fixed UTC window. The optional `quota_gate` hook on `collect_market_snapshots` is evaluated before a provider is contacted; an exhausted quota skips the outbound request, while a quota-store error is recorded as a failed request and also fails closed. The supplied `SQLiteProviderQuotaGate` maps seeded provider IDs to endpoint IDs. Reviewed limits can be supplied per provider; where limits are unknown, request counts are still recorded with a NULL limit rather than inventing a provider quota. This is an enforceable local budget gate, not automatic discovery of provider-side limits. The operator must update configured caps from current provider terms and retain `REVIEW_REQUIRED` status until that review is done.
