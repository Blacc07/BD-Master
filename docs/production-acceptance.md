# Production acceptance gates

This checklist distinguishes automated test coverage from verified operational
readiness. A green unit-test run alone is not a production release.

## Current status

| Gate | Status | Evidence / remaining work |
|---|---|---|
| Regression suite and state crypto | PASS on PR #50 code head; latest docs-only head awaiting CI | 396 tests passed on commit `44d4f1a`; the GPG/AES-256 encrypt/decrypt round-trip passed. The latest PR head includes documentation-only changes and must retain green CI. |
| Pipeline separation | PASS in automated tests | Each pipeline has independent hard checks, metric dimensions, evidence claims, and submissions. |
| Candidate/evidence separation | PASS in current design | RSS, first-party research, new-domain, JSON-LD identity, and external-corroboration candidates remain unreviewed and non-qualifying. Explicit analyst approval is required to onboard a new company; the resulting pipeline opportunity starts `REVIEW_REQUIRED`. |
| Stale evidence and metric handling | PASS in automated tests | Stale facts are excluded; a later ineligible decision supersedes an earlier eligible submission. |
| Scheduled error visibility | PASS in PR #42 | `evaluate-ready --fail-on-error` exits non-zero when any company/pipeline evaluation fails. |
| Git data hygiene | PASS on main | Plaintext SQLite is not committed to Git; the workflow stores only GPG/AES-256 ciphertext on a separate private state branch. |
| Persistent encrypted state | IMPLEMENTED; OPERATIONAL TEST PENDING | The manual workflow stores only GPG/AES-256 ciphertext on private branch `bd-master-state`; CI validates the encryption round-trip. Configure repository secret `BD_MASTER_STATE_KEY`, run the workflow once, verify restore on a second run, and create an independent backup before sustained production. This is an encrypted SQLite pilot, not a managed database. |
| Live public-source smoke test | PENDING | Manual-only `live-smoke` workflow validates configured RSS/Atom feeds and runs both discovery pipelines in dry-run mode. It must be run after the workflow is present on the default branch. |
| Real-prospect end-to-end trial | PENDING | Test with attributable public sources for actual prospects in both pipelines; verify identity, every hard gate, all required metrics, decision provenance, dedupe, and internal submission behavior. No synthetic company may count as this trial. |
| Approved-company research queue | PASS in automated tests | Analyst-approved `REVIEW_REQUIRED` opportunities are automatically queued for their first pipeline-specific homepage assessment on the next cycle, even without a fresh RSS mention. HFT and crypto-payment queues are isolated; already assessed opportunities leave the initial-research queue. |
| Autonomous evidence verification | NOT YET PASS | First-party and external research observations, identity candidates, and contact candidates remain non-qualifying. Qualification consumes explicitly reviewed, pipeline-scoped evidence and reviewed commercial metrics only. A future autonomous evidence-verification layer must establish source attribution, claim support, freshness, and independence before any claim can enter qualification; do not promote raw page text or discovery candidates. |
| Default-branch deployment | PASS | PR #45 is merged into `main`; the default-branch regression run passed. Workflows remain manual-only until the durable database and live acceptance gates pass. |

## Current integration branch

PR #50 (`build/first-party-source-verifier`) extends the cycle with bounded new-domain homepage research, same-domain Organization JSON-LD identity candidates, explicit analyst approval/rejection, atomic source-signal linking and pipeline initialization, and a seven-day homepage refresh cooldown with a manual override. These additions remain on the unmerged PR branch until reviewed and integrated. The cycle itself still creates no company records and does not activate schedules.

## Safe live smoke test

After the workflow is integrated into the default branch, manually run
**Actions → live-smoke → Run workflow**. It:

1. Runs the regression suite.
2. Checks live enabled RSS/Atom endpoints.
3. Runs the dual-pipeline discovery cycle in dry-run mode against a temporary
   database.
4. Uploads a short-lived report artifact.

The live smoke test does not persist prospects, create decisions, send
outreach, trade, or move funds. The scheduled discovery workflow additionally
requires the `BD_MASTER_STATE_KEY` repository secret before it can run. A successful feed smoke test proves source
availability, not that real prospects qualify.

## Release rule

Do not call BD Master production-ready until all NOT YET PASS and PENDING
gates above have passing evidence, a durable database and restore procedure
are configured, the latest PR #50 changes and required dependency chain are
integrated and validated on `main`, and both pipelines pass real-prospect
end-to-end acceptance. Do not lower thresholds to manufacture a passing result.
