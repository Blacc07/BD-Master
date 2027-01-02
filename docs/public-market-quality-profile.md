# Public market-quality history

BD Master builds a descriptive rolling 30-day market profile for an exact network and asset identifier. It is intended to show source-attributed market observations to a human reviewer, not to infer procurement, score a buyer, or qualify a project.

## Reported measurements

The profile preserves observations separately by venue, metric, unit, source URL, and provider. For each group it reports sample count, observed coverage, first and last observation times, latest/minimum/maximum/median values, and first-to-last change when calculable. Volume, liquidity/TVL, depth and spread metrics also include a descriptive coefficient of variation when at least two valid samples are available. No consistency threshold or buyer score is applied.

Each observation retains its retrieval timestamp, source URL, verification and freshness statuses, measurement window, and methodology. Historical observations remain visible with their freshness status; stale does not mean the value is current.

## CEX order-book snapshots

Public spot order-book snapshots calculate spread and bid-side, ask-side, and two-sided quote notional within 50, 100, and 200 basis points of the mid-price. The measurement is an instantaneous snapshot, not a 24-hour statistic.

Where a candidate is associated with a CEX pair by ticker symbol only, the report explicitly marks the mapping `SYMBOL_ONLY_UNVERIFIED`. Such a snapshot is context for review, not verified issuer-owned trading activity, and must not be represented as a verified project metric. If a caller explicitly supplies a quote-currency trade notional, the order-book reader estimates buy/sell VWAP slippage versus mid-price from visible levels only; it does not extrapolate beyond available depth. Without that notional, slippage remains `UNKNOWN`.

## DEX and CEX measurements stay separate

DEX pool liquidity/TVL is not executable CEX order-book depth. Venue-specific values are never added together or presented as one combined liquidity figure. Exact-address DEX observations are retained against their network and token address.

## Missing data and interpretation

Wrong-identity rows, invalid timestamps, observations outside the 30-day window, unavailable metrics, missing values, and invalid provenance are excluded and counted by reason. Missing observations remain unknown, never zero. A profile with no usable observations does not establish that a market is illiquid or that a project has no market activity.

The profile has `qualification_effect=NONE` and `outreach_authorized=false`. Market weakness may be a research reason to investigate service fit; it is not evidence of a current RFQ, provider search, or purchase intent.

Implementation: `bd_master.research.market_quality_profile.build_market_quality_profile`; public CEX snapshots are collected by `PublicTokenDiscovery`; exact-address DEX observations use `DexScreenerMarketDataProvider`.
