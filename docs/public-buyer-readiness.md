# Public buyer-readiness evidence profile

BD Master records seven public readiness dimensions independently. This profile is an evidence inventory for human review; it is not a buyer score, purchase-intent score, probability, or qualification decision.

## Dimensions

- `investors_raise`: publicly stated investors, backing, or fundraising.
- `tokenomics`: token allocation, supply, vesting, and distribution information.
- `fdv`: fully diluted valuation information.
- `compliance_team`: public compliance, regulatory, legal, security, and team information.
- `market_maker_readiness`: explicit market-maker or liquidity-provider references.
- `budget`: explicit budget or allocation statements.
- `community_usage`: public user, transaction, or community activity statements.

## Evidence states

Each dimension is returned as:

- `OBSERVED_UNREVIEWED`: matching public text was captured, with its excerpt, source URL, publication date when available, retrieval timestamp, and review status.
- `UNKNOWN`: no matching evidence was captured in the inspected pages. This does not mean the project lacks funding, budget, team, compliance, usage, or readiness.

The extractor does not assign an overall score, weights, or cutoff. It does not convert missing information into zero and does not change qualification. All evidence has `qualification_effect=NONE`.

## Integration and limits

The profile is built from the bounded official first-party pages inspected by token-project prospect research. It is intended to help a reviewer see which readiness facts are documented and which remain unknown. Public statements are not independently verified merely because they appear on an official page; review is still required.

Implementation: `bd_master.research.buyer_readiness.assess_buyer_readiness`.
