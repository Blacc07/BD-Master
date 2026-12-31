# BD Master production acceptance

## Product boundary

BD Master is a zero-cost, read-only B2B lead-generation and research system for:
- HFT and market making.
- CEX/DEX liquidity management.
- Crypto and stablecoin payment integration.

It discovers crypto/Web3/fintech projects, resolves the operating company and product identity, investigates observable market and platform activity, identifies evidence-backed service-fit hypotheses, and produces reviewable prospects.

**External buyer intent is not a release requirement.** Procurement announcements, RFPs, vendor selection and public requests for an outside provider are not qualification gates. Do not fabricate need or lower evidence standards to increase lead counts.

Outreach, trading, custody and payment execution remain disabled.

## Acceptance gates

### 1. Code and security

- All unit, integration, regression and security tests pass on the exact proposed release commit.
- CI dependency, workflow, secret-handling and infrastructure checks pass.
- No known critical/high unresolved vulnerability is accepted without an explicit owner decision.
- No test is skipped or weakened to make the release green.
- Database migrations, backup/restore, evidence provenance and reviewer authorization tests pass.

### 2. Discovery and provider behaviour

- Configured free discovery sources are available or reported accurately as unavailable/empty.
- Source outages, challenge pages, malformed responses and rate limits are not converted into fabricated zero-activity results.
- Exact chain, contract, pool, venue and company identity are preserved.
- No paid API, paid tier, paid hosting or paid enrichment dependency is introduced.
- Commercial-use terms for each enabled source are reviewed separately from technical smoke success.
- Token and pool metrics remain scoped to the exact source object; pool data is not presented as project-wide turnover.

### 3. Activity-based service-fit qualification

The isolated shadow trial must include real, source-attributed records and realistic negative controls for all four opportunity types:

| Opportunity type | Positive evidence to validate | Required negative controls |
|---|---|---|
| HFT | Explicit first-party HFT/low-latency activity plus the existing independent company-account and trading-activity corroboration | Generic exchange activity, token launch, hiring-only and unverified ticker matches |
| Market making | First-party market-making/liquidity activity and separately measured market-quality conditions | Provider-seeking language, generic volume, stale metrics and provider/competitor activity |
| CEX/DEX liquidity management | Explicit CEX/DEX liquidity-management activity or exact venue/pool observations that support a reviewable market-gap hypothesis | Activity wording without weakness evidence, unrelated pools, unverified token-company attribution |
| Crypto payment integration | Operating payment/checkout platform, merchant/B2B context and reviewed crypto-support status | Existing crypto-payment providers, consumer-only wallets, provider-seeking language and unsupported absence claims |

Each positive candidate must retain:
- Verified company identity and official domain.
- Service/opportunity classification.
- Exact source URLs, excerpts, observation times and provenance.
- Chain/contract/pool/venue identity where relevant.
- Measured metrics, units, methodology and limitations.
- Freshness, independent corroboration and contradictory evidence.
- A clear distinction between observed fact and inferred service-fit hypothesis.
- Human review outcome.

For payment integration, "crypto support not observed in the pages reviewed" is a bounded research observation, not proof that support is absent. A human must inspect the relevant product/payment documentation before accepting the gap.

The shadow trial passes only when the system consistently identifies relevant activity, preserves evidence and rejects the negative controls. A company does not need to publish procurement intent.

### 4. Stateful operation and recovery

If persistent production state is retained:
1. The first controlled daily-discovery run must bootstrap encrypted state and publish the expected protected outputs.
2. A second controlled run must restore, update and republish state without losing prior reviewed evidence.
3. The restore drill must succeed on an isolated target and reject a wrong encryption key.
4. An independent encrypted offline backup must restore to a fresh target.
5. The operator must reconcile run IDs, database state, evidence counts and exports after each drill.

### 5. Safe operating mode

- Human review remains required for promotion and qualification.
- No outreach, campaign, messaging, trading, custody or payment execution occurs.
- No automatic contact is made with people discovered in public sources.
- Reports and artifacts containing prospect data are access-controlled and encrypted where persisted.
- Failure, unavailable data and partial coverage are visible in reports.

### 6. Final release

Production readiness requires:
- All applicable gates above passed on the exact release commit.
- A documented owner review of source terms, operational risks and remaining limitations.
- Owner approval to release.

A green unit-test suite alone is not production acceptance. Do not claim production-ready until the live smoke, state/recovery drills and activity-based shadow trial are evidenced.
