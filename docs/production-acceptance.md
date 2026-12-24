# Production acceptance gates

This checklist distinguishes automated test coverage from verified operational
readiness. A green unit-test run alone is not a production release.

## Current status

| Gate | Status | Evidence / remaining work |
|---|---|---|
| Regression suite and state crypto | PASS ON INDIVIDUAL PUSH HEADS; INTEGRATED ACCEPTANCE PENDING | PR #50 head `da47bf500a91d6bad7dde3c1845db28088b845b5`: 440 tests passed in PR CI. PR #51 head `31887914025cbeed8b8361f36729744cbf14938c`: 341 tests passed in PR CI. PR #52 head `7f1fb60c9889b43970f04b7549220b955622ce9e`: 477 tests passed in push CI. PR #53 head `62042e1e3f50849e42e2499de35758e9dacba803`: 480 tests passed in push CI. PR #54 head `0bb9115aff66bbed33cc141f87e4f77043e73fc4`: 488 tests passed in push CI. PR #55 head `d5c28ae9811fe6a3cf684b8c9ef691f9fc2626ad`: 481 tests passed in push CI. PR #56 head `31326358103e6934f349f7a36f6158e60b016485`: 488 tests passed in push run `51549537351`. The PR-event CI for #52–#56 is not verified. #54 and #56 are diverged from their base branches and GitHub currently reports them not mergeable. GPG/AES-256 round-trip is covered in CI; real encrypted-state restore and live workflow tests remain pending. |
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
| HFT multi-day market-context trend | PASS IN AUTOMATED TESTS; CONTEXT ONLY | PR #52 adds a CLI report for repeated attributed-symbol snapshots. It requires three distinct UTC days across at least 48 hours, uses a seven-day lookback and 48-hour latest-data freshness, rejects mixed symbols and unverified attribution, and isolates stale/malformed records. It reports exchange context only and cannot establish company activity or generate commercial metrics. |
| Explicit HFT article review workflow | PASS IN AUTOMATED TESTS; ANALYST CONTROLLED | PR #55 adds one-time immutable approval/rejection for fresh HFT article candidates. Approval requires analyst attestation of exact company attribution, claim-level attribution of the selected excerpt, and independent publisher ownership/editorial control, plus a reviewer-supplied score/method/confidence and valid publication date. It atomically creates HFT-scoped reviewed evidence, a commercial metric and audit record; stale, affiliated, same-publisher and duplicate candidates are blocked. |
| HFT external article corroboration | PASS IN AUTOMATED TESTS; NOT QUALIFICATION-READY | PR #52 adds bounded linked-article fetching, exact company attribution, 90-day freshness, explicit HFT activity phrase checks, publisher/duplicate-content warnings, immutable audit storage, CLI and run-cycle integration. **477 tests pass** on PR #52 head `7f1fb60c9889b43970f04b7549220b955622ce9e` (push run `51543470264`). Results remain unreviewed and non-qualifying; editorial independence and current trading activity are not certified. |
| Crypto-payment metric claim review | PASS IN AUTOMATED TESTS; ANALYST CONTROLLED | PR #53 hardens first-party numeric claim extraction and reporting-period matching; PR #54 adds one-time immutable approval/rejection. Approval requires an explicit reporting period and reviewer-supplied score, method, confidence and observation timestamp; it atomically creates crypto-payment evidence and a reviewed metric. Raw amounts are never converted into scores. |
| First-party verification evidence review | PASS IN AUTOMATED TESTS; ANALYST CONTROLLED | PR #56 adds a one-time review of fresh official-domain assessments for both pipelines. A reviewer confirms exact company identity and claim-level attribution; approval atomically promotes only the verified pipeline claims into evidence and writes an immutable review/audit record. It creates no commercial metrics or qualification decision. |
| Autonomous evidence verification | PARTIAL; NOT QUALIFICATION-READY | PR #50 adds deterministic first-party domain/identity/freshness/wording assessments and persists them as immutable, UNREVIEWED, non-qualifying audit records. PR #52 adds bounded HFT external-article attribution, freshness, wording and publisher-relationship candidates with immutable storage. These establish provenance and candidate corroboration, not truth or certified editorial independence. No automated promotion into qualification evidence or commercial metrics is allowed; qualification still consumes explicitly reviewed evidence and metrics only. |
| Default-branch deployment | PASS | PR #45 is merged into `main`; the default-branch regression run passed. Workflows remain manual-only until the durable database and live acceptance gates pass. |

## Current integration branch

PR #50 (`build/first-party-source-verifier`) extends the cycle with bounded new-domain homepage research, same-domain Organization JSON-LD identity candidates, explicit analyst approval/rejection, atomic source-signal linking and pipeline initialization, and a seven-day homepage refresh cooldown with a manual override. PR #52 (`build/hft-external-corroboration`) is stacked on PR #50 and adds HFT external article corroboration. The crypto-payment branch chain is PR #53 → PR #54; the HFT/first-party branch chain is PR #55 → PR #56. PR #51 is an independent main-based encrypted-state integrity change. Current compare checks show #52 diverged (53 ahead / 7 behind), #53 diverged (17 ahead / 5 behind), #54 diverged (19 ahead / 5 behind), #55 diverged (27 ahead / 5 behind), and #56 diverged (22 ahead / 9 behind). The current heads of #52–#56 have successful push-triggered test runs but no recorded `pull_request`-event CI runs. GitHub currently reports #54 and #56 as not mergeable; the other PRs' mergeable flags do not substitute for integrated validation. The repository disallows GitHub's built-in update-branch operation. Do not merge or force-update until the histories are reconciled and the integrated PR-event/merge-queue checks pass. All remain unmerged. The cycle itself still does not create company records or activate schedules.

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
