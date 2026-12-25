# BD-Master release gates

## Development rule: foundation before sophistication

The release objective is a dependable end-to-end BD workflow. Until Gate 3 is passed, feature development is frozen except for changes needed to complete, secure, test, or repair the foundation. Do not add new research graphs, advanced publisher logic, new scoring dimensions, or enrichment features merely because they are technically interesting.

No deployment, scheduled discovery, automated outreach, trading, payments, fund movement, or external submission is authorized by this plan. Keep these capabilities disabled unless separately approved.

## Gate 1 — Functional completion

**Objective:** a reproducible end-to-end workflow from discovery through internal BD output, with no manual data fabrication or hidden handoffs.

Acceptance checklist:

- [ ] Both supported pipelines can discover candidates using configured source adapters.
- [ ] Candidate identity is resolved to an official company/domain using attributable first-party evidence; ambiguous identities remain unresolved.
- [ ] Enrichment adapters produce typed, validated results with source URLs, observation times, and explicit unavailable/unknown states.
- [ ] Security and eligibility checks run where applicable; missing or unavailable checks never silently pass.
- [ ] Research findings, reviewed evidence, commercial metrics, and decisions remain separate records with explicit provenance.
- [ ] The qualification engine consumes only inputs allowed by its review and provenance policy.
- [ ] Service matching recommends only the four confirmed services and only when all required evidence/metric gates pass.
- [ ] Decision-maker discovery returns only attributable public information; unknown contacts remain unknown.
- [ ] A single documented command can execute the intended workflow and produce a complete, machine-readable cycle report.
- [ ] Persistence is idempotent; dry-run makes no writes; explicit persistence produces auditable writes.
- [ ] End-to-end tests cover both pipelines, positive/negative/incomplete candidates, and the no-submission safety boundary.

**Gate 1 exit evidence:** a clean test run plus an end-to-end acceptance report showing each stage's input/output counts, skipped stages, errors, decisions, and persistence behavior. CI passing alone is insufficient.

## Gate 2 — Reliability and validation

**Objective:** demonstrate predictable behavior under ordinary failures and realistic data.

Acceptance checklist:

- [ ] Unit, integration, and end-to-end tests pass on a clean supported Python environment.
- [ ] Realistic, sanitized fixtures cover valid prospects, false positives, duplicates, stale sources, conflicting claims, and missing data.
- [ ] Controlled read-only source smoke tests verify adapter behavior without enabling schedules or external actions.
- [ ] HTTP adapters enforce HTTPS/domain policy, response-size limits, timeouts, redirect rules, and content-type validation.
- [ ] Retries are bounded and distinguish transient failures from permanent failures; rate limits and backoff are tested.
- [ ] Re-running a cycle does not duplicate companies, evidence, decisions, audit events, or outputs unexpectedly.
- [ ] Database migrations, integrity checks, backup creation, restore, and application-level reconciliation are tested.
- [ ] Authentication, signing, secret handling, encryption, and fail-closed behavior are tested; no secrets enter logs or repository files.
- [ ] Errors are attributable to a stage and company without leaking sensitive data; partial failures do not masquerade as success.
- [ ] Shadow-mode evaluation measures false positives, false negatives, missing-data rates, and source reliability before any live decision automation is trusted.

**Gate 2 exit evidence:** reproducible CI and integration results, source-smoke report, failure/recovery test report, and documented shadow-mode findings with unresolved risks.

## Gate 3 — Controlled production readiness

**Objective:** establish that an operator can configure, observe, recover, and safely stop the system.

Acceptance checklist:

- [ ] Production configuration is explicit, validated, environment-specific, and documented.
- [ ] Credentials are stored in an approved secret manager or protected runtime secret store with least privilege and rotation guidance.
- [ ] Logs, metrics, health checks, alerts, and run identifiers make failures and stalled cycles visible.
- [ ] Operational limits cover request volume, concurrency, per-cycle company caps, storage growth, and cost.
- [ ] Encrypted backups are stored independently with retention and access controls.
- [ ] A real off-host backup, download, decrypt, restore, and application-level reconciliation drill succeeds.
- [ ] Runbooks cover startup, safe shutdown, failed cycles, credential rotation, restore, and incident response.
- [ ] Access controls and audit retention are reviewed; automated decisions identify the authenticated software principal.
- [ ] A controlled acceptance run is reviewed and explicitly approved before production activation.
- [ ] Scheduled discovery and any external actions remain off until separately authorized.

**Gate 3 exit evidence:** signed operational acceptance checklist, successful recovery-drill record, monitoring/alert verification, and explicit owner approval.

## Current known gaps from repository documentation

These are starting points for the foundation audit, not claims that no related code exists:

1. The README states that trusted live adapters are still required to independently retrieve and normalize token/contract verification, exchange liquidity/order-book data, payment activity, funding, and buying signals.
2. The README states that qualification still requires complete provenance-checked inputs from trusted adapters; raw research observations do not automatically construct decision inputs.
3. Real-prospect shadow-mode acceptance is still outstanding.
4. A real private-bucket upload/download/restore drill and independently protected backup policy have not been demonstrated.
5. Production monitoring, alerting, runtime configuration, and operational runbooks need explicit verification.

## Work sequence

1. Audit the existing repository against Gate 1 and map every current module/adapter to an acceptance item.
2. Close the highest-priority end-to-end integration gaps; avoid unrelated feature additions.
3. Run Gate 1 acceptance tests and publish a gap/exit report.
4. Proceed to Gate 2 reliability work only after Gate 1 passes.
5. Proceed to Gate 3 operational readiness only after Gate 2 passes.
6. Keep the PR open and draft until the owner decides otherwise; do not merge or deploy automatically.
