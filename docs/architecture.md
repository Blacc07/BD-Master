# Architecture and operating rules

## Pipeline boundaries

Market Making & HFT and Crypto Payment Infrastructure are separate qualification contexts. A company may have opportunities in both; company identity is shared, opportunity status and evidence are pipeline-specific.

## Evidence contract

Every evidence record must carry a source name, HTTP(S) URL, claim label, excerpt, observation timestamp, and confidence. Confidence is a transparent assessment, not a substitute for source quality. Evidence should be first-party where possible and corroborated for consequential claims.

## Qualification lifecycle

1. Discover a candidate through an adapter.
2. Normalize company identity and conservatively detect duplicates.
3. Attach source-attributed evidence.
4. Apply hard exclusions and mandatory evidence gates.
5. Calculate an explainable score separately.
6. Persist decision reasons and an audit event.
7. Export records for review.

A high score cannot override missing gates or hard exclusions. Contact records require a publicly accessible source URL and explicit name/role; do not infer likely email formats.

## Status meanings

- QUALIFIED: configured mandatory claims present and no exclusion claim.
- REVIEW_REQUIRED: required claims missing or ambiguous.
- REJECTED: an evidenced hard exclusion applies.
- MONITOR: retained for future signal review, not currently qualified.
- DUPLICATE: linked to an existing canonical company.

## Adapter policy

Adapters are not enabled merely by implementing the interface. Each needs documented source terms, robots/access policy where relevant, rate limits, error handling, and tests. No paywalled or paid enrichment service is part of the zero-cost baseline.

## Roadmap

1. Domain model, gates, scoring, dedupe, schema, CSV, tests, CI.
2. Persistence/repository services and audit event writes.
3. Source-specific discovery adapters with compliance notes.
4. Review queue and dashboard.
5. Scheduling, monitoring, backups, and operational runbook.


## Pipeline-scoped evidence and qualification

Evidence rows are associated with a pipeline. The qualification service reads only evidence explicitly assigned to the opportunity's pipeline; generic legacy evidence is preserved but excluded from hard-gate evaluation. The CLI accepts source name, URL, claim label, exact excerpt, reviewer confidence and actor. Qualification persists the resulting status, score and reasons and appends an audit event. Scores are informational only and do not override hard-gate results.
