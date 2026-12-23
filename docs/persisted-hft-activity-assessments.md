# Persisted HFT activity assessments

Use `bd-master research COMPANY_ID hft-fetch --url URL --purpose institutional`
to fetch one explicitly supplied page on the company's recorded official HTTPS
domain, extract explicit market-making/HFT language, and persist the resulting
assessment. Allowed purposes are `company`, `product`, `institutional`,
`team`, and `leadership`.

Use `bd-master research COMPANY_ID hft-assessments` to list stored results.

Each assessment stores its source URL, page title, retrieval timestamp, exact
candidate excerpts, category, and warnings. Writes are idempotent for the same
company/source/retrieval timestamp and produce an audit event.

**Qualification boundary:** these records live in a separate
`hft_activity_assessments` table, not the qualification `evidence` table.
They remain `UNREVIEWED`, have `qualification_usable=false`, and do not
change commercial scores, hard gates, or internal submissions. Direct keyword
matches are not proof of live operations, trading volume, mandate, clients, or
ability to pay. No outreach is performed.
