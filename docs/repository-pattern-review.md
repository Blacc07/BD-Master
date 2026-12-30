# External repository pattern review

This review records implementation patterns inspected for BD Master. It is not a claim that the projects are identical products. Two are general-purpose B2B lead engines; the crypto-native projects primarily discover tokens, pools and listing events rather than qualified business buyers.

## Repositories inspected

| Repository | Relevant patterns | License / reuse decision |
|---|---|---|
| [ProspectFinder](https://github.com/Duo-machina/ProspectFinder) | Problem-first discovery, buying-trigger extraction, explainable multi-factor lead scoring, company/contact separation and review queue | Apache-2.0 identified in repository. Use architectural patterns; no wholesale port. |
| [Meme-Coin-Radar](https://github.com/DelaneKay/Meme-Coin-Radar) | Multi-chain token/pair discovery, short-window momentum signals, liquidity/age/security dimensions, exchange-announcement sentinel, cooldowns and rate-limited polling | README advertises MIT, but no license file was present in the inspected repository tree. Do not copy source code; use high-level ideas only. |
| [GeckoTerminal DEX Scanner](https://github.com/logiover/geckoterminal-dex-scanner) | New/trending pool discovery across chains, structured pool/token observations, price/volume/liquidity fields | MIT license identified. The BD Master GeckoTerminal adapter already implements bounded new/trending pool reads; no source-code port required. |
| [OpenOutFind](https://github.com/eracle/OpenOutFind) | Stateful/resumable prospecting cycles, explicit ICP description, qualification verdicts with reasons, bounded export and human-readable deal lifecycle | Apache-2.0 identified in LICENCE.md. Use the lifecycle and explainability patterns, not its licensed-data enrichment dependency. |
| [Lead Gen Factory](https://github.com/Catafal/lead-gen-factory) | Multi-stage search/crawl/extract/score pipeline, cross-run deduplication, parallel extraction, checkpoint/resume, provider-credit tracking and structured CSV output | CC BY-NC 4.0. Non-commercial restriction means no source code or derivative implementation is imported into BD Master. Its ideas are independently implemented only where they are generic engineering practices. |

## What is being adapted in BD Master

### Crypto discovery

- DEX Screener latest token profiles and boosts remain one candidate source.
- GeckoTerminal new-pool and trending-pool observations are now optionally merged into the same research batch.
- Candidate identity is deduplicated by exact network plus asset identifier (EVM addresses case-folded; non-EVM identifiers remain case-sensitive).
- A token discovered by both sources is prioritised within the bounded market-research batch.
- GeckoTerminal pool observations and their source URLs/timestamps are retained separately; liquidity/volume are not summed across pools.
- Hyperliquid remains on its native perpetual-market adapter; it is not incorrectly queried as a GeckoTerminal pool network.

### Qualification and delivery

- Buying signals remain separate from token-discovery signals.
- A new pool, boost, trending rank, or exchange listing does not prove issuer identity, customer intent, commercial capacity, or willingness to buy.
- The existing evidence review and hard eligibility gates remain authoritative.
- The existing owner-facing dossier, CSV and JSONL submission exports remain the delivery boundary; no outreach action is added.

## Current implementation entry point

Use:

```bash
bd-master multichain research \
  --network-ids eip155:1 solana eip155:56 eip155:8453 eip155:42161 \
  --include-geckoterminal --gecko-max-networks 3 \
  --max-candidates 20
```

GeckoTerminal is deliberately capped at three networks per invocation (and its public request spacing is enforced by the adapter). Repeat bounded runs for the remaining selected networks. The other requested priority networks continue to use the DEX Screener route where supported; Hyperliquid uses its native data route.

## Non-goals

- No copying of a competitor's entire application or proprietary scoring weights.
- No paid data providers, enrichment APIs or contact databases.
- No proxy rotation, CAPTCHA bypass, login-wall scraping or evasion.
- No automatic cold outreach.
- No qualification based solely on token momentum, pool age, volume, liquidity, boosts or exchange announcements.

The intent is to transfer proven engineering patterns while preserving BD Master's chain-aware evidence model, commercial-use checks, $0 enrichment budget and reviewer controls.
