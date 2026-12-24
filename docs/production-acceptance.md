# Production acceptance gates

This checklist distinguishes automated test coverage from verified operational
readiness. A green unit-test run alone is not a production release.

## Current status

| Gate | Status | Evidence / remaining work |
|---|---|---|
| Regression suite and state crypto | PASS on current PR #50 head | **440 tests passed** on PR #50 head `da47bf500a91d6bad7dde3c1845db28088b845b5` in pull-request CI; GPG/AES-256 encryption check passed.; GPG/AES-256 encrypt/decrypt round-trip passed. |
| Pipeline separation | PASS in automated tests | Each pipeline has independent hard checks, metric dimensions, evidence claims, and submissions. |
| Candidate/evidence separation | PASS in current design | RSS, first-party research, new-domain, JSON-LD identity, and external-corroboration candidates remain unreviewed and non-qualifying. Explicit analyst approval is required to onboard a new company; the resulting pipeline opportunity starts `REVIEW_REQUIRED`. |
| Stale evidence and metric handling | PASS in automated tests | Stale facts are excluded; a later ineligible decision supersedes an earlier eligible submission. |
| Scheduled error visibility | PASS in PR #42 | `evaluate-ready --fail-on-error` exits non-zero when any company/pipeline evaluation fails. |
| Git data hygiene | PASS on main | Plaintext SQLite is not committed to Git; the workflow stores only GPG/AES-256 ciphertext on a separate private state branch. |
| Persistent encrypted state | IMPLEMENTED; OPERATIONAL TEST PENDING | The manual workflow stores only GPG/AES-256 ciphertext on private branch `bd-master-state`; CI validates the encryption round-trip. An administrator must configure the protected `production-state` Actions environment, restrict deployments to `main`, and add environment secret `BD_MASTER_PRODUCTION_STATE_KEY` (not a repository-level secret). Then run the workflow, verify a second-run restore, complete a separate-target restore drill, and create an independent off-site backup. This is an encrypted SQLite pilot, not a managed database. |
| Live public-source smoke test | PENDING | Manual-only `live-smoke` workflow validates configured RSS/Atom feeds and runs both discovery pipelines in dry-run mode. It must be run after the workflow is present on the default branch. |
| Real-prospect end-to-end trial | PENDING | Test with attributable public sources for actual prospects in both pipelines; verify identity, every hard gate, all required metrics, decision provenance, dedupe, and internal submission behavior. No synthetic company may count as this trial. |
| Approved-company research queue | PASS in automated tests | Analyst-approved `REVIEW_REQUIRED` opportunities are automatically queued for their first pipeline-specific homepage assessment on the next cycle, even without a fresh RSS mention. HFT and crypto-payment queues are isolated; already assessed opportunities leave the initial-research queue. |
| HFT multi-day market-context trend | PASS IN AUTOMATED TESTS; CONTEXT ONLY | PR #52 adds a CLI report for repeated attributed-symbol snapshots. It requires three distinct UTC days across at least 48 hours, uses a seven-day lookback and 48-hour latest-data freshness, rejects mixed symbols and unverified attribution, and isolates stale/malformed records. It reports exchange context only and cannot establish company activity or generate commercial metrics. |
| Explicit HFT article review workflow | PASS IN AUTOMATED TESTS; ANALYST CONTROLLED | PR #55 adds one-time immutable approval/rejection for fresh HFT article candidates. Approval requires analyst attestation of exact company attribution, claim-level attribution of the selected excerpt, and independent publisher ownership/editorial control, plus a reviewer-supplied score/method/confidence and valid publication date. It atomically creates HFT-scoped reviewed evidence, a commercial metric and audit record; stale, affiliated, same-publisher and duplicate candidates are blocked. |
| HFT external article corroboration | PASS IN AUTOMATED TESTS; NOT QUALIFICATION-READY | PR #52 adds bounded linked-article fetching, exact company attribution, 90-day freshness, explicit HFT activity phrase checks, publisher/duplicate-content warnings, immutable audit storage, CLI and run-cycle integration. **477 tests passed** on PR #52 head `7f1fb60c9889b43970f04b7549220b955622ce9e` in push CI; the PR-event run against the current #50 base remains unverified. Results remain unreviewed and non-qualifying; editorial independence and current trading activity are not certified. |
| Autonomous evidence verification | PARTIAL; NOT QUALIFICATION-READY | PR #50 adds deterministic first-party domain/identity/freshness/wording assessments and persists them as immutable, UNREVIEWED, non-qualifying audit records. PR #52 adds bounded HFT external-article attribution, freshness, wording and publisher-relationship candidates with immutable storage. These establish provenance and candidate corroboration, not truth or certified editorial independence. No automated promotion into qualification evidence or commercial metrics is allowed; qualification still consumes explicitly reviewed evidence and metrics only. |
| Default-branch deployment | PASS | PR #45 is merged into `main`; the default-branch regression run passed. Workflows remain manual-only until the durable database and live acceptance gates pass. |

## Current integration branch

PR #50 (`build/first-party-source-verifier`) extends the cycle with bounded new-domain homepage research, same-domain Organization JSON-LD identity candidates, explicit analyst approval/rejection, atomic source-signal linking and pipeline initialization, and a seven-day homepage refresh cooldown with a manual override. PR #52 (`build/hft-external-corroboration`) is stacked on PR #50 and adds HFT external article corroboration to the bounded cycle. PR #55 (`build/hft-corroboration-review`) is stacked on PR #52 and adds the explicit analyst approval path. These remain unmerged; integrate PR #50, then #52, then #55. The cycle itself still creates no company records and does not activate schedules.

## Safe live smoke test

After the workflow is integrated into the default branch, manually run
**Actions → live-smoke → Run workflow**. It:

1. Runs the regression suite.
2. Checks live enabled RSS/Atom endpoints.
3. Runs the dual-pipeline discovery cycle in dry-run mode against a temporary
   database.
4. Uploads a short-lived report artifact.

The live smoke test does not persist prospects, create decisions, send
outreach, trade, or move funds. The scheduled discovery workflow must remain disabled until the protected `production-state` environment and `BD_MASTER_PRODUCTION_STATE_KEY` environment secret are independently verified. A successful feed smoke test proves source
availability, not that real prospects qualify.

## Release rule

Do not call BD Master production-ready until all NOT YET PASS and PENDING
gates above have passing evidence, a durable database and restore procedure
are configured, the latest PR #50 changes and required dependency chain are
integrated and validated on `main`, and both pipelines pass real-prospect
end-to-end acceptance. Do not lower thresholds to manufacture a passing result.
