# Crypto Payments metric claim research

The `research payment-metric-claims-fetch` command fetches one explicitly
supplied company, product, or institutional page on the company's recorded
official HTTPS domain. It extracts only explicit numeric claims that occur
close to payment-related language, including:

- Currency-denominated payment value claims (USD, EUR, GBP; common written
  scale suffixes are normalized without FX conversion).
- Explicit counts of merchants, businesses, transactions, payments, countries,
  or markets when directly associated with payment context.

Example:

    python -m bd_master research COMPANY_ID payment-metric-claims-fetch --url https://example.com/payments --purpose product
    python -m bd_master research COMPANY_ID payment-metric-claims
     
Every candidate retains the exact source URL, retrieval timestamp, raw numeric
phrase, normalized numeric value, unit/currency, and sentence-bounded excerpt.
The extractor requires payment context in the same sentence as the number and
conservatively excludes nearby fundraising, valuation, investment, revenue,
runway, profit, and market-cap figures. If a reporting period is explicitly
stated (for example, `Q1 2026`, `FY2025`, or `per month`), its exact text is
retained; otherwise the period is recorded as `NOT_STATED` rather than inferred.
Candidates are stored separately, idempotently, and with audit events. They
remain `UNREVIEWED` and `qualification_usable=false`. External article matching
requires the same claim type, normalized amount, unit, and exact reporting-period
status/text. If both periods are unstated, the amount match is explicitly marked
`AMOUNT_MATCH_PERIOD_UNRESOLVED`; it is not represented as a full corroboration.
Persisted first-party links are revalidated against the stored claim JSON.

## Important limitations

- These are claims published by the company, not independent verification.
- A figure may be cumulative, historical, projected, third-party, or unrelated
  to current operating activity. Explicit period text is a source claim, not
  independent confirmation that the period or scope is accurate.
- Conservative sentence and financial-context filters can omit ambiguous
  figures; an analyst should inspect the source page rather than weakening the
  extraction rules.
- The extractor does not infer reporting periods, annualize amounts, convert
  currencies, or infer a current run-rate.
- It does not treat wallet transfers, stablecoin supply, TVL, fundraising, or
  general revenue as merchant payment volume.
- No claim is inserted into the qualification evidence table or commercial
  metrics. Human review and independent corroboration remain required.

The purpose is to make potentially useful quantitative claims easy to inspect
without laundering marketing copy into verified commercial metrics.


## Explicit analyst review and metric promotion

A claim remains unreviewed until a named analyst makes a one-time decision.
To approve an eligible, explicitly period-labelled claim as a reviewed metric:

    python -m bd_master metric review-payment-claim COMPANY_ID CLAIM_ID --decision APPROVE_AS_METRIC --reviewer analyst-id --name payment_activity --value 78 --evidence-claim crypto_payment_product_or_infrastructure --observed-at 2026-12-23T10:00:00+00:00 --method "Reviewer-authored explanation of the scoring rubric" --evidence-confidence 0.85 --notes "Source and period checked"

The analyst supplies the 0–100 metric score, evidence confidence, observation
timestamp and calculation method; the system never derives a commercial score
from a raw amount. Approval is restricted to payment_activity,
crypto_payment_fit, or an eligible merchant/business/country/market count
for expansion_and_adoption. Expansion/adoption requires a count claim and
the business_customer_or_merchant_focus evidence type. All approvals require
an explicit reporting period and a reviewer timestamp within the current
90-day evidence window.

The approval transaction atomically creates pipeline-scoped reviewed evidence,
a reviewed commercial metric, an immutable review record and an audit event.
A rejection creates only the immutable review/audit record. A claim can receive
only one review decision; corrections require a new source observation rather
than rewriting history. The original extracted claim remains unchanged and
retains its original UNREVIEWED candidate status; payment-metric-claims
shows the separate review decision.

This is an explicit analyst-controlled approval path, not automatic promotion.
Scheduled qualification continues to consume only reviewed evidence and
metrics created by this process or the existing reviewed-metric workflow.
