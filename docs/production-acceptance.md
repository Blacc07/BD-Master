# Production acceptance gates

## Release-gate recheck — 2026-12-31 (supersedes earlier operational notes)

- Current default-branch head checked for this update: `de024b8b4c9c34c94cb30a205d64553f89a2a412`. Main CI run [#52906398967](https://github.com/Blacc07/BD-Master/actions/runs/52906398967) completed successfully. This confirms the integrated regression workflow only; it does not substitute for manual operational acceptance.
- **Protected environment/secrets: OWNER-CONFIRMED COMPLETE.** The owner has already confirmed that the protected `production-state` environment, main-only deployment restriction, and three distinct environment-scoped secrets are configured. Treat this as owner-attested completion. The connected GitHub integration cannot inspect secret metadata or values. Do not ask the owner to recreate the environment, re-enter secrets, or disclose secret values. If a preflight workflow later reports a concrete failure, act on that failure rather than reopening the configuration request.
- The encrypted state branch `bd-master-state` was checked and returned 404 (not found). Therefore production state has not yet been bootstrapped. The next owner-side action is to manually dispatch the read-only `production-state-preflight` workflow, inspect its result, then dispatch `live-smoke`; only after those pass should the first controlled `daily-discovery` run initialize encrypted state.
- After bootstrap, run `daily-discovery` a second time to prove restore-and-republish persistence, then perform the isolated `restore-drill` and wrong-key rejection. Separately create an encrypted offline backup on owner-controlled storage and restore it into a fresh target; the GitHub state branch is not an independent backup.
- The real-prospect shadow trial remains **PARTIAL / NOT PASSED**. Do not fabricate or promote provider/partner signals into paid-buyer evidence. It still needs genuine, current, source-attributed evidence across HFT, market making, managed CEX/DEX liquidity and crypto-payment integration.
- **Release decision: NO-GO.** Keep schedules, reviewer API, outreach, trading, custody and payment execution disabled. The GitHub connection has no Actions workflow-dispatch capability, so manual workflow launches must be performed by an authorized repository operator. Once launched, the resulting run IDs can be inspected and any repository-side failures fixed.

---

This checklist distinguishes automated test coverage from verified operational
readiness. A green unit-test run alone is not a production release.


## Current integration update — 2026-12-31

The unified token and multichain lead-generation increment is now merged into `main`.

- PR [#97](https://github.com/Blacc07/BD-Master/pull/97) was squash-merged at exact head `693ede1b642abb76c7e4b33f6201de68710f10f0`; merge commit / current main head: `42957e8f60bf01d09b3f71d47c95364d2e71b4af`.
- Exact-head PR Actions run [#52905563975](https://github.com/Blacc07/BD-Master/actions/runs/52905563975) completed successfully. The post-merge main push run [#52905921866](https://github.com/Blacc07/BD-Master/actions/runs/52905921866) was still in progress at this update; do not report integrated-main CI as passed until that exact run completes successfully.
- The unified `lead-run` now orchestrates bounded multi-source token discovery, exact-chain/address DEX pool research, token-to-company attribution, first-party company/contact and payment-integration research, read-only CEX order-book context, and optional multichain research dossiers. Reports are encrypted before protected production-batch artifact publication.
- DEX pool metrics remain scoped to individual pools; CMC DEX aggregate metrics and project-wide metrics remain separate. Ticker-only identity and unverified token/company attribution cannot qualify a company prospect. Market-gap signals may qualify token-level research candidates, but do not prove issuer buying intent.
- CoinGecko Demo is not used. Optional CMC and DEXTools API adapters require explicit opt-in and configured credentials; GeckoTerminal is disabled by default pending API-specific commercial-use review. The default path remains within the $0 policy.
- PR [#96](https://github.com/Blacc07/BD-Master/pull/96) was closed without merge because its documentation-only snapshot was superseded by the more complete PR #97 integration and current provider guardrails.

The multichain registry and GeckoTerminal implementation were already integrated through PRs #93 and #94; PR #97 connects that existing capability into the unified lead run rather than re-implementing it.

**Release status remains NO-GO / NOT PRODUCTION READY.** The connected GitHub integration is read-only for Actions workflow dispatch and cannot inspect protected environment secret metadata. Therefore the manual live-source smoke, production-state preflight/bootstrap, two-run persistence check, independent offline backup/fresh-target restore, and real-prospect shadow trial have not been evidenced as complete. Do not infer these from CI. Keep scheduled production execution, reviewer API deployment, outreach, trading, custody and payment execution disabled.

## Current integration snapshot — 2026-12-29

The current release candidate is PR [#67](https://github.com/Blacc07/BD-Master/pull/67), exact verified head `b621556245769699f9a01bd3e280e88d8bf9e2a1`. Its pull-request CI run [#52449570403](https://github.com/Blacc07/BD-Master/actions/runs/52449570403) completed successfully: **1,335 passed, zero failed**. The exact-head job also passed immutable GitHub Actions SHA pin enforcement, `pip-audit --strict` (no known vulnerabilities), Terraform formatting and validation, and the GPG AES-256 encryption/decryption round-trip. This includes the zero-budget hostless release policy, updated owner handoff, commercial shadow-trial research and workflow-boundary regression tests. This is automated regression evidence only; it does not prove production-state bootstrap, live-source smoke acceptance, offline backup/restore or four-service commercial acceptance.

PR #67 was squash-merged into `main` as commit `9c2124cb8baa1ca0b3d9b97284de091a27f101d6` on 29 December 2026. The merged code includes reviewer security primitives, backup/restore workflows, qualification/discovery, regression tests and operational documentation. Merge does not constitute production acceptance. Keep production dispatch, scheduled execution, reviewer API deployment and all external actions disabled until every operational gate below is evidenced and accepted.


## Default-branch governance — 2026-12-28

**Resolved 28 Dec 2026:** GitHub now returns active repository ruleset `Protect main` (ID `30732742`), targeting `~DEFAULT_BRANCH`. It requires PRs, zero independent approvals (single-maintainer exception), dismisses stale approvals after pushes, requires the `pytest` status check, requires review-thread resolution, and blocks deletion and non-fast-forward updates. The `pytest` context was verified against the actual `tests` workflow job and its latest successful run. GitHub also reports `main.protected=true`. Tracking issue [#68](https://github.com/Blacc07/BD-Master/issues/68) was closed after verification. The ruleset's status-check strictness is currently false, so it does not additionally require the PR branch to be up to date with `main`; consider enabling strict checks as a further hardening step.

## Default-branch deployment safety — 2026-12-28

The owner reports completing the protected `production-state` environment, main-only deployment rule, three distinct environment secrets and read-only default Actions permissions. The connected GitHub integration cannot inspect environment secret metadata, so secret presence and distinctness remain owner-attested rather than independently verified. Never request or disclose secret values.

**The legacy production entry point on `main` has now been contained.** Security hotfix PR #62 was squash-merged as `b4afaa54d10f4c657560f24ea9a55b3c911463ea`. The current `main` workflow is manual-only, read-only and fail-closed; it does not access secrets, restore or mutate state, publish artifacts, or push branches. Main CI run [#5142](https://github.com/Blacc07/BD-Master/actions/runs/52336376147) passed **340 tests, zero failures**, including the GPG AES-256 round-trip.

The hardened `daily-discovery.yml` and isolated `restore-drill.yml` are now on `main` through PR #67. **Do not dispatch production bootstrap yet.** First confirm the owner-configured `production-state` environment and its three distinct environment-only secrets through GitHub Settings; the connected integration cannot inspect secret values or metadata. No production state branch has been independently verified as bootstrapped.


## Current status

| Gate | Status | Evidence / remaining work |
|---|---|---|
| Regression suite, dependency audit, immutable action pins and state crypto | PASS ON INTEGRATED MAIN | Exact current main head `45aae7720ba1f0f0eaf3cea663ece76f3890ad8f`: run [#52888914391](https://github.com/Blacc07/BD-Master/actions/runs/52888914391) passed **1,922 tests** plus dependency audit, immutable action-pin policy, Terraform fmt/validate and GPG state-crypto checks. Exact-main isolated restore/wrong-key drill [#52843219475](https://github.com/Blacc07/BD-Master/actions/runs/52843219475) passed. Operational recovery, live-source smoke and commercial acceptance remain separate gates. |
| Authenticated reviewer API | DEFERRED — NOT IN ZERO-BUDGET FIRST RELEASE | The code remains in the repository for a future hosted edition, but BD_REVIEW_API_ENABLED must remain false. No Entra tenant, host, TLS ingress, remote reviewer service or hosted maker/checker workflow is required or claimed for the manual hostless batch release. These are deferred capabilities, not open blockers for the reduced first-release scope. |
| Pipeline separation | PASS in automated tests | Each pipeline has independent hard checks, metric dimensions, evidence claims, and submissions. |
| Candidate/evidence separation | PASS in current design | RSS, first-party research, new-domain, JSON-LD identity, and external-corroboration candidates remain unreviewed and non-qualifying. Explicit analyst approval is required to onboard a new company; the resulting pipeline opportunity starts `REVIEW_REQUIRED`. |
| Stale evidence and metric handling | PASS in automated tests | Stale facts are excluded; a later ineligible decision supersedes an earlier eligible submission. |
| Scheduled error visibility | PASS in PR #42 | `evaluate-ready --fail-on-error` exits non-zero when any company/pipeline evaluation fails. |
| Autonomous run-report completeness and fail-closed behavior | PASS IN EXACT-HEAD CI | Autonomous CLI reports now preserve discovery/research/qualification stage diagnostics and errors alongside qualified submissions instead of replacing the run report with a bare lead list. Production workflow uses `run-cycle --fail-on-error` and `service-prospects --fail-on-error`; prospect processing or contact-research errors make the run partial and stop report publication. No external outreach is enabled. |
| Git data hygiene | PASS on main | Plaintext SQLite is not committed to Git; the workflow stores only GPG/AES-256 ciphertext on a separate state branch. |
| SQLite state integrity guards | PASS IN CI; OPERATIONAL WORKFLOW TEST PENDING | PR #51 verifies restored state before use, checks integrity after discovery/qualification, and decrypts/byte-compares/rechecks the artifact before publication. A manual `main` workflow run and second-run restore are still required. |
| Persistent encrypted state | IMPLEMENTED; STATE BRANCH NOT BOOTSTRAPPED | `production-state` branch was checked on 30 Dec 2026 and does not exist. PR #51 binds `daily-discovery` to the `production-state` GitHub Actions environment. Before any production-state dispatch, pre-create that environment, restrict deployment branches to `main` only, configure the three distinct environment-only secrets `BD_MASTER_PRODUCTION_STATE_KEY`, `BD_MASTER_REPORT_ENCRYPTION_KEY` and `BD_MASTER_ANALYST_KEY` (each at least 32 UTF-8 bytes), and ensure no repository-level secrets with those names exist. Permit repository GITHUB_TOKEN read/write workflow permissions so the daily-discovery job can update only the encrypted state branch; all other workflows retain read-only permissions. The in-file branch guard is defense-in-depth, not the credential trust boundary. Follow [`docs/encrypted-state-restore-drill.md`](encrypted-state-restore-drill.md), verify two consecutive controlled runs, perform a separate-target restore and establish an independent encrypted offline backup on owner-controlled storage with the key held separately. AWS/S3 is not required for the zero-budget release. This is an encrypted SQLite pilot, not a managed database. |
| Live public-source smoke test | PENDING | Manual-only `live-smoke` workflow validates configured RSS/Atom feeds and runs both discovery pipelines in dry-run mode. It must be run after the workflow is present on the default branch. |
| Real-prospect end-to-end trial | PENDING | Follow [`docs/real-prospect-shadow-trial.md`](real-prospect-shadow-trial.md) using four genuine, currently operating prospects in an isolated database: HFT, market making, CEX/DEX liquidity management and crypto-payment infrastructure. Verify identity, every hard gate, all required metrics, decision provenance, dedupe and internal submission behavior. No synthetic company may count as this trial. |
| Approved-company research queue | PASS in automated tests | Analyst-approved `REVIEW_REQUIRED` opportunities are automatically queued for their first pipeline-specific homepage assessment on the next cycle, even without a fresh RSS mention. HFT and crypto-payment queues are isolated; already assessed opportunities leave the initial-research queue. |
| Three-service revenue prospect queue | IMPLEMENTED IN PR #56; EXACT-HEAD CI PASS; SHADOW TRIAL PENDING | Three sellable service lines map to four opportunity types: HFT, market making, CEX/DEX liquidity and crypto-payment integration. HFT/market-making buyer matching is driven by explicit external-provider procurement or mandate signals, not internal HFT/liquidity hiring. Internal low-latency engineering, quantitative trading and liquidity-platform recruitment is classified as `internal_build` and excluded from paid-buyer matching. Venue market-maker application programmes remain `partner_channel` unless a separate company-specific procurement mandate is evidenced. The commercial research now records Lido's contingent market-making mandate, Cryptex's competing market-maker bids, GnosisDAO's awarded historical RFP, Visa's adjacent settlement/OTC RFP, PagFinance's funding-contingent external DevNet validation request, and Stablecoin Stack's consent-based payment-buyer discovery channel. LCX, Euclid Protocol and Autheo internal quant/liquidity hiring are additional HFT negative controls. Flutterwave's existing Turnkey/Nuvion stablecoin wallet stack is provider activity, not a new-supplier requirement. These are research evidence and channels, not four active paid buyers; no external HFT buyer or currently open managed CEX/DEX procurement has been verified. Identity-verified, fresh, source-attributed reviewed evidence drives separate stable opportunity IDs, service-fit scores and audit records. The CLI exports one CRM row per opportunity type and can research one same-site team page for up to ten companies, storing only unreviewed public contact candidates. The public-repository workflow encrypts report bundles before artifact upload; no plaintext lead report is written to Actions logs or public artifacts. Outreach remains disabled. |
| HFT multi-day market-context trend | PASS IN AUTOMATED TESTS; CONTEXT ONLY | PR #52 adds a CLI report for repeated attributed-symbol snapshots. It requires three distinct UTC days across at least 48 hours, uses a seven-day lookback and 48-hour latest-data freshness, rejects mixed symbols and unverified attribution, and isolates stale/malformed records. It reports exchange context only and cannot establish company activity or generate commercial metrics. |
| Explicit HFT article review workflow | PASS IN AUTOMATED TESTS; ANALYST CONTROLLED | PR #55 adds one-time immutable approval/rejection for fresh HFT article candidates. Approval requires analyst attestation of exact company attribution, claim-level attribution of the selected excerpt, and independent publisher ownership/editorial control, plus a reviewer-supplied score/method/confidence and valid publication date. It atomically creates HFT-scoped reviewed evidence, a commercial metric and audit record; stale, affiliated, same-publisher and duplicate candidates are blocked. |
| HFT external article corroboration | PASS IN AUTOMATED TESTS; NOT QUALIFICATION-READY | PR #52 adds bounded linked-article fetching, exact company attribution, 90-day freshness, explicit HFT activity phrase checks, publisher/duplicate-content warnings, immutable audit storage, CLI and run-cycle integration. **477 tests passed** on PR #52 head `7f1fb60c9889b43970f04b7549220b955622ce9e` in push CI; the PR-event run against the current #50 base remains unverified. Results remain unreviewed and non-qualifying; editorial independence and current trading activity are not certified. |
| Crypto-payment metric claim review | PASS IN AUTOMATED TESTS; ANALYST CONTROLLED | PR #53 hardens first-party numeric claim extraction and reporting-period matching; PR #54 adds one-time immutable approval/rejection. Approval requires an explicit reporting period and reviewer-supplied score, method, confidence and observation timestamp; it atomically creates crypto-payment evidence and a reviewed metric. Raw amounts are never converted into scores. |
| First-party verification evidence review | PASS IN AUTOMATED TESTS; ANALYST CONTROLLED | PR #56 adds a one-time review of fresh official-domain assessments for both pipelines. A reviewer confirms exact company identity and claim-level attribution; approval atomically promotes only the verified pipeline claims into evidence and writes an immutable review/audit record. It creates no commercial metrics or qualification decision. |
| Autonomous evidence verification | PARTIAL; NOT QUALIFICATION-READY | PR #50 adds deterministic first-party domain/identity/freshness/wording assessments and persists them as immutable, UNREVIEWED, non-qualifying audit records. PR #52 adds bounded HFT external-article attribution, freshness, wording and publisher-relationship candidates with immutable storage. These establish provenance and candidate corroboration, not truth or certified editorial independence. No automated promotion into qualification evidence or commercial metrics is allowed; qualification still consumes explicitly reviewed evidence and metrics only. |
| Default-branch deployment | PASS | PR #45 is merged into `main`; the default-branch regression run passed. Workflows remain manual-only until the durable database and live acceptance gates pass. |

## Earlier prospecting-engine integration branch — 2026-12-28

PR #56 on `build/first-party-verification-review` is an earlier integration branch. Its historical verification evidence is retained below for traceability; it is not the current cumulative release candidate. Current cumulative integration and exact-head verification are tracked in PR #67 above. PR #56 remains open, draft and unmerged. No production-state workflow has been dispatched.

## Safe live smoke test

After the workflow is integrated into the default branch, manually run
**Actions → live-smoke → Run workflow**. It:

1. Runs the regression suite.
2. Checks live enabled RSS/Atom endpoints.
3. Runs the dual-pipeline discovery cycle in dry-run mode against a temporary
   database.
4. Encrypts the complete lead/readiness bundle and uploads only the AES-256 ciphertext artifact; the artifact remains publicly downloadable ciphertext.

The live smoke test does not persist prospects, create decisions, send
outreach, trade, or move funds. The manual `daily-discovery` workflow additionally
requires the pre-configured `production-state` environment and its
`BD_MASTER_PRODUCTION_STATE_KEY` environment secret; do not create a
repository-level secret with that name. A successful feed smoke test proves
source availability, not that real prospects qualify.

## Release rule

Do not call BD Master production-ready until all NOT YET PASS and PENDING
gates above have passing evidence, a durable database and restore procedure
are configured, the current required PR dependency chain is integrated and validated on `main`, and both pipelines pass real-prospect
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


## Owner handoff and current verification — 2026-12-27

See [production-owner-handoff.md](production-owner-handoff.md) for the exact
owner-supplied inputs and protected GitHub environment setup. Repository
visibility is intentionally public to preserve the available GitHub usage
allowance; this is not a release blocker. The implementation is designed for
public-repository operation with encrypted state and report artifacts, and no
plaintext lead reports in Actions logs or public artifacts.

Verified implementation baseline:
- Commit `d814aa2885987dd6afd47b4e38a0ba7c33d3b1c9`.
- Exact-head PR CI run
  [#4715](https://github.com/Blacc07/BD-Master/actions/runs/52149353670)
  completed successfully: **1,228 tests passed** and the GPG AES-256
  encryption/decryption round-trip passed.
- The report-integrity feature builds a SHA-256 manifest, checks the exact
  report allowlist, sizes and hashes, rejects symlink substitution and is
  verified before encryption in the workflow.

PR #56 remains open, draft and unmerged. Production activation remains NO-GO
until the owner-configured environment/secrets and workflow permissions are
verified, the encrypted state is initialized and restored on a second run,
an independent backup is demonstrated, the live-source smoke test passes, and
four genuine commercial prospect trials are completed. Entra/TLS reviewer API
deployment and monitoring/alerting remain separate operational gates. No
production schedule, external outreach, trading or payments are authorized.


## Commercial signal and audit hardening update — 2026-12-27

The liquidity and crypto-payment signal boundaries now preserve full source attribution for all
dispositions, including excluded partner-channel, internal-build and
provider-activity evidence. The persisted opportunity recommendation and CSV
export retain excluded excerpts, source names, URLs, observation times and
reliability values; matching exclusions do not erase evidence from the audit
trail. Regression coverage includes mixed independent HFT need plus a venue
partner programme, internal HFT hiring that must not enter the paid-buyer
queue, payment partner roadmaps that remain review-required, and existing
stablecoin payment providers that must not enter the buyer queue.

The commercial shadow-trial research has identified:
- Lido DAO / Lido Ecosystem Foundation: a first-party, budget-authorized but
  contingent CEX market-making mandate. It is a genuine buyer signal, but
  activation, current availability and named contracting decision-maker remain
  unverified.
- KG Financial, Kakao Pay and Toss: current stablecoin payments, wallet/PG
  and settlement integration roadmaps, but public evidence describes
  Circle/Fireblocks/partner collaborations and internal product development
  rather than external supplier RFPs. Treat as high-intent
  integration/partnership development, not confirmed paid outsourcing.
- No verified external HFT procurement buyer or currently open CEX/DEX
  liquidity procurement buyer has been established in this research pass.
  Internal hiring (including GoDark's liquidity leadership, Quidax's
  trading/liquidity strategy and Luno's institutional payments product roles),
  awarded RFPs and venue partner programmes are explicitly excluded from
  paid-buyer counts.

These are research candidates and negative controls, not a completed four-type
real-prospect shadow trial. The trial gate remains pending until four genuine,
current opportunities have source-verified identities, appropriate evidence,
decision-maker/contact provenance, and all pipeline-specific hard gates.


## Commercial evidence refresh — 2026-12-28

The commercial research addendum in `docs/commercial-shadow-trial-candidates-2026-12-27.md` now records:

- **Market making:** Lido DAO's contingent CEX market-making mandate passed its Snapshot vote (54.7M LDO FOR, 0 AGAINST); the capped facility and Easy Track disbursement mechanism were implemented. No public activation notice, provider selection, executed contract or drawdown was verified in the reviewed thread. Treat as a strong contingent buyer mandate, not an active engagement.
- **HFT:** no external HFT procurement buyer verified; internal hiring and venue onboarding remain excluded.
- **CEX/DEX liquidity:** GnosisDAO's explicit January 2026 treasury-liquidity RFP was awarded to NOCA in February 2026; NOCA's October 2026 report confirms operating liquidity management. This is a historical positive procurement example and incumbent-provider activity, not an open buyer.
- **Crypto payments:** Visa's reported stablecoin settlement/OTC partner RFP is an external-provider procurement signal, but the scope is settlement/OTC counterparty services rather than payment-integration development. It remains an adjacent opportunity pending first-party RFP, open-status and scope verification.

This refresh improves the research dataset but does not close the four-type shadow-trial gate. HFT and current open CEX/DEX procurement remain gaps; Lido activation and Visa RFP status remain unverified. No outreach-ready lead or production readiness is claimed.


The Cryptex DAO 2026–2027 market-making thread is now included as a strong external-procurement example: two competing bids, a $5,000 monthly retainer and 600,000 CTX inventory terms were published for governance review. The final award, signed agreement and current engagement status remain unverified, so it is not counted as an active qualified buyer. HFT remains an explicit evidence gap.


## Commercial evidence and buyer-discovery refresh — 2026-12-28

- Lido DAO has a passed, budget-capped but contingent CEX market-making mandate. The Growth Committee retains activation authority; no activation notice, selected provider, executed agreement or drawdown is verified.
- Cryptex DAO published two competing external market-maker bids for a 2026–2027 programme with a $5,000 monthly retainer and 600,000 CTX inventory terms. Final award and contract remain unverified.
- GnosisDAO's explicit treasury-liquidity RFP was awarded to NOCA in February 2026 and is a historical incumbent example, not an open buyer.
- Visa's reported stablecoin settlement/OTC RFP is external-provider procurement but is not proof of payment-integration development demand.
- Stablecoin Stack's first-party early-access application identifies a consent-based channel to payment processors/fintechs seeking stablecoin deployment and potentially a technical delivery partner. Applicant identities remain private; no named prospect is claimed.
- OSL, Coinchange and Coinbase liquidity hiring are recorded as internal-build negative controls.
- No verified external HFT procurement buyer or currently open CEX/DEX managed-liquidity RFP has been found. The four-type commercial shadow trial remains pending.



## Latest commercial evidence refresh — 2026-12-28

The research file also includes dYdX's first-party funded-grants registry as a historical procurement benchmark: a 12-month market-maker agreement renewal with Pulsar and a long-tail market-making programme with RavenDAO and Velar that the registry says concluded. These are funded/closed incumbent arrangements, not open buyer leads. The Cryptex forum trail now records that Proposal B was eliminated, delegates supported Proposal A, and the $5,000 retainer went to a vote; formal vote result, funding authorization and execution remain unverified. No current external HFT procurement buyer or open managed CEX/DEX RFP has been verified.

## Governance and commercial evidence correction — 2026-12-28

This section supersedes earlier wording above that described the Lido mandate as merely proposed or stated that the Easy Track setup was not verified.

- **Lido authorization: verified.** The first-party governance thread records the Snapshot vote ending September 21, 2026 with 54.7M LDO FOR and 0 AGAINST. The same thread records that on-chain vote #206 reached quorum and was enacted on October 19, enabling the LOL LDO Easy Track factory. The mandate has a recallable LDO facility capped at the lower of USD 1.5m equivalent or 7.5m LDO, and up to 480,000 USDC for retainers/related costs. These are authorization ceilings, not committed spend.
- **Lido activation and award: still pending verification.** The mandate remains contingent on a Growth Committee determination. No public activation notice, named selected provider, executed services agreement, or drawdown has been verified. A provider-side participant identifying as WhaleBone publicly asked to be considered if activation occurs; that is supplier solicitation, not evidence of selection.
- **GnosisDAO: historical award verified.** The January 2026 GIP-148 RFP explicitly sought external treasury services including strategic/operational liquidity, DeFi liquidity, lending markets, bridges, solver incentives and OTC/CEX execution. NOCA's February 18, 2026 first-party post says it was selected and had begun execution. This is awarded incumbent/provider activity, not an open buyer lead and not an HFT-specific procurement.
- **dYdX: historical incumbent arrangements verified.** The funded-grants registry records a renewed market-maker agreement and a concluded designated market-maker programme. These are closed/awarded provider activity, not open procurement.
- **Cryptex:** two competing external market-maker proposals and commercial terms were published; the formal vote result, award, contract and current execution remain unverified. Do not count as an active buyer.
- **Payment integration:** Stablecoin Stack is a consent-based discovery channel, not a named lead or applicant database. Visa's reported settlement/OTC RFP is adjacent counterparty procurement, not verified payment-integration engineering demand. OSL's RFP scoring article is vendor education, not a buyer RFP.
- **Commercial acceptance remains blocked:** no verified external HFT buyer and no currently open CEX/DEX managed-liquidity RFP has been established; no named current payment-integration buyer with verified supplier procurement has been established. The four-service shadow trial remains incomplete.

The latest code-bearing verification head is `4348ef7604b7273c9dc8e3525036bdbe78b3a1c3`. Its exact-head pull-request workflow [#5085](https://github.com/Blacc07/BD-Master/actions/runs/52219626946) passed **1,293 tests, zero failures**, including the GPG AES-256 encryption/decryption round-trip. Subsequent commits `2ee5bdafdc0eeaece257eb328e678949b39d25b1` and `45d62484cbc21d9d775f93766985f080a098ae45` update commercial/acceptance documentation only; do not treat the earlier code CI as a fresh run for those documentation commits. The push workflow for #5084 was still running when checked and its final result is not asserted here.

## Latest exact-head verification — 2026-12-28

The Lido contingent-mandate regression now passes on code head `4348ef7604b7273c9dc8e3525036bdbe78b3a1c3`:

- Push run [#5084](https://github.com/Blacc07/BD-Master/actions/runs/52219624345): **1,289 passed, 0 failed**.
- Pull-request run [#5085](https://github.com/Blacc07/BD-Master/actions/runs/52219626946): **1,293 passed, 0 failed**.
- Both workflows completed the GPG AES-256 encryption/decryption round-trip.
- The regression requires explicit contingent market-making mandate language and independent corroboration; it does not infer an active contract or a provider award from the authorization.

This verification is exact to the code-bearing head above. Production environment, restore, live-source and commercial acceptance gates remain separate.

## Latest commercial dossier build — 2026-12-28

- Added `docs/target-dossiers-2026-12-28.md` with explicit commercial dispositions and next-evidence checklists for Lido DAO, Cryptex DAO, GoDark/GoQuant, Flutterwave, Stablecoin Stack, and the HFT evidence gap.
- Added a regression test ensuring Flutterwave's existing Turnkey/Nuvion stablecoin rollout cannot be treated as new payment-supplier procurement.
- Exact-head push CI run [#5084](https://github.com/Blacc07/BD-Master/actions/runs/52219624345) passed **1,289 tests, zero failures**; exact-head PR CI run [#5085](https://github.com/Blacc07/BD-Master/actions/runs/52219626946) passed **1,293 tests, zero failures** on `4348ef7604b7273c9dc8e3525036bdbe78b3a1c3`. Both job logs confirm the GPG AES-256 encryption/decryption round-trip.
- These checks do not establish live prospect demand, current Lido activation, Cryptex award status, payment supplier procurement, or production operational acceptance.

## Public-contact provenance and expanded venue-channel update — 2026-12-28

- The service contact ranker now rejects entries without a named person, published role and valid HTTP(S) source URL. It also rejects credential-bearing URLs and safely handles malformed URL syntax.
- Ranking is limited to published role alignment. The output explicitly sets `buying_authority_established: false`; a senior title is not proof of procurement authority.
- Regression coverage includes service-specific role fit for HFT, CEX/DEX liquidity and payment roles, unranked senior roles, missing/unsafe/malformed source URLs, and explicit non-inference of purchasing authority.
- The target dossiers now include Rocky Exchange's external LP API channel, Kalshi's live market-maker onboarding guidance and published institutional contact, and Visa Direct/Inyo Global as a provider-side competitive benchmark. These are correctly classified as partner/onboarding or provider activity, not outsourced-service buyer demand.

Exact code-bearing head: `f3982cd59de5225d2796544e0a5475705543d424`.
- Push run [#5089](https://github.com/Blacc07/BD-Master/actions/runs/52219707882): **1,289 passed, 0 failed**.
- Pull-request run [#5090](https://github.com/Blacc07/BD-Master/actions/runs/52219710762): **1,293 passed, 0 failed**.
- Both completed the GPG AES-256 encryption/decryption round-trip.
- The current branch head after subsequent research-document-only commits is `70be8d632518cb25218700fded0dde2f0f775fd0`. No application code changed after the exact-head code verification above. The later documentation commits have not been represented as a new code test run.

These results do not close the production environment, restore drill, live-source, independent reviewer acceptance or four-service commercial shadow-trial gates.

## New payment-integration opportunity — PagFinance (28 Dec 2026)

- Added a PagFinance dossier to `docs/target-dossiers-2026-12-28.md`.
- PagFinance's founder/CEO publicly posted that its RFP 13 Canton fiat-connector proposal was submitted and it needs a Tech & Ops champion plus an independent external party to run the full DevNet off-ramp/on-ramp cycle. Milestone 2 explicitly requires that independent external run, including the forced-failure refund path.
- The proposal requests 6.2M CC across milestones, but its status is Submitted; grant approval and payment are not verified. A December 1 forum reply from a prospective validator asks whether the independent DevNet work could be a paid work package subject to funding approval; no contract, vendor selection or confirmed paid work package is established.
- First-party public contact route verified: contact@pag.finance; founder/CEO Andre Straube is named on PagFinance's About page and in the proposal.
- Disposition: REVIEW_REQUIRED_EXTERNAL_DELIVERY_PARTNER, not a confirmed paid buyer. Next gate is verify grant approval, whether the independent DevNet work remains open, and whether PagFinance will procure and fund the work.
- Primary sources: https://forum.canton.network/t/rfp-13-open-agnostic-fiat-connector-for-canton-seeking-a-champion/9539 ; https://github.com/PagFinance/canton-dev-fund/blob/proposal/pagfinance-fiat-connector/proposals/2026-09-PagFinance-fiat-connector.md ; https://pag.finance/en/about

This is a stronger named payment-integration opportunity than a generic product launch, but it does not yet satisfy the paid-buyer acceptance gate.



## Additional target-channel and payment evidence — 2026-12-28

- **Rocky Exchange:** its published LP Protocol v1 draft specifies order-book and hosted RFQ LP onboarding. This is a technical partner channel, not an outsourced liquidity RFP.
- **Kalshi:** first-party guidance confirms a live market-maker programme with a Market Maker Agreement and ongoing two-sided liquidity obligations. It is a regulated prediction-market venue and a partner/onboarding route, not an outsourced HFT buyer; entity/jurisdiction eligibility must be verified.
- **Visa Direct / Inyo Global:** public coverage describes a production stablecoin-prefunding integration. This is provider-side competitive evidence, not a buyer lead.
- **Flutterwave:** its first-party correction notice supersedes earlier phased-rollout wording and states that approved users receive access after successful testing. Its Turnkey/Nuvion stack is therefore an existing provider solution, not new payment-integration procurement.
- **PagFinance:** the submitted Canton RFP 13 proposal requests an external DevNet off-ramp/on-ramp validator and a Tech & Ops champion. The requested 6.2M CC is not verified as approved/funded, and the possible paid validation package remains subject to funding approval. `contact@pag.finance` is a published general business contact, not a verified procurement mailbox.

These are source-attributed target and channel records; they do not close the four-type commercial acceptance gate. HFT remains unproven, and no current open CEX/DEX managed-liquidity buyer has been verified.


## Latest cumulative release-candidate verification — 2026-12-28

- PR #67 is the current cumulative integration candidate, targeting `main`; it remains draft and unmerged.
- Exact verified head: `7146c681aebac55adc644337efb7e5c7ba73c05a`.
- Exact-head PR workflow [#52348380782](https://github.com/Blacc07/BD-Master/actions/runs/52348380782): **1,328 passed, zero failed**; Terraform formatting/validation and GPG AES-256 round-trip steps also completed.
- PR #67 contains 190 changed files at this verification point. No merge, deployment, production-state dispatch, reviewer API activation or live trading/payment action is authorized by this CI result.
- Remaining acceptance gates include independent review of security-sensitive changes, real Entra/TLS configuration and canary, production secret and environment verification, first and second encrypted-state runs, isolated restore/wrong-key drill, live-source smoke, four-service commercial shadow trial with genuine current prospects, and operational monitoring/recovery ownership.


## Exact-head dependency-security verification — 28 Dec 2026

- The CI runner's preinstalled `setuptools 79.0.1` was reported by pip-audit with three vulnerability records, fixed in the `84.1.0` / `84.1.0+` release line.
- BD Master's build-system requirement now requires `setuptools>=84.1.0,<86`; CI upgrades the runner's build tooling before scanning third-party installed packages.
- The final exact-head dependency scan passed with no known third-party dependency vulnerabilities reported by pip-audit.
- Exact final evidence is PR #67 head `8f84c6a15bbf2bc222f9efac31d282d882ca8b6f`, workflow [#52352874198](https://github.com/Blacc07/BD-Master/actions/runs/52352874198).


## CI action-runtime hardening — 29 Dec 2026

- Upgraded workflow actions to Node.js 24-compatible major releases: `actions/checkout@v6`, `actions/setup-python@v6`, `actions/upload-artifact@v6`, `hashicorp/setup-terraform@v4`, and `aws-actions/configure-aws-credentials@v6`.
- Added `scripts/check_github_action_runtimes.py`, executed before pytest in the main test workflow. It scans all `.github/workflows/*.yml` files and fails if known deprecated action majors are reintroduced or an action reference is not version-pinned.
- Added regression tests for the guard. Exact-head PR CI [#52388938313](https://github.com/Blacc07/BD-Master/actions/runs/52388938313), head `f9f4bd54235718129c28ab4cc425cbdb0d24f9b9`, passed 1,330 tests, zero failures; the guard, pip-audit, Terraform checks and GPG AES-256 round-trip all passed.
- GitHub confirms the `Protect main` ruleset is active and `main.protected=true`. The ruleset's strict status-check freshness remains false; owner should enable “Require branches to be up to date before merging” for stronger merge safety.


## Latest CI/runtime and workflow reliability hardening — 29 Dec 2026

- The action runtime policy parser now recognizes both YAML `uses:` keys and `- uses:` step-list entries. Regression tests cover deprecated action majors, unpinned external actions, supported external versions, and local composite actions.
- Exact-head run [#52445699476](https://github.com/Blacc07/BD-Master/actions/runs/52445699476) on `43e8bf750478472eac8c76ac46eb22ff8d518263` passed **1,333 tests, zero failures**, runtime policy, pip-audit, Terraform formatting/validation and AES-256 round-trip.
- The production state writer and audit-outbox writer now use the same non-cancelling concurrency group, preventing simultaneous state-branch updates. The daily discovery job has a 45-minute timeout; audit delivery has a 15-minute timeout. Static regression tests enforce these settings.
- A fresh 29 Dec market scan added AttuneTrade (strategy-partner recruitment), EDX BlockConnect (RFQ liquidity network), Breet (payment infrastructure provider), Coinbase/Checkout.com and Fireblocks/Flutterwave (existing integrations), and Flowgate (distribution/integration channel). These are explicitly partner/provider negative controls, not false paid-buyer leads. The four-service commercial shadow trial remains incomplete.



## Immutable GitHub Actions supply-chain controls — 29 Dec 2026

- All external GitHub Actions used by the six repository workflows are pinned to full 40-character commit SHAs verified against their official release tags: checkout v6, setup-python v6, upload-artifact v6, setup-terraform v4 and configure-aws-credentials v6.
- `scripts/check_github_action_runtimes.py` rejects unpinned external actions and mutable tag/branch references; local composite actions are allowed because they are bound to the checked-out source commit. Tests exercise mutable-tag rejection, unpinned-action rejection, valid SHA pins and local-action handling.
- GitHub Actions Dependabot updates are configured weekly, so pinned action updates arrive as reviewable dependency changes rather than silently moving tags.
- Exact-head PR run [#52446566140](https://github.com/Blacc07/BD-Master/actions/runs/52446566140), commit `d0d37352685a65a5519bcb89f36b3b4abf97b65d`, passed **1,333 tests, zero failures**, immutable action policy, pip-audit, Terraform formatting/validation and AES-256 encryption round-trip.
- The 29 Dec commercial scan in `docs/target-dossiers-2026-12-28.md` records AttuneTrade and EDX as partner channels; Breet as a payment-infrastructure provider; Coinbase/Checkout.com and Fireblocks/Flutterwave as existing integrations; and Flowgate as a distribution/integration channel. None is misclassified as paid procurement. Four-type commercial shadow-trial acceptance remains open.



## Zero-budget first-release scope decision — 2026-12-29

The owner has set a hard $0/month budget and confirmed no VPS/host and no Microsoft Entra administrator access. Therefore the initial release scope is a **manually dispatched, hostless GitHub Actions batch application**. It does not include an always-on reviewer API, web dashboard, Entra authentication, remote multi-user mutations, scheduled jobs, AWS/S3 Object Lock, paid search/enrichment APIs or paid hosting. Those are deferred capabilities, not silently accepted risks.

For the batch release, the Entra tenant and host/TLS gates below are **not applicable** because the reviewer API stays disabled. The application still requires secure manual review, local audit history, fail-closed qualification, and no external actions. The owner-approved real-prospect trial authorizes public-source research and internal shadow qualification only; it does not authorize outreach, trading, custody, payments or commercial commitments.

The encrypted state branch is not an independent backup. The zero-budget recovery path is an encrypted offline copy on owner-controlled removable/offline storage, with the key held separately and a restore into a fresh target. A SQL server is not required. The initial release must pass the manual source smoke, two controlled state runs if persistent state is enabled, isolated restore/wrong-key rejection, offline backup/restore evidence, and real-prospect shadow trial. If those cannot be run without owner-side actions, status remains NO-GO rather than fabricating acceptance.


## Latest exact-head status and integration gate — 29 December 2026

- Latest PR #67 head `b621556245769699f9a01bd3e280e88d8bf9e2a1` passed run [#52449570403](https://github.com/Blacc07/BD-Master/actions/runs/52449570403): 1,335 tests, zero failures, immutable action SHA policy, dependency audit, Terraform validation and AES-256 round-trip.
- GitHub reports the PR branch mergeable, but `mergeable_state=blocked`; there are no submitted reviews yet. The active `Protect main` ruleset requires one approval. A repository-authorized human reviewer must approve PR #67 after reviewing the cumulative diff. Do not bypass this protection or merge without the approval.
- The initial release is the manually dispatched, hostless batch profile. The Entra/TLS reviewer API, always-on hosting, schedules, paid integrations and AWS audit sink are deferred. `BD_REVIEW_API_ENABLED` remains false.
- Owner-reported protected environment/secrets configuration is not independently inspectable through the connected GitHub integration. Do not repeat or request secret values.
- Remaining true first-release acceptance gates: (1) human review/approval and merge; (2) manual live-source smoke on `main`; (3) two controlled encrypted-state runs if persistent state is retained; (4) isolated restore and wrong-key rejection; (5) encrypted offline backup and fresh-target restore; and (6) end-to-end isolated shadow trial with truthful partial/negative outcomes. The current commercial trial is PARTIAL / NOT PASSED, not a four-service buyer pass.



## Post-integration update — 29 December 2026

- PR #67 merged successfully using squash after exact PR head `996e204bc8f39172a7240d31c3c57648d936a77d` had a successful `pytest` check and GitHub reported the PR clean/mergeable. Main merge commit: `9c2124cb8baa1ca0b3d9b97284de091a27f101d6`.
- Main-branch push CI run [#52459830014](https://github.com/Blacc07/BD-Master/actions/runs/52459830014) must complete successfully before claiming the integrated main head is verified. At documentation update time it was still in progress.
- Main protection remains active. `pytest` is required; required approvals are zero because the owner is the sole collaborator. This is a documented single-maintainer exception, not independent review.
- The first release remains hostless/manual-only. Entra reviewer API, schedules, outreach, trading, custody and payment execution remain disabled/deferred.
- Remaining acceptance gates: verify main CI; confirm protected `production-state` environment and three distinct environment-only secrets without exposing values; run manual live-source smoke; bootstrap encrypted state; run a second state cycle; run isolated restore and wrong-key rejection; create and restore an encrypted offline backup on a fresh target; and complete the four-service shadow trial. Commercial trial remains PARTIAL / NOT PASSED. Do not claim production-ready until evidence is retained for each applicable gate.


## Live release-gate recheck — 29 December 2026 (latest repository state)

This section supersedes earlier statements above that describe an earlier pull request as the current release candidate. The default branch was rechecked at commit `3a4d3b86913e37a476c92b543d90c4bce77acbc2`. Main push workflow run [#52469883396](https://github.com/Blacc07/BD-Master/actions/runs/52469883396) completed successfully. Its job steps confirm success for pytest, immutable external-action SHA enforcement, strict dependency audit, Terraform formatting/validation, independent audit infrastructure validation and GPG AES-256 encryption round-trip. The exact pytest count was not re-extracted in this recheck; do not copy counts from earlier heads as evidence for this commit.

The state branch lookup for `bd-master-state` returned GitHub 404 (branch not found). Therefore no production-state snapshot has been bootstrapped or recovered on the current repository. This is a hard release blocker, not a cosmetic documentation gap. Do not run `daily-discovery` or `restore-drill` until the owner confirms the `production-state` environment and all required environment-scoped secrets are configured; after that, perform the first controlled bootstrap, second-run persistence test, isolated restore and wrong-key rejection. Then create and independently verify an offline encrypted backup on owner-controlled storage with the recovery key held separately.

Current open security PRs:
- [PR #64](https://github.com/Blacc07/BD-Master/pull/64) contains durable encrypted SQLite backup/restore primitives and the recovery operator runbook. Its head is clean/mergeable and its PR CI passed, but independent security review and integration approval remain outstanding.
- [PR #66](https://github.com/Blacc07/BD-Master/pull/66) contains reviewer authorization/audit integration. GitHub reports the branch as dirty against current main; it must be reconciled and freshly tested. This Entra/S3-hosted reviewer service is explicitly deferred from the zero-budget manual first release and must remain disabled; it is not required to ship the reduced batch product.

[PR #76](https://github.com/Blacc07/BD-Master/pull/76) adds current commercial signal controls and passed its PR CI. The evidence currently documented is predominantly internal-build, provider, capital-allocation or venue partner-channel evidence, not four independently confirmed funded buyers. The four-service commercial shadow trial therefore remains incomplete; no claim of paid-buyer coverage should be made.

The zero-budget first-release scope is a manually operated batch research/qualification tool, not an autonomous hosted service: no scheduled production execution, external outreach, trading, payment execution, reviewer API deployment or live customer commitments. Release acceptance still requires: (1) independent review/integration of backup primitives; (2) owner-controlled protected environment and state bootstrap; (3) two consecutive successful state runs; (4) isolated restore and wrong-key rejection; (5) independently verified offline recovery copy; (6) live-source dry-run evidence; (7) four-service prospect shadow trial with real, source-attributed evidence; and (8) final operator acceptance. Until then status is **NOT CLEARED FOR PRODUCTION RELEASE**.
