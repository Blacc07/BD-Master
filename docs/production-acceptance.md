# Production acceptance gates

This checklist distinguishes automated test coverage from verified operational
readiness. A green unit-test run alone is not a production release.

## Current status

| Gate | Status | Evidence / remaining work |
|---|---|---|
| Regression suite and state crypto | PASS ON EXACT INTEGRATION PR HEAD | PR CI run [#4317](https://github.com/Blacc07/BD-Master/actions/runs/52103483751) on `d111a0cd0b928c7eb3ffd29b6916dcb5b6a1b8b0`: **1,187 passed**, and the GPG AES-256 encryption/decryption byte-for-byte round-trip plus SQLite integrity check succeeded. The preceding code-bearing head `223f4fc` also passed in run #4312. This is a CI cryptographic check, not a production-state restore drill. Separate-target restore, wrong-key rejection, live-source smoke tests and genuine-prospect trials remain pending. |
| Authenticated reviewer API | IMPLEMENTED; HOST/IDENTITY CONFIGURATION AND OPERATIONAL ACCEPTANCE PENDING | Entra single-tenant token verification, live reviewer registry, operation capabilities, maker/checker requests, transactional idempotency and audit outbox are implemented. The API exposes authenticated company-scoped first-party verification queues and protected mutation requests. Deployment templates and runbook exist; no tenant/app registration, host, TLS ingress, production DB restore, bootstrap, remote immutable audit sink, or canary has been configured or verified. |
| Pipeline separation | PASS in automated tests | Each pipeline has independent hard checks, metric dimensions, evidence claims, and submissions. |
| Candidate/evidence separation | PASS in current design | RSS, first-party research, new-domain, JSON-LD identity, and external-corroboration candidates remain unreviewed and non-qualifying. Explicit analyst approval is required to onboard a new company; the resulting pipeline opportunity starts `REVIEW_REQUIRED`. |
| Stale evidence and metric handling | PASS in automated tests | Stale facts are excluded; a later ineligible decision supersedes an earlier eligible submission. |
| Scheduled error visibility | PASS in PR #42 | `evaluate-ready --fail-on-error` exits non-zero when any company/pipeline evaluation fails. |
| Git data hygiene | PASS on main | Plaintext SQLite is not committed to Git; the workflow stores only GPG/AES-256 ciphertext on a separate private state branch. |
| SQLite state integrity guards | PASS IN CI; OPERATIONAL WORKFLOW TEST PENDING | PR #51 verifies restored state before use, checks integrity after discovery/qualification, and decrypts/byte-compares/rechecks the artifact before publication. A manual `main` workflow run and second-run restore are still required. |
| Persistent encrypted state | IMPLEMENTED; ADMIN CONFIGURATION AND OPERATIONAL TEST PENDING | PR #51 binds `daily-discovery` to the `production-state` GitHub Actions environment and reads only the environment secret `BD_MASTER_PRODUCTION_STATE_KEY`. Before any production-state dispatch, pre-create that environment, restrict deployment branches to `main` only, configure the key as an environment secret, and ensure no repository-level secret with that name exists. The in-file branch guard is defense-in-depth, not the credential trust boundary. Follow [`docs/encrypted-state-restore-drill.md`](encrypted-state-restore-drill.md), verify two consecutive runs, perform a separate-target restore and establish an independent off-site backup. This is an encrypted SQLite pilot, not a managed database. |
| Live public-source smoke test | PENDING | Manual-only `live-smoke` workflow validates configured RSS/Atom feeds and runs both discovery pipelines in dry-run mode. It must be run after the workflow is present on the default branch. |
| Real-prospect end-to-end trial | PENDING | Follow [`docs/real-prospect-shadow-trial.md`](real-prospect-shadow-trial.md) using one genuine prospect per pipeline in an isolated database. Verify identity, every hard gate, all required metrics, decision provenance, dedupe and internal submission behavior. No synthetic company may count as this trial. |
| Approved-company research queue | PASS in automated tests | Analyst-approved `REVIEW_REQUIRED` opportunities are automatically queued for their first pipeline-specific homepage assessment on the next cycle, even without a fresh RSS mention. HFT and crypto-payment queues are isolated; already assessed opportunities leave the initial-research queue. |
| Three-service revenue prospect queue | IMPLEMENTED IN PR #56; EXACT-HEAD CI AND SHADOW TRIAL PENDING | Three sellable service lines map to four opportunity types: HFT, market making, CEX/DEX liquidity and crypto-payment integration. HFT/market-making buyer matching is driven by explicit partner requests or HFT infrastructure hiring, not a requirement that the prospect already operates the service. Identity-verified, fresh, source-attributed reviewed evidence drives separate stable opportunity IDs, service-fit scores and audit records. The CLI exports one CRM row per opportunity type and can research one same-site team page for up to ten companies, storing only unreviewed public contact candidates. The daily-discovery workflow builds the queue, runs bounded contact research and publishes the CRM artifact. Outreach remains disabled. |
| HFT multi-day market-context trend | PASS IN AUTOMATED TESTS; CONTEXT ONLY | PR #52 adds a CLI report for repeated attributed-symbol snapshots. It requires three distinct UTC days across at least 48 hours, uses a seven-day lookback and 48-hour latest-data freshness, rejects mixed symbols and unverified attribution, and isolates stale/malformed records. It reports exchange context only and cannot establish company activity or generate commercial metrics. |
| Explicit HFT article review workflow | PASS IN AUTOMATED TESTS; ANALYST CONTROLLED | PR #55 adds one-time immutable approval/rejection for fresh HFT article candidates. Approval requires analyst attestation of exact company attribution, claim-level attribution of the selected excerpt, and independent publisher ownership/editorial control, plus a reviewer-supplied score/method/confidence and valid publication date. It atomically creates HFT-scoped reviewed evidence, a commercial metric and audit record; stale, affiliated, same-publisher and duplicate candidates are blocked. |
| HFT external article corroboration | PASS IN AUTOMATED TESTS; NOT QUALIFICATION-READY | PR #52 adds bounded linked-article fetching, exact company attribution, 90-day freshness, explicit HFT activity phrase checks, publisher/duplicate-content warnings, immutable audit storage, CLI and run-cycle integration. **477 tests passed** on PR #52 head `7f1fb60c9889b43970f04b7549220b955622ce9e` in push CI; the PR-event run against the current #50 base remains unverified. Results remain unreviewed and non-qualifying; editorial independence and current trading activity are not certified. |
| Crypto-payment metric claim review | PASS IN AUTOMATED TESTS; ANALYST CONTROLLED | PR #53 hardens first-party numeric claim extraction and reporting-period matching; PR #54 adds one-time immutable approval/rejection. Approval requires an explicit reporting period and reviewer-supplied score, method, confidence and observation timestamp; it atomically creates crypto-payment evidence and a reviewed metric. Raw amounts are never converted into scores. |
| First-party verification evidence review | PASS IN AUTOMATED TESTS; ANALYST CONTROLLED | PR #56 adds a one-time review of fresh official-domain assessments for both pipelines. A reviewer confirms exact company identity and claim-level attribution; approval atomically promotes only the verified pipeline claims into evidence and writes an immutable review/audit record. It creates no commercial metrics or qualification decision. |
| Autonomous evidence verification | PARTIAL; NOT QUALIFICATION-READY | PR #50 adds deterministic first-party domain/identity/freshness/wording assessments and persists them as immutable, UNREVIEWED, non-qualifying audit records. PR #52 adds bounded HFT external-article attribution, freshness, wording and publisher-relationship candidates with immutable storage. These establish provenance and candidate corroboration, not truth or certified editorial independence. No automated promotion into qualification evidence or commercial metrics is allowed; qualification still consumes explicitly reviewed evidence and metrics only. |
| Default-branch deployment | PASS | PR #45 is merged into `main`; the default-branch regression run passed. Workflows remain manual-only until the durable database and live acceptance gates pass. |

## Current integration branch — 2026-12-27

PR #56 is the umbrella integration PR on `build/first-party-verification-review`, targeting `main`. Current integration PR head at this acceptance review: `d111a0cd0b928c7eb3ffd29b6916dcb5b6a1b8b0` (documentation follow-up; exact-head PR CI run #4317 passed). Latest code-bearing head `223f4fc62328bed35a51a739d04f284b0082e8e4` passed run #4312. PR #56 remains open, draft and unmerged.

Recent reviewer-security implementation on this branch:
- Entra RS256/JWKS token validation, single-tenant issuer/audience checks, client allowlisting, required app role and authentication context.
- Reviewer registry, immutable fixed operation-to-capability policy, two-person one-time administrator bootstrap with no-echo interactive token entry and shared pre-bootstrap restored-database validation, bounded Entra subject identifiers, persisted maker-checker requests, checker-owned approval notes for reviewer access administration, and snapshot-consistent live authorization for pending-review queues.
- Bounded WSGI reviewer API with strict JSON parsing, duplicate-key/non-finite-number rejection including exponent overflow, ASCII decimal content-length validation, request-size limits, bearer authentication, principal-scoped 16–128 character idempotency keys aligned with the database contract, explicit runtime activation guard, and normalized absolute database-path checks rejecting symlinked/hard-linked SQLite files and sidecars. Startup requires an existing private restored database in a service-owned non-writable directory, runs SQLite quick-check and foreign-key validation, and refuses to create an empty production state.
- Protected signal review/promotion, public-contact review, first-party verification review, HFT independent-evidence review, HFT external-corroboration review, evidence creation and reviewed metric services. Maker-checker authorization now rejects read-only operations, and regression tests prevent duplicate or policy-unmapped persisted operation schemas.
- First-party and HFT external-corroboration evidence publication, immutable review decision, idempotency response and audit-outbox event now share one SQLite transaction. HFT corroboration maker requests enforce publisher independence, company attribution, publication freshness, allowed claim/metric pairing and reviewer-supplied metric method/score/confidence. Protected evidence and signal-promotion paths reject signed/credential-bearing source URLs before request or audit persistence. Audit outbox records include validated client ID, authentication context and a SHA-256 token fingerprint; raw access tokens are never persisted.
- CLI human-review mutation commands fail closed; legacy repository actor-string methods remain a migration blocker and must not be exposed by production routes.
- Added disabled-by-default systemd and Nginx deployment templates plus a host deployment runbook covering protected state restoration, no-echo two-person bootstrap, activation, rollback and monitoring. Templates only; they have not been installed or validated on a production host.
- Updated reviewer mutation inventory, API architecture and HFT corroboration operating documentation.

**CI status (2026-12-27):** Exact current integration head `1698898828b0056f3f3e0317edebb49b17b1a938` has push run #3735 (`52073786056`) and PR run #3736 (`52073791728`). Both were rerun (attempt 3) and both again failed before any workflow step: job `runner_id=0`, empty `steps`, and no retrievable job logs. This is consistent with GitHub hosted-runner allocation failure, not a pytest failure; however, no pytest execution or pass is established for this head. The workflow definition itself requests `ubuntu-latest`, Python 3.11, editable dev install, full `pytest`, and a GPG/AES-256 round-trip. An administrator must investigate Actions policy, hosted-runner availability/usage limits, concurrency and billing/plan restrictions; rerun once a runner can be allocated. Historical green runs do not verify this head.

**Operational acceptance remains pending:** real Entra tenant/app registration and Conditional Access/MFA configuration; production TLS proxy and service identity; retirement or blocking of all remaining direct repository mutation paths; independent S3 Object Lock audit sink configuration and live acknowledgement drill; protected production-state environment/secret; real upload/download/decrypt/restore and application reconciliation; live-source smoke test; real-prospect shadow trials for both pipelines; monitoring/runbook verification; successful full CI on the exact release head; independent security review and operational sign-off. No production workflow or schedule has been activated.

## Safe live smoke test

After the workflow is integrated into the default branch, manually run
**Actions → live-smoke → Run workflow**. It:

1. Runs the regression suite.
2. Checks live enabled RSS/Atom endpoints.
3. Runs the dual-pipeline discovery cycle in dry-run mode against a temporary
   database.
4. Uploads a short-lived report artifact.

The live smoke test does not persist prospects, create decisions, send
outreach, trade, or move funds. The manual `daily-discovery` workflow additionally
requires the pre-configured `production-state` environment and its
`BD_MASTER_PRODUCTION_STATE_KEY` environment secret; do not create a
repository-level secret with that name. A successful feed smoke test proves
source availability, not that real prospects qualify.

## Release rule

Do not call BD Master production-ready until all NOT YET PASS and PENDING
gates above have passing evidence, a durable database and restore procedure
are configured, the latest PR #50 changes and required dependency chain are
integrated and validated on `main`, and both pipelines pass real-prospect
end-to-end acceptance. Do not lower thresholds to manufacture a passing result.


## Analyst identity gate

Legacy CLI commands that create or change human review state now fail closed before invoking actor-string repository methods. A local GitHub CLI login is not accepted as a production reviewer identity. The supported protected review entry point is the Entra-authenticated WSGI API; direct repository calls remain privileged internal interfaces and must not be exposed to analysts or network clients.

## Production reviewer authorization architecture

The service-level design and threat boundaries are documented in [reviewer-authorization-architecture.md](reviewer-authorization-architecture.md). PR #56 now includes the Entra token verifier, WSGI API, reviewer registry/bootstrap, fixed operation policy, persisted maker-checker request workflow, protected mutation services, idempotency and transactional audit outbox. It is not a deployed production service: real tenant and Conditional Access configuration, TLS proxy/service identity, direct-method retirement, independent audit-sink provisioning and live acknowledgement/restore drills, exact-head CI, end-to-end acceptance and independent security review remain blockers. Issue #58 remains a release blocker.


## Encrypted-state PR reconciliation

The integrity implementation from PR #51 has been integrated into the umbrella branch: `src/bd_master/database/integrity.py`, `scripts/verify_sqlite_state.py`, and regression tests for structural integrity, foreign-key violations, corruption, symlink rejection, connection failures, and workflow ordering. The integrated `daily-discovery` workflow now checks restored state before discovery, checks state after qualification, then decrypts the new ciphertext, compares it byte-for-byte with the source snapshot, checks the decrypted copy, and only then publishes the state branch. Workflow-level permissions remain read-only by default; write access is job-scoped; the job is main-gated and uses the `production-state` environment secret. These checks are CI-validated only; live restore drills, environment configuration and independent backup remain pending.

## Historical implementation snapshots

The dated implementation snapshots below are retained as an audit trail. Their head SHAs, test counts, and statements of what was "latest" describe the repository at those earlier points in time and are superseded by the current status and current integration branch sections above. Do not use these historical entries as current release evidence.

## Latest verified snapshot — 2026-12-25

The current umbrella integration head is `5e1a8d45b7340ef8e8e318d9d5266fc02accf249`
on `build/first-party-verification-review` (PR #56, still draft and unmerged).
The exact head has fresh successful GitHub Actions checks:

- Push run [51565007068](https://github.com/Blacc07/BD-Master/actions/runs/51565007068): **533 tests passed**; GPG/AES-256 state-encryption round-trip passed.
- Main-targeted pull-request run [51565014739](https://github.com/Blacc07/BD-Master/actions/runs/51565014739): **533 tests passed**; GPG/AES-256 state-encryption round-trip passed.

The independent encrypted-state PR #51 remains open and unmerged. Its exact head
`e5a7e6a090d2219b9ac06d0c7ad56b891ba68571` passed push run
[51563469617](https://github.com/Blacc07/BD-Master/actions/runs/51563469617)
and pull-request run
[51563476694](https://github.com/Blacc07/BD-Master/actions/runs/51563476694),
with **343 tests passed** in each run and the GPG/AES-256 round-trip successful.

These are CI results, not live operational acceptance. The production reviewer
authorization boundary remains blocked by [issue #58](https://github.com/Blacc07/BD-Master/issues/58):
a provider-backed review service, per-decision role authorization, idempotency /
replay protection, service-only database writes, and an independently administered
audit sink are not implemented. The provider, audience, MFA/authentication-context
policy, reviewer-role ownership, and audit destination require an administrator
security decision before that service can be safely configured.

Still pending: independent security review; protected `production-state`
environment and environment-scoped key verification; two-run, separate-target,
wrong-key and off-site backup restore drills; manual live-source smoke test; and
real-prospect shadow trials for both pipelines. No production-state workflow was
dispatched and no schedule was enabled for this validation.


## Umbrella branch recovery-security snapshot — 2026-12-25

Current integration PR: #56, branch `build/first-party-verification-review`, still open, draft and unmerged. Latest head: `43f3d41c1d30e3c9959af592e765be88aff2a260`.

- Push CI run #1700 on the latest documentation head passed **682 tests** and the GPG AES-256 state-encryption round-trip.
- PR CI run #1699 on code/runbook head `51a4d1c03b388906d4ad26e6f63290e3a370f9da` passed **686 tests** and the same round-trip. These event runs are recorded independently; no test-count equivalence is assumed.
- Backup, encrypted backup, encrypted restore and off-site download publication now flush completed artifacts and destination directories; off-site upload/download paths reject symlinked parent components and use anchored directory/file descriptors.
- The S3 read-only protection preflight and CLI require bucket versioning and default Object Lock COMPLIANCE retention of at least 30 days. This is a check implemented and tested with mocked CLI responses, not evidence of an actual configured bucket.

**Operational status remains NOT ACCEPTED.** The repository owner must still configure and verify the protected production-state environment and secret, run two consecutive manual state-workflow runs, perform a separate-target restore and wrong-key test, provision/verify an independent private S3 bucket and workload identity, and complete an actual off-site download/decrypt/restore/application-reconciliation drill. The real-prospect shadow trials, live-source smoke test, monitoring/runbook verification, and production reviewer authorization service tracked by issue #58 also remain open. No schedule, production workflow, outreach, or external action was activated by this work.


## Latest backup/recovery implementation snapshot — 2026-12-25

PR #56 remains open, draft and unmerged. Exact head `5af90bcf62bfaa9e49f5a5ab7f16f6165f7a96d9` passed:

- Push run #1734: **689 tests passed**; GPG AES-256 state-encryption round-trip passed.
- PR run #1735: **693 tests passed**; GPG AES-256 state-encryption round-trip passed.

The current backup implementation includes anchored no-follow paths for SQLite backup/restore, off-site S3 upload/download and retention pruning; artifact and directory fsync before/after publication; per-object S3 COMPLIANCE retention verification; and a read-only bucket versioning/Object Lock preflight CLI. The retention race test confirms changed file identities are skipped before deletion.

These are automated code checks and mocked AWS CLI responses. Operational acceptance remains pending: protected GitHub Actions environment/secret configuration; two consecutive manual state-workflow runs; a separate-target and wrong-key restore drill; a real private S3 bucket with versioning, COMPLIANCE retention, workload identity and audit controls; a real upload/download/decrypt/restore and application-level reconciliation drill; live-source smoke testing; real-prospect shadow trials; monitoring/runbook verification; and the production reviewer authorization service in issue #58. No schedule or production activation was enabled.


## Protected S3 object recovery checks — 2026-12-25

Exact current PR #56 head `44a6f822a8543c151c2f7a6468ebe625528ad90f` passed push run #1786 (**693 tests**) and PR run #1787 (**697 tests**); both passed the GPG AES-256 state-encryption round-trip.

The S3 path now checks bucket versioning and default COMPLIANCE retention before upload, verifies each uploaded object's COMPLIANCE mode and retention interval against S3 LastModified, and applies the same per-object retention checks before download. Download publication is anchored, integrity-verified and fsynced. The CLI exposes a minimum-retention parameter but enforces a hard floor of 30 days.

All S3 checks in CI use mocked AWS CLI responses. Actual bucket setup, workload identity, bucket versioning/Object Lock policy, object upload/download, decryption, separate-target restore, and application reconciliation remain unverified and must be completed by the repository owner before Gate 3. Production reviewer authorization (issue #58), real-prospect shadow trials, live-source smoke testing, monitoring and protected runtime configuration also remain open. PR #56 remains draft/unmerged; no production workflow or schedule was activated.


## Real-SQLite idempotent replay acceptance — 2026-12-25

The complete reviewed dual-pipeline acceptance cycle now runs twice against the same SQLite database; the second execution must not duplicate submissions or identity-match candidates. Exact head `13b84a21687424ac126718986d83898d4c41a17f` passed push run #1790 (**693 tests**) and PR run #1791 (**697 tests**), both with GPG AES-256 state-encryption round-trip.

This closes the automated idempotent-replay test item for the seeded acceptance path. Negative/stale/conflicting end-to-end scenarios still need broader integrated coverage, and real-prospect shadow trials remain a separate operational requirement.


## Latest exact-head verification — 2026-12-25

Current PR #56 head `14e43b92f7ef141c23b07c1e7cd9f3e9b56a11c5` passed push run #1798 (**694 tests**) and PR run #1799 (**698 tests**), both including the GPG AES-256 state-encryption round-trip. Malformed S3 metadata response shapes now fail closed and are covered by regression tests.

PR #56 remains open, draft and unmerged. Operational Gate 3 remains unpassed: there is no verified protected S3 bucket, no live upload/download/decrypt/restore drill, no application-level recovery reconciliation, and no production reviewer service. The seeded idempotent replay is tested; real-prospect shadow trials and broader negative/stale/conflicting end-to-end acceptance remain open. Scheduled execution and production activation remain disabled.


## Version-pinned S3 restore verification — 2026-12-25

Exact PR #56 head `a946b2558322b6022ff0cd759e1b4b060d9f4ed6` passed push run #1816 (**695 tests**) and PR run #1817 (**699 tests**); both passed the GPG AES-256 state-encryption round-trip. The downloader now rejects null VersionId objects, retrieves the exact version checked by HEAD, and verifies the returned VersionId before publishing.

This remains mocked S3 verification. Actual bucket versioning/Object Lock, workload identity, live upload/download/decrypt, separate-target restore and application-level reconciliation are still required. PR #56 remains open/draft/unmerged; no production activation or schedule was enabled.


## Final exact-head S3 object-version verification — 2026-12-25

Current PR #56 head `484be2fdc9da4413a517075159566a90ee9ec92a` passed push run #1828 (**696 tests**) and PR run #1829 (**700 tests**), both with GPG AES-256 state-encryption round-trip. Upload now requires and reports a non-null VersionId; download pins retrieval to the exact HEAD-verified VersionId and verifies the GET response before publication.

Operational Gate 3 remains open: mocked AWS tests do not prove a real protected bucket, credentials, object retention, off-host restore or application reconciliation. The production reviewer service (issue #58), real-prospect shadow trials, broader negative/stale/conflicting end-to-end acceptance, monitoring and protected production-state configuration remain blockers. PR #56 remains draft and unmerged; no production activation or schedule was enabled.


## S3 version-race and manual workflow safeguards — 2026-12-25

The S3 downloader now has a regression test proving that a changed VersionId between HEAD and GET is rejected without publishing a file. Live-smoke and feed-health workflow-security tests ensure both remain manual-only; live-smoke remains dry-run and uses a runner-temporary database. Exact head `be8daef65f06f5bc786ac186a1db91091ba941a6` passed push run #1836 (**699 tests**) and PR run #1837 (**703 tests**), both with GPG AES-256 state-encryption round-trip.

These safeguards do not close operational Gate 3: no live smoke workflow was dispatched, no S3 bucket was configured or used, and no real recovery drill or reviewer authorization service was performed.


- First-party link discovery rejects credential-like hrefs and labels after up to three rounds of percent-decoding; tests include encoded and multiply encoded forms.
- First-party and commercial free-text credential detectors reject non-empty short assignments as well as longer token/key values; new short-value regressions remain unexecuted.


- First-party official-page URLs and commercial source URLs now apply up to three rounds of percent-decoding before checking credential assignments and encoded controls. Added double-encoded credential and control-character regressions; latest tests are committed but not executed.


- Source URL validators fail closed when percent-encoding remains decodable after three rounds; link discovery omits hrefs with excessive nested encoding. Regression cases cover four-level encoded credentials.


- Commercial free-text credential detection now matches first-party detection for spaced, underscored and hyphenated credential labels; short `api key` and `access token` assignment regressions are included.


- JSON-LD structured-data extraction now inspects decoded Unicode-escaped keys and nested strings under a 10,000-node bound, omitting malformed, over-bound or credential-contaminated blocks and their publication dates. Unicode-escape regression tests are committed but unexecuted.


- Credential-key normalization now collapses repeated underscores as well as spaces/hyphens across decoded JSON-LD, commercial mapping payloads and source URL query parameters; regressions include Unicode-escaped `access__token` and nested `api___key`.


- JSON-LD parsing rejects credential-bearing duplicate object keys before key collapse, including Unicode-escaped assignment values; a duplicate-key regression is included.


- A regression now asserts first-party and commercial free-text credential detectors remain byte-for-byte identical, preventing future policy drift.


- The credential denylist now also rejects compact key spellings (for example, `clientsecret` and `accesstoken`), including empty-valued URL parameters and Unicode-escaped JSON-LD keys.


- Credential policy parity regression now checks free-text regex identity and exact equality of JSON-LD field, first-party URL query and commercial URL/payload denylist sets.


- First-party and commercial URL validators now parse query/fragment keys from the bounded decoded URL, catching encoded credential key names even when their values are empty.


- First-party JSON-LD now rejects all duplicate object keys before dictionary construction, with a regression proving conflicting duplicate publication dates are omitted.
- Latest CI runs `51934550397` (push) and `51934554587` (PR) failed before steps with `runner_id=0`; this code/test head has not been executed by CI.


JSON-LD publication metadata now also rejects case-colliding `datePublished` keys. The extractor compares publication-date names case-insensitively, so accepting both `datePublished` and `DATEPUBLISHED` could otherwise publish conflicting dates despite exact duplicate-key rejection. The object-pairs hook now rejects this ambiguity before dictionary construction; a regression verifies the entire block and its dates are omitted.

## Reviewer-security implementation update — 2026-12-26

The umbrella branch has advanced beyond the architecture-only stage, but the
reviewer authorization gate remains **PARTIAL / NOT ACCEPTED**.

Implemented foundations:
- Microsoft Entra v2 access-token verification with exact tenant issuer/audience,
  RS256/JWKS validation, required application role and authentication context.
- Stable `(issuer, subject)` reviewer registry and read-only live capability lookup.
- Closed operation-to-capability mapping and a maker-checker self-approval guard.
- Immutable audit-outbox payloads, canonical JSON/SHA-256, transaction-scoped
  insertion primitive, worker lease/reclaim/retry/acknowledgement/dead-letter
  operations, and database-enforced terminal delivery state.

Still outstanding:
- A deployed HTTP review service and server-only production database access.
- Authenticated administrator provisioning/revocation and reviewed role lifecycle.
- Integration of operation policy, maker-checker checks, and transactional outbox
  into every protected state mutation.
- A real independent audit sink, delivery worker, acknowledgement policy,
  retention controls, monitoring, and isolated audit restore drill.
- Idempotency keys, request-digest replay protection, and optimistic concurrency
  on protected review mutations.
- Real Entra tenant/app registration, Conditional Access/MFA/authentication
  context and client/app-role assignments.
- End-to-end HTTP/adversarial tests, successful exact-head CI, independent
  security review, and operational owner approval.

The current code/test head is `2ca8d41e40262c2752fd4cdd23935ad118bd705a`.
No successful CI execution is established for it. Production review mutations
remain disabled.


## Authoritative owner handoff — 2026-12-27

See [production-owner-handoff.md](production-owner-handoff.md) for the concrete owner-by-owner inputs, exact Entra variable contract, provider entitlement requirements, protected GitHub environment, cross-account AWS audit configuration, host deployment, direct-mutation closure, runner recovery, shadow trials, and final evidence/sign-off pack. That document distinguishes work implementable in this repository from external access/authorization that must be supplied by the responsible owners.

Current exact integration head: `69ce1d94f7023b766645ea17b1ff9204f8a5fb5c`. PR #56 remains open, draft and unmerged. A push workflow was queued for this exact head (run #3674); a PR-event run was not yet present at the time this note was prepared. Do not treat queued or empty-step jobs as tests. Production remains NO-GO until the owner handoff gates are evidenced and exact-head push and PR CI actually execute and pass.


## Current verification snapshot — 2026-12-27

- Current integration head before this documentation-only update: `5add0fe4087ebee9bf590ffc752a521d8cd22d5e`.
- Exact-head push run #3682 (`52067620124`) and pull-request run #3683 (`52067624725`) both completed as failures before allocating a runner. GitHub job metadata reports `runner_id=0`, empty runner name and `steps=[]` for both jobs. Failed-job reruns were requested, but no test steps executed.
- Therefore this is an infrastructure/runner-allocation blocker, not evidence that pytest passed or that application tests failed. No current-head test pass is established.
- The next code change or documentation change requires new exact-head push and pull-request checks. Acceptance requires actual successful dependency installation, full pytest execution and GPG/AES-256 state round-trip steps.
- PR #56 remains open, draft and unmerged. Production activation remains NO-GO.


## Latest exact-head verification — 2026-12-27

- Current PR #56 head: `4706f77d0864ac73f62e1e0a3e85035acafa9621`.
- Push run #3733 (`52070761391`) and pull-request run #3734 (`52070766074`) both ended in failure before runner allocation. Both pytest jobs report `runner_id=0`, empty runner name, and `steps=null`; there are no test logs or executed workflow steps.
- Failed-job reruns were requested for both runs. This is not evidence of application test failure and is not a test pass. The full pytest suite and GPG/AES-256 smoke test remain unverified on the exact current head.
- Recent code changes have closed additional legacy actor-label CLI decision paths and added a Dependabot policy for Python and GitHub Actions dependencies. The broader owner handoff and external production gates remain outstanding.
- PR #56 stays open, draft, and unmerged. Production remains NO-GO.
