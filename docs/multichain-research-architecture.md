# Multi-chain research architecture and provider assessment

**Budget:** $0 for paid data, enrichment, APIs or contact databases.  
**Boundary:** read-only public research. No trading, signing, wallet access or transaction submission.

## Architecture

```mermaid
flowchart TD
  R[Chain Registry] --> A[Provider Adapter Registry]
  A --> O[On-chain observations]
  A --> D[DEX market observations]
  A --> C[CEX market observations]
  O --> N[Normalized evidence ledger]
  D --> N
  C --> N
  N --> Q[Existing qualification engine]
  Q --> H[Human review and evidence dispositions]
  P[Official project / company sources] --> N
  L[Terms, quota, freshness and source health] --> A
```

The chain registry is descriptive metadata, not a claim that every network is integrated. The provider-neutral observation contract is implemented in `research/market_data.py`; it requires exact network + asset identity, units, source, provider, retrieval timestamp and verification state. `compare_observations` only compares like-for-like venue/metric/unit/period tuples, retains every provider row and flags >1% differences without selecting a winner. On-chain, DEX and CEX data remain separate. Raw market observations cannot become qualification evidence without the existing identity, source and human-review controls. No token is linked to a company by ticker alone.

## Initial implementation scope: 13 priority networks

The first delivery is restricted to the requested priority list: Ethereum, Solana, BNB Smart Chain, Base, Arbitrum One, Polygon PoS, TRON, Avalanche C-Chain, TON, Sui, Aptos, OP Mainnet and Hyperliquid. A routing adapter maps each canonical network ID to its explicit DEX Screener chain slug. It only accepts an exact caller-supplied token/asset identifier and returns pair-level DEX observations. It does not discover tokens, index chain activity, identify issuers or provide CEX depth. Hyperliquid perpetual market context is now available through a separate native read-only adapter; order-book depth snapshots, liquidations and historical candles remain out of scope.

| Priority network | Canonical network ID | DEX provider slug | Current claim |
|---|---|---|---|
| Ethereum | `eip155:1` | `ethereum` | PARTIALLY_SUPPORTED |
| Solana | `solana` | `solana` | PARTIALLY_SUPPORTED |
| BNB Smart Chain | `eip155:56` | `bsc` | PARTIALLY_SUPPORTED |
| Base | `eip155:8453` | `base` | PARTIALLY_SUPPORTED |
| Arbitrum One | `eip155:42161` | `arbitrum` | PARTIALLY_SUPPORTED |
| Polygon PoS | `eip155:137` | `polygon` | PARTIALLY_SUPPORTED |
| TRON | `tron` | `tron` | PARTIALLY_SUPPORTED |
| Avalanche C-Chain | `eip155:43114` | `avalanche` | PARTIALLY_SUPPORTED |
| TON | `ton` | `ton` | PARTIALLY_SUPPORTED |
| Sui | `sui` | `sui` | PARTIALLY_SUPPORTED |
| Aptos | `aptos` | `aptos` | PARTIALLY_SUPPORTED |
| OP Mainnet | `eip155:10` | `optimism` | PARTIALLY_SUPPORTED |
| Hyperliquid | `hyperliquid` | `hyperliquid` | PARTIALLY_SUPPORTED |

Hyperliquid now has a separate native, read-only perpetual-market adapter using the public `metaAndAssetCtxs` information endpoint. It matches the exact asset name and emits mark price, oracle price, funding rate, open interest and 24-hour notional volume as separate `MarketObservation` rows. Funding is signed (negative values are valid); other nonnegative market fields reject negative or non-finite values. This does not cover order placement, wallets, spot universe or historical candles, and returned observations remain `UNVERIFIED` pending independent corroboration.

Solana now also has a read-only native JSON-RPC adapter. It validates a decoded 32-byte base58 mint identifier, reads finalized slot and account existence, verifies ownership by a recognized SPL Token program, and retrieves token supply with raw amount/decimals provenance. It does not provide transaction history, holder distribution, token metadata authority, or issuer identity. Observations remain `UNVERIFIED` and require corroboration. The public RPC endpoint is rate-limited and its commercial-use/availability terms must be reviewed before production dependency.

Aptos now has a read-only REST adapter for legacy `0x1::coin::CoinInfo<CoinType>` resources. It verifies the mainnet chain ID and preserves the exact Move coin type plus name, symbol and decimals in a structured metadata result; the numeric observation ledger records decimals only. It does not claim modern Fungible Asset coverage, token supply, holders or transaction history. Responses remain `UNVERIFIED`.

Sui now has a read-only public fullnode adapter for exact fully-qualified Move coin types. It retrieves latest checkpoint, coin metadata and total supply with base-unit/decimals provenance; it does not infer ownership, holders, transaction history or issuer identity. Responses remain `UNVERIFIED`, and public endpoint rate/terms must be reviewed before production reliance. The priority research facade routes Sui requests to this native adapter rather than treating the DEX API as chain activity.

The priority adapter also exposes `fetch_market_observations`, converting returned pair data into the provider-neutral `MarketObservation` contract for liquidity, 24-hour volume, buy/sell counts and price. Each row carries network + exact asset ID, pair-specific venue identity, source URL, provider ID, retrieval time, unit and period where applicable. Missing provider fields are omitted rather than converted to zero; values remain `UNVERIFIED` until corroborated. The 24-hour window is represented as retrieval time minus 24 hours because the provider reports a rolling 24-hour aggregate, not a fixed historical candle.

A first token-discovery adapter now queries DEX Screener's latest token-profile and boost feeds, filters results to the requested priority-chain slugs, and deduplicates candidates by chain + lowercased asset identifier. This is intentionally a *signal feed*, not an exhaustive token registry: profile/boost visibility is promotion-biased, absence is not evidence of no market, and candidate identity does not establish issuer ownership. Candidates must pass exact-token pair lookup, independent project/official-link verification and commercial eligibility before entering the prospect queue. The adapter records its endpoint URLs and retrieval time; no paid enrichment has been introduced.

For the initial 13, Ethereum, BNB Smart Chain, Base, Arbitrum, Polygon, Avalanche and OP Mainnet additionally have a read-only PublicNode JSON-RPC adapter that checks the returned chain ID before requesting contract bytecode, latest block height and ERC-20 total supply/decimals. This is not a full indexer and does not provide transaction history, holders, circulating supply, token metadata for non-standard contracts or historical balances. The public endpoint is a best-effort free endpoint; availability, quotas and commercial-use terms must be confirmed before production reliance. Its observations remain UNVERIFIED. The status means only the enumerated adapter capabilities exist; it is not a live-response certification or full chain support. Every provider response must still be checked for the requested asset identity before qualification.

## Chain registry status (2026-12-29)

| Group | Network | Status | Actual coverage / limitation |
|---|---|---|---|
| L1 | Bitcoin | RESEARCH_ONLY | No UTXO adapter |
| L1 | Ethereum | PARTIALLY_SUPPORTED | Address-driven DEX pairs plus chain-ID-checked public RPC for code, block height and ERC-20 supply; no full indexer |
| L1 | Solana | PARTIALLY_SUPPORTED | Native finalized slot + exact SPL mint supply and address-driven DEX pair data; no transaction-history indexer |
| L1 | BNB Smart Chain | PARTIALLY_SUPPORTED | Address-driven DEX pairs plus chain-ID-checked public RPC for code, block height and ERC-20 supply; no full indexer |
| L1 | TRON | PARTIALLY_SUPPORTED | Native block height + native TRX account balance; no TRC-20 balance/transfer indexer |
| L1 | Hyperliquid | PARTIALLY_SUPPORTED | Native perp mark/oracle price, funding, open interest and 24h notional context; no depth snapshots or historical candles |
| L1 | Avalanche | PARTIALLY_SUPPORTED | Address-driven DEX pairs plus chain-ID-checked public RPC for code, block height and ERC-20 supply; no full indexer |
| L1 | Sui | PARTIALLY_SUPPORTED | Native Move coin metadata + total supply and address-driven DEX pair data; no transaction history |
| L1 | Aptos | PARTIALLY_SUPPORTED | Legacy CoinInfo and modern Fungible Asset metadata decimals + ledger version; no supply, balances, holders or transfer history |
| L1 | Cardano | RESEARCH_ONLY | No Cardano indexer |
| L1 | TON | PARTIALLY_SUPPORTED | Masterchain sequence + exact raw-format account balance; no jetton supply or transaction history |
| L1 | NEAR | RESEARCH_ONLY | No NEAR adapter |
| L1 | XRP Ledger | RESEARCH_ONLY | No XRPL adapter |
| L1 | Stellar | RESEARCH_ONLY | No Horizon/Soroban adapter |
| L1 | Internet Computer | RESEARCH_ONLY | No ICP adapter |
| L2 | Base | PARTIALLY_SUPPORTED | Address-driven DEX pairs plus chain-ID-checked public RPC for code, block height and ERC-20 supply; no full indexer |
| L2 | Arbitrum One | PARTIALLY_SUPPORTED | Address-driven DEX pairs plus chain-ID-checked public RPC for code, block height and ERC-20 supply; no full indexer |
| L2 | OP Mainnet | PARTIALLY_SUPPORTED | Address-driven DEX pairs plus chain-ID-checked public RPC for code, block height and ERC-20 supply; no full indexer |
| L2 | Polygon PoS | PARTIALLY_SUPPORTED | Address-driven DEX pairs plus chain-ID-checked public RPC for code, block height and ERC-20 supply; no full indexer |
| L2 | Starknet | RESEARCH_ONLY | No Cairo/Starknet adapter |
| L2 | Linea | PARTIALLY_SUPPORTED | Address-driven DEX pair data only |
| L2 | Scroll | PARTIALLY_SUPPORTED | Address-driven DEX pair data only |
| L2 | Mantle | PARTIALLY_SUPPORTED | Address-driven DEX pair data only |
| L2 | Celo | PARTIALLY_SUPPORTED | Address-driven DEX pair data only |
| L2 | SKALE | RESEARCH_ONLY | No verified general adapter |
| L2 | Stacks | RESEARCH_ONLY | No Stacks adapter |
| Interop | Polkadot | RESEARCH_ONLY | No Substrate adapter |
| Interop | Cosmos Hub | RESEARCH_ONLY | Per-chain adapters required |
| Interop | Noble | RESEARCH_ONLY | No Noble adapter |
| Privacy/legacy | Monero | RESEARCH_ONLY | Privacy limits public attribution |
| Privacy/legacy | Zcash | RESEARCH_ONLY | Shielded activity not generally attributable |
| Privacy/legacy | Ethereum Classic | PARTIALLY_SUPPORTED | Address-driven DEX pair data only |
| Privacy/legacy | Bitcoin Cash | RESEARCH_ONLY | No BCH UTXO adapter |
| Privacy/legacy | Dogecoin | RESEARCH_ONLY | No Dogecoin adapter |
| Privacy/legacy | Tezos | RESEARCH_ONLY | No TzKT adapter |
| Privacy/legacy | Nano | RESEARCH_ONLY | No Nano adapter |
| Privacy/legacy | Hedera | RESEARCH_ONLY | No Mirror Node adapter |

**Meaning:** PARTIALLY_SUPPORTED means the existing DEX Screener adapter can query a supplied exact network slug and token address and return pair-level metrics where the provider returns them. It does not mean a full network integration, verified token discovery, RPC coverage or on-chain activity coverage. RESEARCH_ONLY means no chain-specific adapter is implemented in this repository. None is labelled SUPPORTED in this initial registry.

## Provider / endpoint matrix

| Provider | Category | Access observed in code | Data currently used | Commercial-use position |
|---|---|---|---|---|
| PublicNode JSON-RPC | On-chain / EVM | Public endpoints in adapter for seven priority EVM networks; no key in current code | Chain ID, latest block, contract bytecode length, ERC-20 total supply where supported | Public endpoint quotas, terms and commercial-use position require verification; do not treat as guaranteed production SLA |
| DEX Screener | DEX | Public no-key endpoints in adapter | Pair lookup by exact chain slug + token address; liquidity, 24h volume, buys/sells, price when returned | Terms and redistribution rights require review before production reliance |
| Sourcify | Contract identity | Public no-key endpoint in adapter | EVM verified-contract registry lookup | Terms / attribution review required |
| DefiLlama Stablecoins | On-chain context | Public no-key endpoint in adapter | Aggregate stablecoin supply context only; explicitly not payment activity | Terms and commercial-use review required |
| Binance Spot | CEX | Public no-key market endpoints | Exact-symbol ticker and order book for one venue | Terms review required; not default market source |\n| Kraken Spot | CEX | Public no-key Ticker and Depth endpoints | Exact-pair 24h base volume, best bid/ask, spread and top-level quote notional | Terms and commercial-use review required; no redistribution approval assumed |\n| Coinbase Exchange | CEX | Public no-key product stats and level-1 book endpoints | Exact-product 24h base volume, best bid/ask, spread and top-level quote notional | Terms and commercial-use review required; no redistribution approval assumed |
| GeckoTerminal | DEX | Not integrated | Candidate provider for further evaluation | Do not assume unrestricted commercial API |
| CoinGecko | Asset identity / market | Demo API free, 100 calls/min and 10,000 calls/month | Candidate for asset identity and market context; not integrated | Current official licensing FAQ says free Demo/keyless access does not include commercial rights; exclude from $0 commercial dependency unless license changes |
| RootData | Project / people | Not integrated | Candidate; access and licensing unclear for this budget | Do not scrape or bypass |
| GitHub public API | Development | Not integrated as chain market source | Candidate for public repository activity | Respect API limits and terms |
| Public RPC / explorers | On-chain | No generic adapter | Chain-specific research targets only | Endpoint-specific rate and commercial review required |
| Other CEX public APIs | CEX | Not integrated | Provider candidates, one venue at a time | Terms review per exchange |

No provider is declared approved for unrestricted commercial use or redistribution merely because an endpoint is public. DEX Screener's API terms allow commercial use subject to limits but restrict reselling/redistributing API data and direct competing products. DefiLlama's general site terms grant personal/non-commercial use by default and restrict republishing/competitive use; keep it out of commercial production pending an applicable API-specific permission. CoinGecko's current FAQ states the free Demo/keyless plan does not include commercial rights. GeckoTerminal's free public beta has rate-limit inconsistency between docs (~10/min) and a newer support page (30/min); implement conservative throttling only after a live integration and confirm current terms. Binance publishes separate free market-data terms; use only as venue-specific CEX data and review those terms. Sourcify's API v2 docs exist and v1 is disabled; API data licensing still needs review. No paid API or data source is approved for the $0 commercial product until the precise terms are reviewed.

## Current data model

The SQLite schema adds `chains`, `data_providers`, `provider_endpoints`, `provider_quotas`, `market_observations` and `onchain_observations`. Metrics are text-preserved values with explicit units, period, provider, source URL, retrieval time, freshness, verification and methodology. Missing values remain NULL; they are never converted to zero. Conflicting provider observations are retained as separate rows.

Existing DEX observations remain pair-level and are not summed across pools or chains. CEX data is exchange-specific. Aggregate stablecoin supply remains context only.

## Qualification and commercial safeguards

- Binance is one optional CEX source, not a market-wide proxy.
- A DEX-only token can enter research without a Binance listing, but DEX data alone does not satisfy issuer identity, company legitimacy, capacity-to-pay or buyer-intent requirements.
- Token identity is network ID + contract/mint/asset identifier, never ticker alone.
- TVL is not executable order-book liquidity.
- Stablecoin supply/transfers do not prove merchant payment revenue, active card users or payment adoption.
- Unsupported metrics are NULL/UNAVAILABLE; no fabricated zero.
- Provider disagreement is retained and flagged, not silently reconciled.
- Competitors, internal hiring, venue partner programs and provider activity remain excluded from paid-buyer classifications under existing rules.
- A company can hold separate HFT/market-making and payment opportunities without duplicating its company identity.
- No paid APIs, paid enrichment, purchased contacts, account scraping, wallet signing, trading or transaction execution.

## Test / acceptance report

Initial implementation acceptance for this increment:
- Registry includes all 37 named network targets from the memo.
- Unique canonical IDs; ticker symbols are not lookup identifiers.
- Each network has explicit status and limitations.
- Ethereum, Solana, BNB Chain, Avalanche, Base, Arbitrum, Optimism, Polygon, Linea, Scroll, Mantle, Celo and ETC are explicitly PARTIALLY_SUPPORTED only for address-driven DEX pair observations.
- Remaining networks are RESEARCH_ONLY.
- No network is overstated as fully SUPPORTED.
- Unit tests cover registry completeness, status integrity, network-ID identity and partial-vs-full boundaries.

Not yet accepted:
- Live response evidence for one real token on every network marked SUPPORTED (none marked SUPPORTED).
- Generic chain-specific on-chain adapters, full DEX token discovery, multi-CEX live market corroboration, 7/30-day historical DEX metrics, decision-maker integration, and independent commercial-use approval.
- A $0 free endpoint being technically accessible does not prove its commercial rights.

## Next engineering increments

1. Add provider policy/terms metadata and live endpoint health probes with cache, bounded rate limits and quota telemetry.
2. Add an explicit multi-provider observation normalizer and conflict detector.
3. Add chain-specific on-chain adapters in priority order only after source terms and live response tests.
4. Expand DEX history, add comparable CEX normalization across Binance/Kraken/Coinbase, and validate pair/quote asset identity before comparing values.
5. Add evidence-gated links to qualification; preserve existing hard gates and human review.


### Independent CEX adapters (incremental implementation)

The research layer now contains three separate read-only CEX adapters:
- Binance Spot: exact uppercase symbol, rolling 24-hour ticker and configurable order-book depth.
- Kraken Spot: exact caller-supplied pair, rolling 24-hour base volume and public depth snapshot.
- Coinbase Exchange: exact caller-supplied product ID, 24-hour base volume and level-1 book snapshot.

Kraken and Coinbase are exposed through the priority-chain research facade as separate provider calls. These adapters intentionally do not guess which exchange pair belongs to a project token. Their outputs are not yet persisted as normalized MarketObservation rows or automatically reconciled across exchanges; quote currency, product identity, timestamps and measurement windows must be normalized before cross-venue comparisons. Public endpoint availability does not settle commercial-use or redistribution rights. All three sources remain subject to terms review, and no paid API has been added.


### Normalized CEX observation ledger

Kraken and Coinbase snapshots can now be converted through `research/cex_observations.py` into the shared `MarketObservation` contract and are exposed through the priority-chain research facade. The caller must supply the exact exchange product/pair, base asset identity and quote currency; the adapter never infers these from a ticker. The normalized metrics include last price, rolling 24-hour base volume, best bid/ask, midpoint, spread in basis points and top-level bid/ask quote notional. Source URLs, provider IDs, retrieval time, units and the rolling 24-hour period are retained. Missing values are omitted, never filled with zero.

CEX rows use `exchange:<venue>` as the network namespace and the exchange as venue ID. Different exchanges remain separate observations; they are not falsely treated as conflicting observations of the same order book. The records remain `UNVERIFIED` until the exact product/base/quote mapping and provider response are independently checked. This is a normalized evidence layer, not yet a historical time-series store or automated cross-venue arbitrage/price comparison.


Cross-venue CEX comparisons use `compare_cross_venue_observations`, which groups only identical asset identifiers, metrics, units and measurement periods while deliberately excluding venue/network namespace. It flags configurable differences (default 1%) and preserves all venue-specific source rows. This detects inconsistent snapshots; it does not imply arbitrage opportunity or executable profitability. Different quote currencies or measurement windows are not comparable and remain separate.


CEX observation persistence compatibility: normalized exchange snapshots require the caller to supply the exact underlying chain/network ID as well as the exchange venue, asset identifier and quote currency. This matches the `market_observations.network_id -> chains.network_id` foreign key; exchange names belong in `venue_id`, not in a fabricated blockchain namespace. The caller must only persist observations against a network already present in the Chain Registry. A CEX listing alone does not prove the asset's canonical chain contract; token identity verification remains a separate prerequisite.


### Persistent normalized market evidence

`SQLiteRepository.save_market_observations` persists normalized `MarketObservation` rows to the existing `market_observations` table. The network and provider must already be registered; invalid foreign keys fail closed. The method validates credential-free HTTPS provenance, timezone-aware retrieval timestamps, finite values, and derives `FRESH` / `STALE` using a configurable freshness window (15 minutes by default). Old observations are retained and marked stale rather than dropped. `list_market_observations` supports exact network, asset and metric filters with a bounded result limit.

This storage path is append-only and deliberately has no qualification side effects. Rows remain `UNVERIFIED` unless a separate review process changes their evidence status; persistence is not commercial qualification. Provider registration and commercial-use assessment remain prerequisites, and a missing provider/network is rejected by the database foreign keys.
