# Persisted crypto-payment activity assessments

Use `bd-master research COMPANY_ID payments-fetch --url URL --purpose product`
to fetch one explicitly supplied page on the company's recorded official HTTPS
domain, extract explicit business crypto-payment language, and persist the
assessment. Allowed purposes are `company`, `product`, `institutional`,
`team`, and `leadership`.

Use `bd-master research COMPANY_ID payment-assessments` to list stored results.

The extractor separates payment processing, merchant acceptance, merchant
settlement, business payouts, and payment API infrastructure from consumer
wallet/exchange-only language. Each finding retains its exact excerpt and
source provenance. Records are idempotent and audited.

**Qualification boundary:** assessments are stored in
`crypto_payment_assessments`, not the qualification `evidence` table. They
remain `UNREVIEWED` and `qualification_usable=false`. Language alone does
not prove a live product, merchant use, payment volume, revenue, or commercial
capacity. No hard gates, scores, or internal submissions are changed.
