# BD Master multi-chain research architecture

**Initial scope:** Ethereum, Solana, BNB Smart Chain, Base, Arbitrum One, Polygon PoS, TRON, Avalanche C-Chain, TON, Sui, Aptos, OP Mainnet and Hyperliquid.

**Operating boundary:** $0 paid enrichment budget; read-only public endpoints; manual/operator-invoked collection; no wallet signing, trading, payments or autonomous outreach.

## Component architecture

```mermaid
flowchart TD
    A[Operator / Research Workflow] --> B[Chain Registry]
    A --> C[Provider Registry and Policy Gate]
    B --> D[Network-specific Adapters]
    C --> D
    D --> E[On-chain RPC / REST]
    D --> F[DEX Market Data]
    D --> G[CEX Market Data]
    D --> H[Native Perpetual Market Data]
    E --> I[Provider-neutral Observation Contract]
    F --> I
    G --> I
    H --> I
    I --> J[Validation: identity, units, timestamps, freshness]
    J --> K[Observation Store]
    K --> L[Evidence and Conflict Review]
    L --> M[Qualification Engine]
    M --> N[CRM-ready Review Queue]
    M --> O[Excluded / Review-required Evidence]
```

## Data boundaries

- **On-chain observations** describe network state, contract metadata, token supply, account state and supported protocol activity. They are not exchange liquidity metrics.
- **DEX observations** describe exact-address pool/pair snapshots from a specific DEX venue. Pool liquidity is not automatically executable depth, and values from pools must not be summed without quote normalization and deduplication.
- **CEX observations** describe a named exchange and exact product/pair. Each venue remains a separate observation; cross-venue spot-price dispersion is only computed for comparable quote units and bounded timestamps.
- **Hyperliquid perpetual observations** use its native market-data endpoint. Perpetual market metrics are not inferred from DEX spot pools.
- **Discovery signals** (profiles, boosts, ticker matches, pool creation) are candidate identifiers only. They do not prove token ownership, company identity, buyer intent or ability to pay.

## Canonical observation flow

Every persisted market observation carries a network ID, exact asset identifier, venue, metric, value and unit, measurement period, provider, source URL, retrieval timestamp, verification state and methodology. Missing values remain unavailable; they are never fabricated as zero. Provider conflicts retain all source observations and are surfaced for review.

## Current implementation limits

The integration matrix in [multichain-provider-integration-matrix.md](multichain-provider-integration-matrix.md) is authoritative for per-network coverage and source limitations. The initial 13 networks are marked **PARTIALLY_SUPPORTED**, not fully supported. Full transaction indexing, holders, complete token discovery, issuer attribution, 7/30-day historical series, and verified commercial-use permission are not implied by this architecture.

## Security and operating controls

- No private keys, seed phrases, signing credentials or transaction submission.
- No paid APIs, lead databases or paid enrichment.
- Public provider terms, quotas, attribution and retention are reviewed before production reliance; unknown terms remain `REVIEW_REQUIRED`.
- Collection is bounded and explicitly invoked. No background schedule is introduced by the research adapters.
- Qualification and CRM export remain separate from data collection; discovery data alone cannot authorize outreach or trading.
