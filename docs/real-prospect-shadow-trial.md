# Activity-based real-prospect shadow trial

## Objective

Validate that BD Master can identify companies whose observable market or product activity creates a defensible service-fit hypothesis for the owner's services.

The trial is **not** a search for companies announcing that they want to buy, outsource or procure a service. Procurement intent is neither required nor scored.

## Four opportunity types

### HFT

Positive evidence:
- First-party evidence that the company operates HFT, quantitative execution or low-latency trading activity.
- Independent company exchange-account-control evidence.
- Independent verified company trading-activity evidence.

Negative controls:
- Generic exchange or token activity.
- A ticker match without verified company attribution.
- A vacancy alone without verified operating HFT activity.
- Market-wide trading activity that cannot be attributed to the company.

HFT-specific independent corroboration remains mandatory. Do not infer HFT from token volume or an exchange listing.

### Market making

Positive evidence:
- First-party evidence of market-making or liquidity-provision activity; and/or
- Measured market conditions that support a bounded market-making or liquidity-management hypothesis.

Review market depth, spreads, slippage, pool liquidity, volume-to-liquidity relationships and liquidity fragmentation only where the source actually exposes those measurements.

Negative controls:
- A company seeking an external market maker.
- Generic 24-hour volume without depth/liquidity context.
- Stale or unrelated pool data.
- A provider/competitor selling the same service.
- A token with no verified company attribution.

### CEX/DEX liquidity management

Positive evidence:
- Explicit first-party CEX/DEX liquidity-management activity, or
- Exact chain/contract/venue observations that reveal a measurable liquidity-management issue worth human review.

Keep this opportunity distinct from HFT and market making. Explicit liquidity-management activity is not itself proof of poor liquidity. Market-quality weakness needs separate evidence.

Negative controls:
- Generic liquidity wording without company attribution.
- A market-maker onboarding or partner programme.
- Unverified token/pool relationships.
- Pool metrics incorrectly generalized to the whole project.

### Crypto payment integration

Positive evidence:
- A live operating business with merchant/B2B customers.
- First-party payment, checkout, gateway, processor, payment API, settlement or payout activity.
- Product documentation reviewed for existing crypto/stablecoin support.

A bounded page review may show that crypto support was not observed. That is a review candidate, not proof of a missing feature. Existing crypto-payment support is provider/product activity and must not be mislabeled as an integration gap.

Negative controls:
- A company merely seeking an external payment provider.
- Consumer-only wallets or retail exchanges.
- An existing crypto-payment provider with no separately evidenced integration gap.
- Generic fintech branding without an actual payment use case.
- Unsupported claims that a company lacks crypto-payment support.

## Trial procedure

1. Run discovery through the configured free feeds and supported market-data routes.
2. Resolve each project/token to its company using exact, source-backed identity evidence.
3. Research official company/product pages and the relevant market activity.
4. Capture metrics and exact source evidence without inferring missing fields.
5. Classify the service-fit hypothesis and record uncertainty.
6. Run the same positive and negative controls through qualification.
7. Have a human reviewer inspect the source pages, company attribution and rationale.
8. Reconcile the evidence, decision and export records.

## Required trial record

Every trial record must include:
- Company/project and official website.
- Opportunity type.
- Positive or negative-control designation.
- Source URL, excerpt, publisher and observation time.
- Chain, contract, pool or venue where relevant.
- Metric values, units, source and calculation method.
- Company attribution evidence.
- Freshness and independent corroboration.
- Observed fact versus hypothesis.
- Qualification outcome and exact reason.
- Reviewer decision and unresolved questions.

## Pass criteria

The trial passes only if:
- All four service types are exercised with real, source-attributed examples.
- Positive cases are classified from the correct evidence.
- Negative controls are not promoted as false positives.
- HFT independent verification remains enforced.
- CEX/DEX activity is not mistaken for a market-quality weakness.
- Payment capability gaps are not inferred from absence alone.
- All source/identity/metric provenance is retained in the exported records.
- No outreach, trading, custody or payment execution occurs.

Do not count names, tokens, news snippets or raw discovery signals as qualified company leads. Do not relax thresholds to manufacture a pass.
