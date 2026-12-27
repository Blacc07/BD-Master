# BD-Master release gates

## Current release status — 2026-12-26

**Gate 1: NOT PASSED.** PR #56 remains open, draft and unmerged on `build/first-party-verification-review`. Latest code/test head: `5af1ecd3e43ea69fdb81b243bdbc512f80109b51`; documentation changes are tracked on the same open PR.

- Last fully green code/test baseline: `f97a89174ce8be71fe9121a3d021d94fbe1bebb7` — push run `51858165059`: 725 passed; PR run `51858159970`: 721 passed. Both passed the GPG AES-256 round-trip.
- The earlier code/test head `a343b6e83e920d3871234ef0b78d64c50cc1e847` had push run `51902137858` and PR run `51902133683`; both terminated before any workflow step with `runner_id=0`, no runner name and empty step lists. The latest code/test head `4540877fde8fa1d06c37d45b9283e79ddcda2ab6` has push run `51913454299`, including retry attempt 2; both attempts failed before any step with `runner_id=0`, no runner name and an empty step list. No pytest result is available.
- Recent unverified implementation includes pipeline-scoped report-only commercial observations and SQLite isolation tests; corrected multi-provider dispatch with per-provider attribution coverage; immutable qualification exclusions/scoring maps; S3 upload version pinning and server-side SHA-256 checksum verification, source-descriptor rewind and source-mutation checks during transfer (single-request uploads capped at 5 GB); and first-party URL/JSON-LD bounds and credential filtering.
- Gate 1 still requires live commercial-provider configuration, a complete end-to-end acceptance report, and real-prospect shadow trials for both pipelines. Green historical CI does not verify the later code.
- Separate production blockers remain: administrator-selected authenticated reviewer service and independent audit destination (issue #58); protected runtime environment/secret; a real protected S3 bucket and workload identity; live upload/download/decrypt/restore and application reconciliation; live-source smoke tests; independent security review; and monitoring/runbook verification.



## Reviewer security and independent audit foundation — 2026-12-27

- Added a connection-aware first-party verification review helper and protected route-facing service. Evidence publication, immutable decision, idempotency response, and audit-outbox event share the protected transaction. Legacy repository wrapper preserves its historical audit_events behavior for compatibility.
- Disabled legacy CLI reviewer mutation commands that relied on actor strings or local GitHub CLI identity. These now fail closed until a real Entra-authenticated API is configured; read-only commands remain available.
- Added regression tests for the CLI fail-closed boundary and first-party authenticated review behavior. These new tests are committed but not yet confirmed executed.
- Exact latest code head at this update is pending CI confirmation; no green result is claimed for these commits.

## Reviewer security and independent audit foundation — 2026-12-26

- Added a stable OIDC reviewer registry with current enabled state and separate capability grants; authorization reads the registry on each protected transaction.
- Added a fixed operation-to-capability allowlist. Sensitive promotion, evidence, metric, contact, and reviewer-administration operations now require maker-checker authorization; the same stable `(iss, sub)` identity cannot approve its own action.
- Added `execute_protected_review_transaction`: it authorizes against the live registry, reserves a principal-scoped idempotency key, runs a connection-aware mutation callback, writes the immutable audit outbox event, and stores the immutable response in one SQLite transaction. Failure rolls the complete transaction back.
- Added a cross-account S3 audit sink and bounded outbox worker. It verifies the workload account with STS; requires a distinct bucket-owner account and KMS key in that audit account; writes deterministic event objects with checksums and Object Lock COMPLIANCE retention; and verifies the exact object version before acknowledging. Delivery uses bounded leases, retry backoff, and dead-lettering.
- Added a manual-only `.github/workflows/audit-outbox-delivery.yml` workflow, serialized with the production state writer. It restores encrypted state, uses GitHub OIDC for AWS workload identity, delivers events, verifies state, and persists encrypted delivery acknowledgements. It is restricted to `main`; it has no schedule.
- Added regression tests for reviewer policy, maker-checker, transaction commit/replay/conflict/rollback, cross-account sink validation, remote checksum/encryption/retention checks, delivery retries/dead-lettering, and workflow safeguards. These tests are **not yet verified as executed**.
- Latest implementation head: `5af1ecd3e43ea69fdb81b243bdbc512f80109b51`. No push workflow run was returned for this exact SHA. The latest available run, `52011464266` (run 2881, for earlier commit `4659afe09708eb5714729d6a42b1e571c39c9b7f`), failed before any job step; its retry also had an empty step list and missing log artifact. This is not evidence of a pytest failure or pass.
- Remaining production blockers: administrator bootstrap/provisioning and revocation; migration of every legacy review mutation behind the new transaction boundary; HTTP service and end-to-end authorization tests; real Entra tenant/app configuration; real cross-account AWS role, bucket, Object Lock and KMS configuration; a live audit delivery and restore drill; protected runtime environment; real-prospect shadow trials; independent security review; and operational monitoring/runbooks.

No production review mutation route or scheduled audit workflow is enabled. PR #56 remains draft and unmerged.

No production workflow, schedule, outreach, trading, payments, fund movement or external submission has been activated. Do not merge or declare production readiness based on the last green baseline.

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

## Gate 1 implementation progress — 2026-12-25

- Corrected cycle reporting so successful authenticated company-identity registrations are exposed in the cycle result and counted accurately as created company records and linked discovery signals. Dry-run and non-creation outcomes remain counted as zero.
- Added parameterized SQLite end-to-end acceptance coverage for both HFT and Crypto Payments: RSS discovery, unregistered-domain extraction, official homepage JSON-LD identity observation, authenticated automated identity registration, company creation, and source-signal linking.
- Added a combined real-SQLite acceptance test for both pipelines covering RSS discovery, exact company-name matching, first-party research, reviewed evidence/metric consumption, signed qualification decisions, and internal submissions. The test deliberately seeds reviewed commercial evidence and metrics; it validates orchestration and handoffs, not live commercial-data collection.
- The new-company path is separately tested from RSS discovery through official-site JSON-LD identity observation, authenticated company registration, and source-signal linking.
- Company-specific commercial enrichment from trusted live adapters remains **not yet demonstrated** and is still a Gate 1 blocker.
- Crypto Payments now separates product-fit evidence from payment-activity metrics: `crypto_payment_product_or_infrastructure` may support product fit, but `payment_activity` requires a separately reviewed `verified_payment_activity` claim from an external source domain. This is a provenance gate, not a live payment-data adapter; independent transaction measurement remains outstanding. These tests do not make Gate 1 pass.
- Added per-company/per-pipeline commercial-input readiness diagnostics during reviewed evaluation. The report lists missing required evidence claims and missing metric dimensions, and explicitly marks itself non-qualifying. This improves operator visibility; it does not collect new live data or make incomplete prospects eligible.
- Extended those diagnostics with per-pipeline research-candidate queue counts: first-party activity assessments, direct business-activity language candidates, and payment numeric claims awaiting approval, approved, or rejected. These counts are operational review visibility only; candidate queues are explicitly non-qualifying and do not create evidence or metrics.
- Added `research hft-verify` as a bounded operator path from an explicitly supplied official HTTPS page to the existing first-party verification review queue. It verifies exact company identity, non-negated HFT claim wording, source domain, and freshness; it persists a non-qualifying assessment and prints the explicit review command. The existing authenticated `review-first-party-verification` action can promote approved HFT claims into pipeline-scoped evidence only. It does not create commercial metrics, so the HFT metric gap remains open.
- Extended HFT first-party verification to extract an exchange symbol only from an explicit Binance symbol declaration (for example, `Our Binance spot trading symbol is ABCUSDT`). The symbol claim remains non-qualifying until the existing authenticated reviewer approves it with source-identity and claim-attribution confirmations. The existing attributed market snapshot adapter can then consume that reviewed symbol evidence; its exchange-wide observations remain non-qualifying context and do not prove company account ownership or trading activity.

The reporting fix and new end-to-end identity-registration tests passed both push and pull-request CI on commit `3df31fcae0b16a8c208423a128458329fc349a06`. This does not pass Gate 1.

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


## Gate 1 foundation audit — initial findings

Audit basis: current integration branch source at the time of this review, including `src/bd_master/orchestration.py`, the CLI, the source-adapter documentation, and the README. This is an initial code/documentation audit; it is not a live-prospect acceptance test.

### Existing foundation

| Area | Current implementation | Gate 1 assessment |
|---|---|---|
| Discovery | RSS/Atom adapters configured for both HFT and crypto payments; bounded new-domain candidate extraction | Implemented, needs controlled live-source validation |
| Identity | Matching against registered companies; bounded official-domain research and strict identity-candidate registration path | Partial; verify end-to-end identity handoff and edge cases |
| First-party research | Official homepage and selected same-site pages; pipeline-specific activity assessments and first-party verification | Implemented as research/assessment stages |
| Decision-maker discovery | Public official-site candidates, signed autonomous review path, source attribution | Implemented with narrow eligibility rules |
| Payment research | First-party payment-infrastructure observations and numeric claim extraction | Partial; does not independently measure real merchant/payment transaction activity |
| HFT research | First-party activity observations and exchange market snapshots for explicitly attributed symbols | Partial; symbol/contract attribution and company-specific liquidity proof remain gaps |
| Qualification | Deterministic decision engine consuming pipeline-scoped reviewed evidence and commercial metrics | Implemented; not fully fed by live adapters |
| Service matching | Four confirmed offerings with evidence/metric requirements and evidence-linked pitch briefs | Implemented downstream of eligible decisions |
| Persistence/audit | SQLite repository, decision/audit records, dry-run/persist separation, backup and restore utilities | Implemented; operational restore still needs a real drill |
| Orchestration | `run-cycle` coordinates discovery, matching, first-party research, candidates, and optional reviewed-evidence qualification | Partial end-to-end; several commercial inputs remain external/manual |

### Confirmed Gate 1 blockers

1. **Commercial data adapter coverage is incomplete.** The README and `docs/public-data-adapters.md` explicitly state that company-to-token/contract attribution, verified contract identity, cross-exchange liquidity, on-chain payment/merchant transaction measurement, funding, team, and public buying-signal extraction are not complete. Existing Binance symbol snapshots are exchange context and cannot be treated as company-specific evidence without attribution.
2. **Research-to-decision handoff is incomplete.** `run-cycle` can collect and persist candidates and first-party assessments, but qualification only runs when explicitly requested and consumes the approved/reviewed evidence and metric tables. Raw RSS, article, page, and market observations do not automatically become qualification inputs.
3. **End-to-end acceptance remains incomplete.** Real-SQLite tests now exercise both pipelines through reviewed evidence/metric consumption, signed decisions, and internal submissions using deliberately seeded reviewed inputs. Separate tests cover discovery-to-identity registration and signal linking. These tests validate orchestration and handoffs, not live commercial-data collection; additional negative, stale, contradictory, idempotent-rerun, and service-output acceptance evidence is still required.
4. **The operator-facing completion report needs verification.** The cycle reports stage states and errors, but Gate 1 must verify that all expected stage outputs and partial failures are represented consistently, and that service recommendations are surfaced in the intended internal output.
5. **No production activation is part of Gate 1.** Scheduled workflows remain manual dispatch only. Do not enable them to compensate for missing integration or acceptance coverage.

### Next Gate 1 implementation order

1. Trace one HFT and one crypto-payment candidate through every existing stage and document the exact record contracts and handoffs.
2. Close the minimum missing trusted-adapter contracts required for company-specific commercial metrics; do not add speculative enrichment.
3. Connect those validated adapter outputs to the existing reviewed-evidence/metric and decision interfaces without weakening review, provenance, or signing safeguards.
4. Add one end-to-end integration test per pipeline plus incomplete/negative cases and idempotent rerun checks.
5. Run the acceptance command against temporary SQLite databases and publish the actual stage counts, decisions, service matches, errors, and write/no-write behavior.

**Initial Gate 1 status: NOT PASSED.** Core components exist, but complete company-specific commercial enrichment and the end-to-end research-to-decision handoff are not yet demonstrated. Gate 2 and Gate 3 work must not begin until Gate 1 exit evidence is produced.


## Gate 1 progress update — 2026-12-25 (commercial adapter boundary)

- Added a provider-neutral commercial observation contract and bounded dispatcher. The dispatcher validates exact company/pipeline attribution, source provenance fields, timezone-aware timestamps, finite numeric values, and duplicate dimension/source records.
- Integrated optional provider calls into the main cycle, bounded by `max_research_companies`. Provider failures are isolated and reported as `UNAVAILABLE`; they are not represented as zero-valued metrics.
- Added orchestration tests proving the company cap is respected and provider failure remains non-qualifying. Push run #1628 and pull-request run #1629 passed on commit `93b6308f80b778b074eccb7628a43607efed2a1b`, including the GPG AES-256 state-encryption round-trip.
- The commercial adapter stage remains `NOT_CONFIGURED` by default. Its observations are report-only, unpersisted, and excluded from reviewed evidence, commercial metrics, qualification, and submissions.
- Documented the minimum independent evidence and transport requirements for future HFT/liquidity and Crypto Payments providers in `docs/public-data-adapters.md`. These are acceptance criteria, not claims that a provider has been implemented.
- **Gate 1 remains NOT PASSED.** No trusted live commercial provider has been selected or validated; no real-prospect shadow run has been completed. The report-only adapter contract does not close the live commercial-input gap.


## Source feasibility decision — 2026-12-25

A focused assessment of official public and provider documentation found no
anonymous public source that can independently establish either company-
controlled exchange trading or private merchant payment activity.

- Binance public Spot data remains exchange-wide context. Its account and
  trade-history endpoints are signed `USER_DATA` operations, so any future
  account-level collection requires prospect authorization and independent
  account-to-legal-entity binding.
- The Nigeria CAC Beneficial Ownership Register can support Persons with
  Significant Control / ownership-chain checks. It does not prove exchange
  account control, trading, merchant processing, or payment volume.
- Adyen API access is credential- and account-scope-dependent. It is a
  possible authorized merchant/platform integration path, not a public
  third-party prospect lookup.
- Public disclosures and official company pages remain first-party research;
  they cannot satisfy the independent HFT account-control/trading or verified
  payment-activity requirements.

Decision: do not add anonymous scraping or infer private commercial activity
from public market, ownership, product, wallet, or aggregate data. Keep
commercial adapters report-only. The next acceptable provider path is a
prospect-authorized, least-privilege read-only integration or independently
auditable records, with legal-entity/account binding, defined coverage window,
provenance, reviewer approval, and revocation/retention controls.

This source assessment does not close Gate 1. Trusted live providers,
negative/stale/conflicting/idempotent acceptance, and real-prospect shadow
testing remain outstanding.


## Commercial observation boundary hardening — 2026-12-25

- Commercial observation payloads are now recursively snapshotted and frozen;
  nested mappings/lists cannot be mutated after construction or validation.
- Payloads are restricted to finite, JSON-compatible values with string mapping
  keys. Unsupported objects and non-finite numbers fail closed.
- Provider exception details are withheld from cycle reports to avoid leaking
  authorization headers, tokens, or provider response data. Safe internal
  validation diagnostics and exception class names remain available without
  exposing exception messages.
- Regression tests cover nested mutation, invalid payload types, secret-bearing
  provider exceptions, and report-only/non-qualification behavior.
- PR workflow run #1649 on commit `c3b2d31a8eedd1793511e76d060fcbd5ee027f14`
  passed 668 tests and the GPG AES-256 state-encryption round-trip.
- Push workflow run #1648 on the same head commit passed 664 tests and the
  same encryption round-trip. The four-test difference is explained by GitHub
  Actions checkout behavior: the push job tested the branch head, while the PR
  job tested its synthetic merge commit (`1b14652979c3e42518ce2c2847e5268776a88d6d`)
  containing base commit `41d8005359c7eb602c1f6177d0efcb7ebe0c1661`.
  That base commit adds `tests/test_commercial_runner.py` with four tests, so
  the PR merge result correctly reports 668 rather than 664. Both event runs
  passed; this is not a nondeterministic test-count discrepancy.

This hardening does not close Gate 1 or Gate 2. Live commercial providers,
end-to-end stale/conflicting/idempotent acceptance, controlled source smoke
tests, and real-prospect shadow validation remain outstanding.



## Commercial adapter resource bounds — 2026-12-25

- Added fail-closed structural limits to provider-controlled observation payloads:
  maximum 64 KiB serialized UTF-8 JSON, nesting depth 16, and 4,096 nodes.
- Bounded provenance strings to 4,096 characters so oversized excerpts and
  identifiers cannot inflate cycle reports without limit.
- Limits are enforced before observations are accepted; payloads remain
  recursively immutable, report-only, non-persisted, and non-qualifying.
- Added regression tests for oversized payloads, excessive nesting, excessive
  node counts, and oversized provenance excerpts.
- CI verification is pending on the current branch head; no test result is
  claimed until both push and pull-request workflows complete.


## Backup publication crash-durability hardening — 2026-12-25

- Backup snapshots are flushed with fsync after SQLite has completed and integrity checks pass, before atomic publication.
- Encrypted backup and encrypted restore artifacts are likewise flushed before publication; the destination directory is flushed after atomic replace/link so the directory-entry change is requested to be durable across a crash.
- The published-file flush opens the artifact relative to the already-anchored directory descriptor with O_NOFOLLOW and verifies it is a regular file.
- Added regression tests for snapshot/directory flush calls and symlink rejection at the flush boundary.
- This is local-filesystem crash-durability hardening only. It does not demonstrate off-host protection, cloud object retention/immutability, or a real disaster-recovery drill. Those Gate 3 items remain open.


- Off-site S3 download now anchors the destination directory without following symlinked parent components, downloads into a private directory, verifies the remote size and SHA-256 metadata, flushes the verified artifact, publishes atomically, and flushes the destination directory. Regression coverage includes symlinked-parent rejection and publication fsync calls. This still requires a real private-bucket upload/download/decrypt/restore drill; mocked AWS CLI tests are not evidence of provider-side recovery.

- Off-site S3 uploads now open the encrypted source through the same no-follow, directory-descriptor path validation and pass the anchored file descriptor to the AWS CLI. This prevents a symlinked parent or final component from redirecting the file read between validation and upload; a regression test covers symlinked-parent rejection.

- Added a read-only S3 bucket-protection preflight that requires bucket versioning and a default Object Lock COMPLIANCE retention period of at least 30 days (configurable). It fails closed on suspended versioning, disabled Object Lock, GOVERNANCE mode, missing retention, or a too-short period. Mocked tests validate both accepted and rejected configurations; no real bucket has been inspected or configured.

- The read-only S3 bucket-protection preflight is exposed as `db-backup-protection-check` and documented in the encrypted-state restore runbook. It is an operator verification command, not bucket provisioning; a real private bucket and successful recovery drill remain owner-operated Gate 3 requirements.


- Backup retention pruning now anchors the target directory without following symlinked path components, enumerates and stats entries relative to that directory descriptor, deletes only unchanged regular files, skips entries whose inode changed between planning and deletion, and fsyncs the directory after removals. Added symlinked-directory and parent-traversal regression tests. This closes a destructive-path inconsistency with the backup/restore no-follow policy; it does not replace protected retention controls in off-site object storage.

- A further regression test simulates a backup file's inode changing between retention planning and deletion; the prune operation skips it rather than unlinking the changed entry.

- S3 upload verification now also requires the uploaded object's own Object Lock mode to be COMPLIANCE and its retain-until timestamp to meet the configured minimum (30 days by default). Bucket-level preflight alone is insufficient; the upload fails closed if the individual object is not protected. Regression cases cover GOVERNANCE mode, missing lock metadata, and insufficient retention. No real S3 object has been uploaded or inspected.

- Per-object retention duration is now measured from S3's server-reported LastModified timestamp rather than the client clock, avoiding local clock-skew false failures while still requiring the full configured retention interval.

- The S3 upload and bucket-preflight APIs now enforce 30 days as a hard minimum; operators may increase the retention period, but cannot lower it through the CLI or API. A shorter period would require an explicit reviewed policy change rather than a runtime override.

- The S3 upload path now runs the bucket versioning/Object Lock preflight before transfer and refuses to upload when the bucket is not protected. It then independently verifies the uploaded object's COMPLIANCE mode and retain-until interval from S3's LastModified timestamp. Tests confirm a failed preflight results in no upload command.

- Bucket preflight now checks versioning first and stops immediately when it is suspended/disabled, before requesting Object Lock configuration or attempting any upload.

- Off-site downloads now apply the same hard 30-day COMPLIANCE retention check before fetching the object. They validate S3's server-reported LastModified/retain-until interval and reject GOVERNANCE mode or missing/short retention metadata. The download CLI accepts a higher minimum; regression tests verify an unprotected object is rejected before any download and cover the CLI argument.


- Added a real-SQLite acceptance replay: the complete reviewed dual-pipeline cycle is executed twice against the same database, and the second pass must not duplicate submissions or identity-match candidates. Exact-head push run #1790 passed 693 tests and PR run #1791 passed 697 tests; both passed GPG AES-256 state encryption. Idempotent replay now has end-to-end coverage; negative/stale/conflicting evidence scenarios still need broader integrated acceptance coverage and real-prospect shadow trials.

- S3 downloads now require a non-null VersionId from the verified HEAD response and use GetObject with that exact version ID; the returned version ID is checked again before publishing. This prevents a key overwrite between metadata inspection and download from silently switching the object being restored. Version-pinned download behavior is covered by tests.

- S3 upload verification also now requires a non-null VersionId from HEAD and returns that exact object version in its result, so the operator can record the immutable version that passed integrity and retention checks. Unversioned/null-version objects fail closed.

- Added a race regression test where the GET response reports a different VersionId than HEAD; the download must fail and leave no published destination file.

- Added workflow-security regression checks that keep live-smoke and feed-health manual-only; live-smoke must remain dry-run against a runner-temporary database with no --persist or --autonomous flags.


## SQLite WAL backup and failed-publication regression — 2026-12-25

- Added a live SQLite WAL-mode test that keeps the writer connection open, disables automatic WAL checkpointing, commits a row, and verifies the online backup contains that committed WAL data.
- Added a failure-atomicity test proving a corrupt SQLite source cannot replace an existing backup artifact.
- Exact PR head `3f18af2480b41a34cc16cccbf42af31a3e8449e7` passed PR workflow #1847: **706 tests passed in 20.45s**, followed by the GPG AES-256 state-encryption round-trip.
- This is automated local-filesystem coverage. It does not constitute a live protected S3 restore drill or application-level reconciliation. Off-host recovery, production-state environment configuration, reviewer authorization service, live-source smoke test, and real-prospect shadow trials remain operational blockers.


## Restore failure-atomicity regression — 2026-12-25

- Added a regression proving that an explicitly requested overwrite restore with a wrong GPG passphrase leaves a pre-existing destination byte-for-byte unchanged.
- Exact test commit `7a7250f4e8157342cd86a2c724f4b11fe0de1227` passed push workflow #1850 (**703 tests**) and PR workflow #1851 (**707 tests**); both also passed the GPG AES-256 state-encryption round-trip.
- This strengthens local restore failure coverage only. It does not replace the required real off-host restore, application-level reconciliation, or independent operational acceptance.


## GPG passphrase input hardening — 2026-12-25

Encrypted backup and restore now reject non-string, empty/whitespace-only, multiline (LF/CR), and NUL-containing passphrases before opening source or destination files. This prevents line-oriented `--passphrase-fd` input from silently changing the supplied secret.

Exact code/test head `3b5ce9f4b45d1eab3c3fff2020a888b2e94dd565` passed:
- Push run #1861: **711 tests passed**; GPG AES-256 state-encryption round-trip passed.
- PR run #1862: **715 tests passed**; GPG AES-256 state-encryption round-trip passed.

The earlier intermediate test head exposed an escaping error in the new validator and failed its six new cases; the validator was corrected and both fresh exact-head runs above passed. This is local input-validation evidence only and does not close operational restore or production acceptance gates.


## Autonomous qualification exclusion parity — 2026-12-25

- The reviewed-evidence decision engine now enforces the same explicit pipeline exclusions as the legacy hard-gate path: `retail_only_signal` and `unsupported_entity` for HFT; `consumer_only_signal` and `unsupported_entity` for Crypto Payments.
- Any such reviewed exclusion claim is definitive and overrides otherwise-positive mandatory checks and commercial metrics. It cannot be averaged away by a high score.
- Added parameterized autonomous-decision regressions for both pipelines, with otherwise-complete positive evidence and metrics plus an explicit exclusion claim. Expected result is `REJECTED` and no submission eligibility.
- Added real-SQLite `run-cycle` acceptance coverage for both pipelines: complete reviewed positive evidence and commercial metrics are seeded alongside a reviewed retail-only/consumer-only exclusion; orchestration must persist a `REJECTED` decision and create no submission.
- The exclusion policy is now defined once in `qualification.rules` and shared by the autonomous decision engine, preventing drift between the legacy and reviewed-evidence paths. The cycle report now exposes decision reasons, and the SQLite acceptance tests assert both the pipeline-specific and shared exclusions in the returned report.
- Added a real-SQLite incomplete-prospect run-cycle case: identity-only evidence with missing mandatory claims and metrics remains ineligible and creates no submission.
- Exact code/test head `295be6ee2252d291e715a4e8c095985a661bb301` passed push run `51857656588` (**720 passed in 18.55s**) and PR run `51857650969` (**716 passed in 20.63s**); both completed the GPG AES-256 state-encryption round-trip. An earlier acceptance run exposed that orchestration omitted decision reasons; the result contract was corrected and the subsequent exact-head runs passed.
- Documentation head `e03716fd1c533211380101d567d1147a48f4ffe5` also passed push run `51857764279` (**720 passed in 20.23s**) and PR run `51857760647` (**716 passed in 19.95s**), both including the GPG AES-256 round-trip.
- This closes additional automated acceptance gaps, but does not establish live commercial-provider coverage or pass Gate 1.


## Pipeline-scoped commercial observation contract — 2026-12-25

- Commercial observations now reject dimensions outside the selected pipeline's explicit observation allowlist. HFT and Crypto Payments cannot accept each other's dimensions.
- Every qualification scoring dimension is covered by the corresponding observation allowlist. The Crypto Payments research-only `reported_customer_count` field remains available for report-only research; it is not a scoring dimension and cannot become qualification evidence or a metric by itself.
- Added positive/negative dimension tests and a parity assertion that all scoring dimensions remain represented in the observation contract.
- The first integrated PR run exposed two base-branch commercial-runner tests using the research-only customer-count field and a cross-pipeline fixture that became invalid at construction time. The allowlist now explicitly includes the research-only field, and the fixture uses a valid HFT dimension so the company/pipeline validator is tested at its intended layer.
- Exact head `f97a89174ce8be71fe9121a3d021d94fbe1bebb7` passed push run `51858165059` (**725 passed in 16.92s**) and PR run `51858159970` (**721 passed in 39.01s**); both completed the GPG AES-256 state-encryption round-trip.
- These checks validate the provider contract only. No live commercial provider is configured, observations remain report-only, and Gate 1 remains NOT PASSED.


## Commercial adapter fan-out and data-minimization hardening — 2026-12-25

- The report-only dispatcher now limits each invocation to 10 adapters, 50 distinct companies, unique supported pipelines, and 1,000 provider calls.
- Provider inputs are immutable and restricted to company ID, name, and website; arbitrary repository metadata and credentials are not forwarded.
- Each provider call is limited to 100 observations, with a total invocation ceiling of 1,000 observations. Oversized batches fail closed and are reported as unavailable without partial insertion of that provider batch.
- Added security tests for immutable/minimal inputs, company and pipeline duplication, company fan-out limits, oversized provider batches, and sanitized provider exceptions.
- CI for exact head `44baef54d54bb8353ad8ae7d298248fdf35c5747` could not allocate a GitHub-hosted runner on either push or PR attempts (runner ID 0; no steps executed). Retrying both failed runs reproduced the same runner-allocation failure. This is not a test pass or a code-level failure; the newer commits adding observation-batch limits are also awaiting CI. No verification claim is made for this increment until a runner executes the suite.
- These controls improve the report-only adapter boundary but do not implement a live provider or satisfy Gate 1.


## Stale-evidence orchestration acceptance — 2026-12-25

- Added parameterized real-SQLite run-cycle tests for both pipelines: fresh company identity evidence is paired with HFT market activity or Crypto Payments transaction activity older than the 90-day limit. The cycle report must identify the stale activity claim and `OBSERVATION_EXCEEDS_MAXIMUM_AGE`, keep the candidate ineligible, and create no internal submission.
- Existing real-SQLite positive-plus-negative exclusion tests also exercise conflicting qualification signals: complete positive evidence and strong metrics cannot override a reviewed `retail_only_signal` / `consumer_only_signal` or shared `unsupported_entity` exclusion.
- These tests expand the automated acceptance matrix; fresh CI for the latest branch head is pending because recent GitHub-hosted runner allocation attempts failed before executing steps. No pass is claimed for the new tests until a runner completes them.


## Provider exception redaction — 2026-12-25

- A further review found that the runner redacted ordinary provider exceptions but trusted the message of an exception raised using the public `CommercialAdapterError` class. A provider could therefore deliberately include an authorization header or token in a message that was returned in the report.
- The dispatcher now separates provider invocation from internal observation validation. Every exception raised by the provider is redacted to its type with details withheld, regardless of exception class; only fixed dispatcher-generated validation errors may include their contract reason.
- Added a regression in which a provider raises `CommercialAdapterError` containing a bearer-token-like secret and authorization label; neither appears in the returned report.
- This closes a provider-controlled error-message disclosure path in the report-only adapter. Latest CI remains blocked by runner allocation; no pass is claimed for these new commits.

- Adapter labels are now constrained to short safe identifiers; free-form labels containing spaces, authorization text, or token-like values are rejected before provider execution. A regression verifies the provider is not called for an unsafe label.

- The validated adapter identifier is snapshotted once and reused in reports; a mutable adapter `name` property cannot change the identifier after validation. A regression verifies this behavior.


## Commercial provenance credential rejection — 2026-12-25

- Hardened the typed commercial observation boundary against accidental secret publication. Credential-bearing query parameters are rejected from source URLs, and common bearer/basic-token and key/secret assignment patterns are rejected in source name, source group, and excerpt fields.
- Added regressions for bearer-like excerpt content, API-key-like source names, password-like source groups, and access-token query parameters.
- This is a conservative leak-prevention filter, not a complete secret scanner. Providers must not return credentials in provenance fields. The latest commits still require a successful CI execution; GitHub-hosted runner allocation has been intermittently failing before test steps start.

- Extended credential-parameter rejection to URL fragments as well as query strings, covering OAuth-style fragment token leakage; a regression verifies both forms are rejected.

- The commercial dispatcher now validates company website URLs before sharing them with providers: HTTPS only, no URL userinfo, no nonstandard port, and no credential-bearing query/fragment parameters. Regression tests prove each unsafe form is rejected before any provider call.

- The validated provider method is snapshotted before execution, so dynamic attribute lookup cannot swap the callable after validation. Added a regression for a method property that becomes non-callable on its second read.

- Extended the provenance credential filter recursively into structured observation values. Credential-named mapping keys and bearer/basic-token or key/secret assignment strings are rejected before immutable payload publication. Added nested payload regressions.

- Expanded the credential-field denylist to cover API/auth/bearer tokens, private/signing keys, credentials, secrets, passwords, and authorization fields in both observation payloads and company website query/fragment parameters.

- Expanded free-text secret-pattern matching to cover API/auth/bearer tokens, private/signing keys, credentials, and secret/password assignments, not just bearer headers and API-key labels. Added private-key and API-token excerpt regressions.


## Commercial adapter orchestration integration — 2026-12-25

- Added a full dry-run orchestration regression with a stub commercial provider. It verifies the adapter receives the exact selected pipeline and minimal company identity, the observation appears in the cycle report, and the cycle produces no qualification decision, persistence, or submission effect from that observation.
- This proves the provider-neutral adapter hook is wired into the cycle under its report-only boundary. It does not prove any live provider is configured or company-specific claims are independently verified.

- Added an orchestration failure-isolation regression: a provider outage is reported as `UNAVAILABLE` with exception details redacted, while RSS discovery and the remainder of the dry-run cycle continue.

- Source URL length is now bounded before parsing and query/fragment scanning, closing a provider-controlled oversized-URL parser-work path; added a regression for over-limit URLs.

- The default orchestration regression now explicitly asserts commercial adapters remain `NOT_CONFIGURED`, make zero provider calls, and have no qualification effect unless an adapter is explicitly supplied.

- Credential parameter detection normalizes hyphenated and underscored names before matching, so variants such as `private-key` cannot bypass URL and structured-field checks. Added regressions for both company URLs and source URLs.

- Company and source URLs now reject raw whitespace and backslashes before parsing; regression fixtures cover both ambiguous forms. Legitimate path characters must be percent-encoded.

- The commercial observation dimension allowlist is now immutable at runtime, with a regression proving callers cannot add an unreviewed dimension after initialization.

- URL validation now rejects ASCII control characters (including NUL), raw whitespace, and backslashes before parsing; source and company URL tests cover NUL-containing values.

- URL credential filtering also rejects generic `token` and `key` query/fragment parameters, while structured commercial values retain their more specific key allow/deny rules to avoid treating legitimate crypto-asset fields as secrets.

- URL whitespace rejection includes Unicode whitespace (not only ASCII space/control characters); regressions cover non-breaking spaces in both company and source URLs.

- Added a real-SQLite `persist=True, evaluate_reviewed=True` cycle with a report-only Crypto Payments provider observation and no independently reviewed evidence/metrics. It proves the observation is not persisted as evidence or a metric, creates no qualification decision, and yields no internal submission even when reviewed qualification evaluation is enabled.


## S3 upload version pinning — 2026-12-25

- Replaced generic `aws s3 cp` upload plus current-key HEAD with `s3api put-object`. The uploader captures the concrete non-null VersionId returned by the write, then performs `head-object --version-id` and requires the returned version to match before accepting size, SHA-256 metadata, SSE and COMPLIANCE retention.
- This removes the identified concurrent-writer race in which a later object version could become current between upload and verification.
- The implementation uses single-request PutObject and therefore fails closed for encrypted backups larger than 5 GB; multipart upload is not implemented and must not be substituted with an unpinned generic copy.
- Added tests for exact-version HEAD pinning, a mismatched HEAD VersionId, missing upload VersionId, and the 5 GB limit. CI has not yet executed these changes because GitHub-hosted runner allocation remains unavailable.

- Expanded the orchestration integration fixture to include multiple registered companies while setting `max_research_companies=1`; it asserts only the bounded company is sent to the commercial provider.

- The provider-outage orchestration test now also asserts that first-party research continues after the commercial provider fails, not merely that RSS discovery remains in the report.

- Fixed a source-descriptor offset hazard in the S3 upload path: hashing through a duplicated descriptor shares the file offset, so the anchored descriptor is now rewound before the AWS CLI reads it. Added a regression asserting offset zero at PutObject invocation.


## First-party JSON-LD parser bounds — 2026-12-25

- Replaced recursive JSON-LD publication-date traversal with an iterative bounded walk (10,000 nodes, 100 extracted dates) and catch for JSON decoder recursion overflow. Untrusted structured data can no longer trigger unbounded recursive traversal in the page parser.
- Added regressions for deeply nested JSON-LD and date-list output caps. This does not alter the evidence trust model: extracted publication dates remain metadata, not qualification evidence by themselves.

- The 100-publication-date ceiling now applies across HTML meta/time tags and JSON-LD combined, rather than only JSON-LD. Added a combined-source cap regression.


## First-party URL preflight hardening — 2026-12-25

- The first-party page fetcher now rejects overlong, non-HTTPS, nonstandard-port, userinfo-bearing, whitespace/control/backslash, and credential-bearing query/fragment URLs before DNS resolution or network access. Redirect targets and discovered candidate URLs pass through the same host validator.
- Added regressions for access-token/private-key/generic-token parameters and ambiguous URL characters. Existing pinned-IP HTTPS transport and same-site redirect restrictions remain in force.

- First-party URL userinfo rejection now checks for the presence of username/password components rather than their truthiness, covering an empty username in URLs such as `https://@host/`; added a regression.

- First-party JSON-LD containing common credential field names or bearer/basic-token/key assignment patterns is now omitted from report output, and publication dates from that block are ignored. Added a credential-bearing JSON-LD regression.

- Strengthened first-party URL tests to assert unsafe credential/ambiguous URLs are rejected before DNS resolution, proving the preflight does not make a network lookup on rejected inputs.

- Tightened JSON-LD credential detection to inspect quoted structured field names (for example `api_key` and `access_token`) as well as bearer/key assignment text, ensuring JSON object syntax cannot bypass the raw-text pattern.

- Expanded quoted JSON-LD field detection to include generic `secret`, `credential(s)`, and `authorization` keys in addition to named API/token/private-key fields.


## Immutable qualification hard-exclusion policy — 2026-12-25

- Wrapped the shared HFT/Crypto Payments exclusion-claim map and the default pipeline-rules map in read-only mappings. The exclusion values remain frozen sets, so runtime code cannot silently remove or replace a hard exclusion.
- Added a regression asserting both policy mappings reject mutation.

- Froze the nested scoring-weight maps used by the autonomous decision engine as well as the hard-exclusion policy. Both the outer pipeline map and each per-pipeline weight map are read-only; tests prove neither can be mutated at runtime.

- Froze the credential-parameter denylists used by commercial observation URLs, company website URLs, and first-party research URLs as immutable sets, preventing accidental runtime policy mutation.

- Credential-name normalization now trims whitespace around decoded URL parameter names and structured mapping keys before matching; regressions cover percent-encoded padding in commercial and first-party URLs and padded structured fields.

- Reordered S3 upload preparation so CLI availability and bucket versioning/Object Lock preflight complete before the potentially expensive source SHA-256 pass; oversized or unprotected uploads fail without hashing the full backup.

- JSON-LD capture now enforces the 200 KB per-script limit even when a single HTMLParser data chunk exceeds the remaining budget; a large-single-chunk regression verifies the bound before parsing.

- JSON-LD sensitive-key matching now tolerates whitespace inside quoted field names and rejects padded variants such as `" access_token "`; the credential-bearing JSON-LD regression now uses this padded form.

- Credential-name normalization now treats runs of whitespace and hyphens as underscores, covering decoded variants such as `access token` as well as padded and hyphenated names across commercial and first-party URL checks.

- JSON-LD key detection now also recognizes space-separated sensitive names such as `"access token"`, with a regression using a padded space-separated field name.

- S3 upload preparation now snapshots source device/inode/size/mtime/ctime and rejects a changed source after hashing or immediately before PutObject. A regression mutates the backup during hashing and proves no upload occurs.

- JSON-LD sensitive-key detection now tolerates repeated spaces, underscores, or hyphens between key components; the regression uses a repeated-space `"access  token"` key.

- URL preflight now also scans the complete URL string for bearer/basic-token and key/secret assignment patterns, catching credential text embedded in otherwise innocuous query parameter values; regressions cover commercial, company, and first-party URLs.

- Whole-URL credential text scanning now URL-decodes values before matching, so percent-encoded bearer/basic-token patterns cannot bypass the checks; the existing encoded bearer-query regressions exercise this path.

- URL guards now percent-decode before checking for control characters and backslashes, rejecting encoded CR/LF/NUL-like controls and encoded backslashes before DNS or provider processing. Added encoded newline/backslash regressions for commercial, company, and first-party URLs.


## CI infrastructure status — 2026-12-25

- Latest code/test head: `f7272d38a65689488115c988cd085d31dec3787d`.
- Push run `51864823362` and PR run `51864819117` both terminated before any workflow step, with `runner_id=0`, no runner name, and empty step lists. This is a GitHub Actions runner-allocation failure; no pytest result exists for this head.
- The release gate remains unverified until a runner executes the full suite and GPG round-trip. Do not treat these pre-job failures as either a code pass or a code test failure.


## Commercial dispatcher correction — 2026-12-26

Static review of the latest unverified branch found a provider-dispatch tuple mismatch: adapter registration stored three values while the dispatch loop unpacked two, which would prevent configured commercial providers from being called. Corrected registration to snapshot only the validated adapter name and callable, and added a two-provider regression asserting both calls and per-provider attribution. This is a code correction with CI pending; it does not change Gate 1 status or make live providers configured.


## S3 upload content-integrity verification — 2026-12-26

Static review found that comparing a locally supplied SHA-256 value stored in S3 user metadata with the same value returned by HEAD did not independently prove the uploaded object bytes matched the local encrypted backup. The upload now requests S3's SHA-256 checksum, verifies the PutObject checksum response against the local file digest, requests checksum-enabled HeadObject for the exact returned VersionId, and compares the server-reported checksum as well as size, encryption, metadata and COMPLIANCE retention. The source descriptor is also re-statted after PutObject to reject source mutation during transfer. Tests assert checksum request/response handling and that a source modified during upload prevents remote verification. CI is pending; live S3 permissions and a real protected-bucket drill remain unverified.


Latest code review also corrected a commercial provider-dispatch tuple mismatch and strengthened off-site backup upload integrity: S3 SHA-256 checksums are now requested and compared at both PutObject and version-pinned HeadObject, and source mutation during upload aborts verification. Regressions were added; exact-head CI remains blocked before job steps by runner allocation.


## Additional S3 checksum fail-closed regression — 2026-12-26

Added a targeted test where PutObject returns a SHA-256 checksum for different bytes. The upload must reject the response and must not issue HeadObject, ensuring a mismatched upload response cannot proceed to the later version/retention verification stage. This supplements the positive checksum round-trip assertions and source-mutation-during-upload regression. The new test is committed but remains unexecuted until GitHub Actions can allocate a runner.


A second negative-path regression now returns a correct PutObject checksum but a different SHA-256 from checksum-enabled HeadObject for the exact returned VersionId. The uploader must reject the pinned remote version despite matching size and user metadata. Together, the new tests cover a bad upload response, a mismatched pinned remote checksum, and source mutation during transfer. These tests remain pending execution while hosted runners are unavailable.


Latest S3 regression coverage now includes both a mismatched PutObject checksum (must stop before HeadObject) and a mismatched checksum returned by checksum-enabled HeadObject for the exact uploaded VersionId (must fail despite matching user metadata and content length). The source-mutation-during-upload guard also has a dedicated regression. None of these new tests is considered passed until CI executes them.


The queued run was retried once. Attempt 2 again terminated before checkout/setup/test steps with no runner allocated (`runner_id=0`, empty steps). This confirms the current blocker is runner provisioning at the GitHub Actions job boundary; there is still no test pass/fail signal for the code changes.


## Commercial observation credential-field hardening — 2026-12-26

Static review found that structured provider payloads rejected fields such as `access_token` and `private-key`, but did not classify bare `token` and `key` keys as credential fields. The payload key denylist now includes both names, using the existing normalization so case and separator variations are also rejected. Regression cases cover top-level and nested token/key fields. This is a fail-closed data-minimization safeguard; current-head CI remains unverified until a runner executes the tests.


## First-party JSON-LD credential-field hardening — 2026-12-26

A second serialization path had the same gap: the first-party page inspector's JSON-LD secret-key detector blocked explicit access-token/private-key variants but did not recognize bare `token` or `key` properties. The JSON-LD detector now rejects both, case-insensitively, and regression tests cover top-level/nested-style property names including uppercase and spaced API-key variants. A page containing these fields is omitted from structured-data extraction, including publication-date extraction from that contaminated block. Tests are committed but await an executable CI runner.


First-party JSON-LD credential filtering was also tightened to reject bare `token` and `key` properties (including case variants) and discard contaminated structured-data blocks. Tests are committed but not yet executed.


## Credential-like free-text filtering — 2026-12-26

The token/key hardening was extended beyond structured mapping keys and JSON-LD property names. The shared commercial-observation and first-party page-inspection text detectors now recognize bare `token=...` and `key: ...` assignments in addition to named credential variants. First-party HTML extraction omits a title/body text segment when it matches the credential detector, and commercial provenance/value strings are rejected by the observation validator. Added regressions for provenance, nested payload text, and HTML title/body text. The code is committed; its current push workflow is queued and no test result is claimed yet.


Latest CI retry status for code/test head `ded5a22efb466cb11128d37bc07706e45390f065` (push run `51914481364`) and docs/branch head `361da272e6759f5e89c98a7496f410d7e7e999da` (push run `51914523033`, PR run `51914527141`): all retry attempts terminated before workflow steps with no runner allocated. No test execution occurred; these are infrastructure failures, not test outcomes.


## HTML date-metadata credential filtering and CI token minimization — 2026-12-26

Static review found a remaining first-party extraction path: article publication dates from HTML `meta` and `time` attributes were collected without applying the credential-like text detector used for body text and JSON-LD. Both metadata paths now reject values matching the credential detector. Regression tests cover bare `token=...` and `key: ...` values in both `meta content` and `time datetime` attributes.

The test workflow now has an explicit `workflow_dispatch` trigger, read-only `contents: read` token permissions, and a 20-minute job timeout. This is CI hardening and manual trigger availability; it does not resolve hosted-runner provisioning failures.

Latest code/test head: `555db4ece930d4dfb20902fd135ff77a4be76211` (push run `51915077631`, PR run `51915082719`; both failed before any steps with `runner_id=0`, so no tests ran). CI workflow hardening head: `b2924fe4b9c6bbd8cdd1f8b70e15a0afc7376637` (push run `51915118398`, PR run `51915124332`; queued at last check). No current-head test pass is claimed.


## First-party link-discovery credential filtering — 2026-12-26

The one-page official-homepage link discovery parser previously retained anchor hrefs and labels without checking for credential-like values. It now omits an anchor entirely when its href or visible label matches the shared credential detector, preventing token/key assignments in query strings or anchor text from entering candidate URL reports. Regression tests cover `token=...` and `api_key=...` in hrefs, `token=...` and `key: ...` in labels, and confirm safe first-party links remain discoverable.

Implementation head `a3bdb564d4569bb2dc0bec2eb2d22d79bd94ebb5` and test head `3040462d4402615014b1eeb8a613a613f8edad56` both triggered push and PR workflows, but the earlier head's runs `51915719675` and `51915722621` failed before steps with `runner_id=0`. The test-head runs `51915736582` and `51915742201` were queued at last check. No current-head test result is claimed.


The link-discovery filter also decodes percent-encoded href content before credential matching, so encoded key names and encoded separators (for example, `%74oken=...` and `token%3D...`) are not allowed to bypass the filter. Added parameterized regressions for both encodings. Latest code/test head: `507ea0a76f917fd0471e2d6c597de3e34c05004e`; workflows are pending/runner-dependent, with no test result yet.


URL credential filtering is bounded against repeated percent-encoding: href values are decoded up to three rounds before the credential detector is applied. Added regressions for double-encoded credential names and separators, in addition to single-encoded cases. Latest code/test head `4fa78bb5666f54bc4b2c641f926ea592a8bb09db`; CI is still failing before steps with `runner_id=0` on recent runs. No tests are represented as passing.


## Short credential assignment detection — 2026-12-26

A final regex review found that free-text credential assignments required a value of at least six characters to trigger filtering. That minimum could allow unusually short credentials to enter research output. The first-party extractor and commercial observation validator now reject any non-empty value after recognized credential labels. Added regressions for short forms such as `token=x` and `key: ab` in link discovery and commercial provenance. These new tests are committed but remain unexecuted while GitHub hosted runners fail allocation.


## Repeated URL decoding at source boundaries — 2026-12-26

Static review found that link-discovery hrefs were checked after up to three percent-decoding rounds, but the official-page URL validator and commercial source URL validator decoded only once. Both source-boundary validators now perform the same bounded three-round decoding before rejecting credential-like assignments and encoded control/backslash characters. Added regressions for a double-encoded token assignment in both URL paths and a triply encoded control character in commercial provenance. The latest push/PR runs for prior code head `70d98cc6bd2727a8ead0a31aa046b777802f747f` failed before any steps with `runner_id=0`; the new regression suite has not executed. No test pass is claimed.


A follow-up adversarial review found that a bounded three-round decode alone could leave a fourth-round encoded credential assignment unresolved. Source URL validators now fail closed if percent-encoding remains decodable after the three-round limit; link discovery drops such hrefs. Added four-level encoding regressions across official-page URLs, discovered links and commercial source URLs. This prevents arbitrarily nested percent-encoding from bypassing the bounded detector rather than attempting unbounded decoding.


CI verification update: workflow runs for the docs/test head `768ba6f73024c4737353ee9e05f9e70ce0bc9946` (push `51932075125`, PR `51932079871`) failed on both initial and retry attempts before any workflow step, with `runner_id=0`. No test runner was allocated; the code and regression tests have not executed in CI. This remains an infrastructure blocker, not a test failure result.


## Credential-label normalization parity — 2026-12-26

Compared the commercial provenance detector with the first-party detector and found the commercial expression recognized underscore/hyphen variants but not spaced labels such as `api key` or `access token`. Aligned the commercial text detector with the first-party whitespace/underscore/hyphen normalization and added provenance regressions for short spaced-label assignments. This affects source URL free text, provider names/groups, excerpts and nested payload strings. Tests are committed but awaiting an executable runner.


The credential-label parity regressions also cover nested commercial provider payload strings, not only provenance fields. Nested `api key: ...` and `access token=...` strings are rejected by the same detector before immutable payload snapshots are accepted.


## Decoded JSON-LD credential inspection — 2026-12-26

Static review identified a bypass where JSON-LD credential field names or assignment separators could be represented with JSON Unicode escapes, evading raw-source regex checks before `json.loads` decoded them. Structured-data extraction now parses first, then iteratively inspects decoded object keys and nested string values for credential fields/material under a 10,000-node work bound. It fails closed by omitting malformed, over-deep, over-bound, or contaminated JSON-LD blocks, including their publication dates. Added regressions for Unicode-escaped `token` keys, nested `api key` keys, and escaped assignment separators; the deep-input test now expects omission. These tests have not yet run in CI.


The fail-closed JSON-LD behavior also changes the oversized malformed-chunk regression: invalid/truncated JSON-LD is now omitted rather than retained as structured output. Updated the test to assert both structured data and publication dates remain empty for that input. This keeps the regression suite aligned with the new parse-before-publish security boundary.


A final key-normalization review found that repeated underscore separators were not collapsed by the decoded JSON-LD and commercial mapping-key normalizers. They now normalize whitespace, hyphens and one-or-more underscores consistently before credential-key matching. Added tests for Unicode-escaped `access__token`, nested `api___key`, and `access__token` URL query parameters.


A further JSON parser review found that ordinary `json.loads` collapses duplicate object keys before post-parse inspection. A malicious JSON-LD object could therefore place an escaped credential-bearing value in an earlier duplicate key and overwrite it with a harmless later value. JSON-LD now uses an `object_pairs_hook` that rejects credential field names and credential-like string values before duplicate keys are collapsed; the bounded post-parse traversal remains for nested arrays/strings. Added a duplicate-key regression with a Unicode-escaped assignment separator.


Added a direct regression asserting the commercial observation and first-party HTML credential-text regexes remain identical. This prevents future security drift between the two independently used ingestion boundaries.


## Compact credential-key variants — 2026-12-26

Extended the normalized denylist to include compact forms such as `clientsecret`, `authtoken`, `bearertoken`, `accesstoken`, `refreshtoken`, `privatekey`, `secretkey` and `signingkey`, in addition to underscored forms. This matters for empty-valued URL parameters, where free-text assignment matching alone has no value to detect, and for Unicode-escaped JSON-LD keys. Added first-party URL/JSON-LD and commercial URL/nested-payload regressions.


CI update for compact-key regression head `30e02085920afc1ebfbc2dfdb9e9b1a653785f51`: push run `51933280449` and PR run `51933285485` both failed on retry attempt 2 before any steps with `runner_id=0`. No test process started. The runner allocation issue remains external to the test suite; no passing result is claimed.


Expanded the credential-policy parity test to assert that the first-party JSON-LD field denylist, first-party URL query denylist and commercial observation query denylist are identical, in addition to matching free-text regexes. This keeps field-name coverage synchronized across all three ingestion boundaries.


CI update for credential-policy parity code head `846fd52b01ab69af2b753683bcde8166b18ea157`: push run `51933415739` and PR run `51933421148` failed again on retry attempt 2 with `runner_id=0` and no workflow steps. The latest docs-head retries (`51933450154`, `51933457975`) are queued at last check. No tests have executed on the current changes.


The docs-head CI retries also completed without runner allocation: push run `51933450154` and PR run `51933457975` both failed on attempt 2 with `runner_id=0`, before any steps. This confirms that the current CI blockage is not limited to the code/test commit. No workflow test process has run on the recent security changes.


CI retry update for current integration/docs head `6517d35865c978d13be480befb2105f4bdaed154`: push run `51933588901` and PR run `51933593564` both failed on attempt 2 with `runner_id=0`, before any steps. No test code executed. The runner-allocation blocker remains unresolved after repeated retries across both code and documentation commits.


A final URL-key review found that query-key denylist checks parsed only the original URL, while credential assignment matching parsed the repeatedly decoded form. Both first-party and commercial URL validators now parse query and fragment keys from the bounded, fully decoded URL too. This catches percent-encoded credential key names even when their values are empty (for example, a double-encoded `access_token=` parameter). Added regressions for both source boundaries.


CI update for the URL-decoding/empty-query-key code head `02b53c6ad41055ac281999429cf19ac3aa63267b`: push run `51933779192` and PR run `51933785639` failed on attempt 2 before steps with `runner_id=0`. Operator-doc head `58eeb4d7648e6601a4e15801ea8ab4451fafde7f` push run `51933884482` failed on attempt 2 with `runner_id=0`; PR run `51933890172` also failed before steps on its first attempt and retry requested. No test code ran on these attempts.


Latest integration/docs-head CI: push run `51933985560` and PR run `51933989933` for head `e716326f8de93e6811f474db7c511cd57b0301c2` both failed before steps with `runner_id=0`; retry attempts have been requested. The earlier operator-doc head runs `51933884482` and `51933890172` also failed on attempt 2 with `runner_id=0`. No tests ran on any of these attempts.


The latest integration/docs-head retries have now completed: push run `51933985560` and PR run `51933989933` both failed on attempt 2 with `runner_id=0` and zero workflow steps. Re-running the jobs did not allocate a runner. The security regression suite therefore remains unexecuted on the latest branch.


## Duplicate JSON-LD object keys — 2026-12-26

First-party JSON-LD parsing now rejects every duplicate object key in the `object_pairs_hook`, before dictionary construction. This prevents ambiguous last-value-wins handling of publication metadata and nested structured data, not only credential-field overwrites. The extractor drops the complete JSON-LD block and associated publication dates. Regression coverage verifies conflicting duplicate `datePublished` keys are not published.

CI for code/test head `7f57c4ed575ea7b631ae5e55e701550c7ad3ec0d`: push run `51934550397` and PR run `51934554587` both failed before workflow steps with `runner_id=0`. No test process ran. The implementation and test are committed, but remain unverified by CI.


Credential detection also inspects provider-controlled JSON object field names, not only field values and exact denylisted names. This prevents a credential assignment or bearer value embedded in an otherwise arbitrary JSON-LD or commercial-observation key from being serialized into research output. Regressions cover both first-party JSON-LD and commercial adapter payloads.


JSON-LD publication metadata now also rejects case-colliding `datePublished` keys. The extractor compares publication-date names case-insensitively, so accepting both `datePublished` and `DATEPUBLISHED` could otherwise publish conflicting dates despite exact duplicate-key rejection. The object-pairs hook now rejects this ambiguity before dictionary construction; a regression verifies the entire block and its dates are omitted.


## Offsite upload version-pinning review — 2026-12-26

Rechecked the previously flagged S3 upload race. The current implementation uses `s3api put-object`, captures the returned concrete `VersionId`, and performs `head-object` with that exact `--version-id`; it verifies the returned version, size, SHA-256 metadata/checksum, encryption and per-object COMPLIANCE retention. `test_offsite_upload_heads_the_exact_version_returned_by_put_object` explicitly asserts that the HEAD request is pinned to the upload response's version. The earlier concern about an unpinned post-upload HEAD is therefore already addressed in the current branch and is not an outstanding code defect. Live bucket/upload/restore drills and IAM review remain outstanding.


CI for code/test head `e645075f16c18ef7eea0291439957806f9c938c4`: push run `51935236091` and PR run `51935242109` both failed on attempt 2 with `runner_id=0` and zero workflow steps. No tests ran. The provider-key and case-colliding publication-date regressions remain committed but unexecuted in GitHub Actions.


CI for expanded nested credential-key regression head `58f788ec6c74e70734c556360c1d134b2bef5966`: push run `51935412946` and PR run `51935415208` completed as failures before any workflow steps; the runner allocation remains `runner_id=0`. No tests executed. The regressions now explicitly cover nested JSON-LD and nested commercial payload keys, but require a functioning runner before acceptance.


Commercial observation validation now rejects mapping keys larger than 64 KiB before normalization or secret-pattern scanning, and a boundary regression covers the oversized-key case. Code/test head `a1647b3ec20480741498c3d66f7cfff101870433` push run `51935533187` and PR run `51935540065` failed initially before runner allocation; attempt 2 has been requested and was queued at the last check. No test result is claimed while the retry is pending.


The bounded-key CI retry completed without runner allocation: runs `51935533187` (push) and `51935540065` (PR) both failed on attempt 2 with `runner_id=0` and zero workflow steps. The new tests remain unexecuted by CI.


First-party and commercial credential-field matching now applies Unicode NFKC compatibility normalization and case folding before separator normalization. This closes compatibility-form bypasses in JSON-LD keys, nested commercial payload keys and URL query parameters. Regressions cover full-width `access_token` spellings in both adapter boundaries.


CI for Unicode NFKC credential-normalization code/test head `6ca2e346e09e7ee9632457f4f23016ef458776fb`: push run `51935766820` and PR run `51935770945` both failed on attempt 2 with `runner_id=0` and zero steps. The Unicode credential-key regressions are committed but have not executed in CI.


Latest Unicode URL-query regression head `0bf22ecb3e9b937fdcb4b9fb99238774c47b0293` now includes a first-party full-width credential parameter case, ensuring NFKC normalization is exercised before DNS resolution/fetch. Push run `51935912045` and PR run `51935916816` initially failed before runner allocation; attempt 2 was queued at the last check. No test result is claimed while these retries are pending.


Credential-material detection now applies Unicode NFKC compatibility normalization to free-text values before scanning, not just to field names. The same detector protects first-party page text, titles, metadata, links and structured JSON-LD strings, as well as commercial observation text, nested values and provenance. Regression cases include full-width credential assignments in page text, publication metadata and commercial observations.


First-party HTML extraction now performs a second credential scan across concatenated text-node fragments before returning page text or title. This catches credential syntax split by markup boundaries (for example, `to<b>ken=…</b>`) that cannot be recognized when each HTML text node is inspected independently. If the joined fragments contain credential-like material, that text/title field is omitted in full. Regression coverage includes ASCII and full-width split forms and confirms ordinary text is preserved.


Commercial provenance review also extended to `company_id`: it is now length-bounded and checked for Unicode-normalized credential material before serialization. Tests cover ASCII and full-width credential assignments in the identifier field.


CI availability remains a release blocker. The previous code/test head `01cc91af8b948e467ac9d29aac7cc25dafba2ca8` failed on retry attempt 2 with `runner_id=0` and zero steps for both push and PR runs. The latest company-identifier code/test head `785ded4aef3312712998f15d56b19833c5404f7a` has push run `51936964309` and PR run `51936969937`; attempt 2 was queued at the last check. No new tests have executed on these heads, so the Unicode value scanning and cross-node/identifier regressions remain unverified by CI.


CI retry escalation update — latest code/test head `fad533bac06931d08ceb32807765f37a3f0028b1`: push run `51937103877` and PR run `51937108548` both failed before executing any workflow steps (`runner_id=0`). A retry has been requested for both. The prior head's runs `51936964309` and `51936969937` also failed on attempt 3 with zero steps. This is consistent with runner provisioning/infrastructure failure, not a pytest assertion result; test status remains unknown until a job actually starts.


The HTML credential-splitting regression now exercises the parser end to end: it splits a credential assignment exactly at the `=` delimiter across separate inline elements in both page title and body text. Neither individual text node contains the complete credential pattern; the post-parse aggregate scan must reject both fields. The fixture includes ASCII and full-width Unicode forms.


Commercial adapter batch validation now caps each company's observation result at 100 records before per-record validation. The expected company identifier is independently length-bounded and checked for Unicode-normalized credential material at the validation boundary. Regression coverage verifies that 101 observations and a credential-bearing expected company ID are rejected.


Latest CI checks for code/test head `d33ae7e48ce3f468533df3a1acaa3cf7b4d40052`: push run `51938219907` and PR run `51938225288` failed on retry attempt 2 with `runner_id=0` and zero workflow steps. The parser-level HTML split-credential regression on preceding head `73405f0afef7d9efb89068af4693d491146c38ff` likewise failed before runner allocation on attempt 2. Neither set of tests has executed in GitHub Actions; CI infrastructure remains an explicit release blocker.


Documentation-head CI status (`4a2928b8f51636d75165b85682d0faed5b38c104`): push run `51938340168` and PR run `51938343128` also failed before runner allocation (`runner_id=0`, zero steps); retries have been requested. The code/test head is `d33ae7e48ce3f468533df3a1acaa3cf7b4d40052`. Neither the latest code/test suite nor the documentation-head workflow has produced an executed test result.


## CI runner provisioning status — 2026-12-26

- Rechecked exact documentation head `62218d1628a866b9c3f76f05c3ac12a769924051`: push run `51938490925` and PR run `51938496159` both failed on retry attempt 2 with `runner_id=0` and zero workflow steps.
- This is a GitHub Actions runner provisioning failure, not a test assertion failure. The workflow job never started; the downloaded job log artifact was unavailable (`BlobNotFound`).
- The latest code/test head remains `d33ae7e48ce3f468533df3a1acaa3cf7b4d40052`; its regression tests have not been executed in the current failing CI sequence.
- Do not report these security changes as CI-verified. Restore runner execution and obtain exact-head push and PR results before treating the gate as passed.


JSON-LD regression coverage now includes full-width Unicode credential assignments, nested credential-bearing values, and bearer-token text. The structured-data parser must discard those JSON-LD blocks before exposing structured data or publication dates. These are regression tests only; CI execution remains blocked by runner provisioning.


First-party JSON-LD parsing now rejects non-standard JSON numeric constants (`NaN`, `Infinity`, `-Infinity`) and numeric values that overflow to non-finite floats (for example `1e999`). The parser uses strict finite-number hooks rather than Python's permissive default JSON extensions. Regression tests assert these blocks are discarded before structured data or publication dates are exposed.


The strict JSON-LD numeric parser also has a positive regression case: ordinary finite fractional and exponent-form numbers remain accepted, while non-standard constants and overflow values are rejected. This guards against turning the security check into an unnecessarily broad rejection of valid JSON-LD.


CI status for strict JSON-LD numeric parsing: code/test head `b43df157a0f15cd1068aba4903dffa7eb6bb9e1c` push run `51939974604` and PR run `51939982007` both failed on attempt 1 before runner allocation (`runner_id=0`, zero steps). A retry of each is queued as attempt 2. The latest docs head is `7fe034a2a26901a66d7a244834d021085805761d`. No test execution result is available yet; this remains a release blocker.


## Reviewer authorization registry foundation — 2026-12-26

- Added SQLite tables for stable OIDC reviewer identities keyed by `(issuer, subject)`, with explicit enabled state and separately stored capability grants.
- Added a read-only repository lookup. It does not provision identities, trust token roles as local grants, or expose review mutation routes.
- Wired the lookup contract into the fail-closed authorization helper, including tenant binding and current capability checks.
- Added registry tests for provisioned/unprovisioned/disabled identities, malformed identity keys, capability denial, immediate grant revocation, database constraints, and tenant mismatch. Entra client GUID comparison is normalized case-insensitively.
- Latest implementation head: `8ffbc8df5decc39c8a7b5647f1957f48050c4399` (includes later audit-outbox and operation-policy tests); these tests are **not verified as executed**.
- Remaining reviewer blockers: authenticated administrative provisioning/revocation, operation-to-capability policy, separation of duties, transactional audit outbox, independent immutable audit acknowledgement, HTTP integration, real tenant configuration, and independent security review. Production review mutations remain disabled.


## Transactional audit outbox foundation — 2026-12-26

- Added immutable `audit_outbox_events` payload records with canonical JSON and SHA-256 digest, plus separate mutable delivery state.
- Added a repository insertion primitive that accepts the caller's existing SQLite connection; protected state changes can therefore insert their audit event and delivery row in the same transaction.
- Added tests for payload hashing, immutable event rows, mutable delivery bookkeeping, rollback atomicity, and rejection of non-finite JSON values.
- This is a foundation only: no protected review mutation currently calls the helper, no delivery worker or lease/retry protocol is wired, and no independent sink has acknowledged an event. Do not treat the external audit gate as passed.
- Latest implementation head after this work: `6209427082d499677921396a6acd23756db707c3`. Tests have not been executed successfully in CI.


## Audit delivery and operation policy hardening — 2026-12-26

- Added atomic batch leasing using SQLite `BEGIN IMMEDIATE`, preventing two workers from claiming the same ready event at once.
- Expired leases can be reclaimed; acknowledgement and retry require the current worker's live lease.
- Added bounded dead-letter transitions, with sanitized error-code identifiers rather than provider exception text.
- Added a fixed operation-to-capability allowlist. Unknown operation names fail closed; routes must authorize a declared operation rather than accepting a capability from user input.
- Regression tests cover exclusive claims, lease expiry/reclaim, stale-worker denial, retry scheduling, dead-letter limits, and fixed operation mapping.
- These tests are committed but not executed in a functioning CI run. The delivery worker, external sink client, protected-route wiring, and independent sink proof remain outstanding.


## Maker-checker policy foundation — 2026-12-26

- Added a closed operation identifier allowlist mapped to fixed least-privilege capabilities.
- Added a distinct-maker check based on stable `(issuer, subject)` identities; a reviewer cannot approve their own action.
- Added tests for allowed and denied operation mappings, unknown operation rejection, self-approval denial, and malformed maker identity.
- Route and persistence integration remains outstanding: maker identity must be recorded at action creation and the independent-review helper called on approval. This policy alone does not enable any production review action.
- Current code/documentation head before this note: `5efdc92531e1eb62295c416e4c9b01cf50eb6d84`. Tests remain unverified pending a workflow that actually starts steps.


## Entra tenant authority canonicalization — 2026-12-26

Static review found that uppercase tenant GUID configuration was validated but retained in the derived issuer and JWKS URLs. The GUID is now canonicalized to lowercase before constructing both URLs, and header mapping validation occurs before reading JWT header fields. Regression coverage asserts canonical issuer/JWKS values for uppercase GUID input. This code and test are committed at `33edaefb7dbba6dc91e6c6a892235c21cab99a2a`; no CI run has yet been returned for that exact head, so execution remains unverified.


## Outbox delivery constraints and Entra regression fixture correction — 2026-12-26

- Delivery rows now have a database-enforced state machine; acknowledged and dead-letter records cannot be reopened or deleted.
- Retry, acknowledgement, and dead-letter operations require the current worker's unexpired lease. Claiming remains serialized under `BEGIN IMMEDIATE`.
- Audit event metadata and payload sizes are bounded; sink receipts are length-bounded and reject control characters.
- Corrected the Entra tenant normalization regression to use alphabetic hexadecimal GUID characters, so the uppercase-to-lowercase test now exercises a real change.
- Added regression coverage for terminal delivery immutability, oversized payloads, and oversized sink receipts.
- Current code/test head: `2ca8d41e40262c2752fd4cdd23935ad118bd705a`. No workflow run has been returned for this exact SHA; tests are not claimed as executed.
## Reviewer idempotency foundation — 2026-12-26

- Added immutable request reservations scoped to stable reviewer `(issuer, subject)` and a bounded idempotency key.
- Canonical request JSON is SHA-256 bound; reusing the same key with a changed payload raises a conflict.
- Added immutable result records so a retry can return the original response instead of creating a duplicate review.
- Reservation and result helpers accept the caller's transaction connection, allowing them to commit or roll back with the protected decision.
- Regression tests cover same-payload replay, altered-payload conflict, principal scoping, immutable request/result rows, and transaction rollback.
- This is still an integration primitive: no HTTP handler currently requires the key, no protected mutation uses the helper, and no optimistic version check is wired. Do not treat replay protection as operationally complete.
- Current code/test head: `be7978284ee39f4ec54a077f6bb8f2b854a60ab6`; tests are awaiting a successful exact-head CI run.

## Reviewer administration and audit delivery hardening — 2026-12-26

- Added maker-checker reviewer provisioning and revocation service functions. Provisioning constrains grants to the fixed operation capability allowlist; both the requesting maker and checking administrator must be enabled same-tenant principals with the reviewer-administration capability. The target cannot be either administrator. Revocation disables the principal and removes its grants atomically with an audit outbox event.
- Added regression fixtures and tests for distinct requester/checker/target identities, authorized maker and checker, idempotent provisioning, grant validation, revocation, and tenant mismatch.
- Static review found an off-by-one in the audit worker's claimed attempt count: the selected row exposed the pre-increment count even though the lease claim incremented the database count. The projection now reports the count including the current lease, and a regression test asserts the value.
- The Entra verifier now rejects authorization lookup records whose issuer or subject does not exactly match the authenticated principal. Maker-checker authorization also verifies the maker is currently enabled, same-tenant, and holds the operation's required capability.
- Latest implementation head for these changes: `d29bae5483f2dc299270947ebb27e5f842d96876`.
- CI remains unverified. The most recent run for the preceding head, run `2924`, completed with a failed pytest job that exposed no steps and no downloadable logs; rerunning it produced another empty failed job. No workflow run has yet been returned for the current head. This is not evidence that the tests passed or that pytest itself failed.
- Remaining blockers include first-administrator bootstrap, HTTP/API integration, wiring all existing legacy review mutation paths through the protected transaction boundary, live Entra tenant/app configuration, independent AWS account/bucket/KMS/OIDC setup, real sink delivery and restore drill, operational alerting/runbooks, prospect shadow trials, and independent security approval. No production review mutation is enabled.

## CI and maker-checker provenance review — 2026-12-26

- Added negative tests for disabled, cross-tenant, and unavailable maker registry records, including non-disclosure of lookup errors.
- A further security review identified an important limitation in the reviewer administration service: the checker currently supplies the maker's stable identity as a function argument. Although the registry confirms that identity is enabled and holds the capability, the service does not yet prove that the maker independently created an authenticated request. The implementation is therefore a policy/transaction foundation, not a complete two-person approval workflow. A persisted immutable pending request created by the authenticated maker and independently approved by the checker is still required.
- Latest documentation/code head: `0395497c5a91bdbae7fe9dfb95362508427fb0ad`.
- No CI run was returned for this exact head. Earlier run `2924` and its retry completed with empty job-step lists and unavailable logs. No passing test result is claimed.
- Production remains blocked on authenticated maker-request provenance, secure first-admin bootstrap, HTTP/API integration, wiring legacy mutations through the transaction boundary, real Entra configuration, real independent AWS audit resources and live delivery/restore, monitoring/runbooks, shadow trials, and independent security sign-off.

## Authenticated reviewer administration request workflow — 2026-12-26

- Added `reviewer_admin_requests`, which stores the authenticated maker's stable issuer/subject, tenant, requested action, target, capabilities, notes, and immutable creation time. Only the decision fields may transition once from PENDING to APPROVED or REJECTED; request payloads cannot be edited or deleted.
- Added `create_reviewer_admin_request`: the maker must be an enabled same-tenant reviewer with the current reviewer-administration capability. Creating a request does not alter any reviewer grants and is idempotent with an audit-outbox event.
- Added `decide_reviewer_admin_request`: a different authenticated checker must independently hold the same administration capability. The persisted maker identity and request payload are rechecked inside the protected transaction. Approval applies provisioning or revocation, records the checker and decision, and writes the audit event atomically. Rejection leaves the target unchanged.
- Disabled the prior direct provisioning/revocation service functions because they accepted a caller-supplied maker identity without proving an authenticated maker request.
- Added tests for pending request immutability, maker/checker separation, grant creation, revocation, rejection, repeated decisions, idempotency, and fail-closed authorization. These tests have **not yet been executed or verified**.
- Latest implementation head: `d96f685fa356d4bb7d68ec777fad236de37db8fa`. No push workflow run was returned for this exact SHA. The Actions workflow is configured for `build/**`, but the GitHub integration has not returned a run that can execute or report the test suite. No passing test result is claimed.
- Remaining blockers: secure first-administrator bootstrap; HTTP/API endpoints and authenticated session/request binding; migration of all legacy review mutation paths to the protected transaction boundary; real Entra configuration; independent AWS audit account/bucket/KMS/OIDC provisioning and live delivery/restore; operational alerting/runbooks; shadow trials; and independent security approval.

## Reviewer request workflow follow-up — 2026-12-26

- Hardened replay semantics: a repeated maker request now returns the current persisted decision status rather than a stale PENDING response. A repeated checker decision by the same checker and idempotency key returns the original immutable result without writing another audit event. A different checker cannot decide an already-decided request.
- Added a revocation integration test proving that reviewer disablement and grant removal happen only after an independently approved persisted request.
- Replaced the obsolete maker-provenance warning in the Entra authentication guide with the implemented persisted request workflow description.
- Latest code/documentation head: `d6498889c645e973c5da8b78949c81d574624d6f`. The GitHub Actions API currently returns no push or pull_request run for this exact SHA. The tests remain unexecuted/unverified through available GitHub evidence.

