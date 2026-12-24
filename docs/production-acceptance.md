# Production acceptance gates

This checklist distinguishes automated test coverage from verified operational
readiness. A green unit-test run alone is not a production release.

## Current status

| Gate | Status | Evidence / remaining work |
|---|---|---|
| Regression suite and state crypto | PASS IN CI; OPERATIONAL ACCEPTANCE PENDING | HFT/first-party review chain PR #56 head `220bfe42c7812b213431008c4501101e9d83c66a`: **488 tests passed** in 13.16s. Separate crypto-payment precision/review chain PR #54 head `c89abd1331dadfbff07be00d2d7e7bd28c9c6453`: **487 tests passed**. GPG/AES-256 round-trip is covered in CI; real encrypted-state restore and live workflow tests remain pending. |
| Pipeline separation | PASS in automated tests | Each pipeline has independent hard checks, metric dimensions, evidence claims, and submissions. |
| Candidate/evidence separation | PASS IN AUTOMATED TESTS | RSS, first-party research, new-domain, JSON-LD identity, and external-corroboration candidates remain unreviewed and non-qualifying. A fresh, unambiguous same-domain Organization identity may create only a `REVIEW_REQUIRED` company shell; it creates no evidence, metric, decision, contact or submission. |
| Stale evidence and metric handling | PASS in automated tests | Stale facts are excluded; a later ineligible decision supersedes an earlier eligible submission. |
| Scheduled error visibility | PASS in PR #42 | `evaluate-ready --fail-on-error` exits non-zero when any company/pipeline evaluation fails. |
| Git data hygiene | PASS on main | Plaintext SQLite is not committed to Git; the workflow stores only GPG/AES-256 ciphertext on a separate private state branch. |
| SQLite state integrity guards | PASS IN CI; OPERATIONAL WORKFLOW TEST PENDING | PR #51 verifies restored state before use, checks integrity after discovery/qualification, and decrypts/byte-compares/rechecks the artifact before publication. A manual `main` workflow run and second-run restore are still required. |
| Persistent encrypted state | IMPLEMENTED; OPERATIONAL TEST PENDING | The manual workflow stores only GPG/AES-256 ciphertext on private branch `bd-master-state`; CI validates the encryption round-trip. Follow [`docs/encrypted-state-restore-drill.md`](encrypted-state-restore-drill.md) to configure `BD_MASTER_STATE_KEY`, verify two consecutive runs, perform a separate-target restore and establish an independent off-site backup. This is an encrypted SQLite pilot, not a managed database. |
| Live public-source smoke test | PENDING | Manual-only `live-smoke` workflow validates configured RSS/Atom feeds and runs both discovery pipelines in dry-run mode. It must be run after the workflow is present on the default branch. |
| Real-prospect end-to-end trial | PENDING | Follow [`docs/real-prospect-shadow-trial.md`](real-prospect-shadow-trial.md) using one genuine prospect per pipeline in an isolated database. Verify identity, every hard gate, all required metrics, decision provenance, dedupe and internal submission behavior. No synthetic company may count as this trial. |
| Review-required company research queue | PASS IN AUTOMATED TESTS | Both conservatively auto-onboarded and analyst-approved `REVIEW_REQUIRED` opportunities are queued for their first pipeline-specific homepage assessment on the next cycle, even without a fresh RSS mention. HFT and crypto-payment queues are isolated; already assessed opportunities leave the initial-research queue. |
| Conservative automatic company-shell onboarding | PASS IN AUTOMATED TESTS; NO QUALIFICATION EFFECT | PR #57 auto-creates a minimal company shell only from one fresh, unambiguous, same-domain Schema.org Organization candidate with standard HTTPS, eligible source signal, no domain/name collision, and supported organization type. The shell starts `REVIEW_REQUIRED` with score zero; identity candidates remain `UNREVIEWED`. Ambiguous, stale, duplicate or malformed candidates are blocked. |
| HFT multi-day market-context trend | PASS IN AUTOMATED TESTS; CONTEXT ONLY | PR #52 adds a CLI report for repeated attributed-symbol snapshots. It requires three distinct UTC days across at least 48 hours, uses a seven-day lookback and 48-hour latest-data freshness, rejects mixed symbols and unverified attribution, and isolates stale/malformed records. It reports exchange context only and cannot establish company activity or generate commercial metrics. |
| Explicit HFT article review workflow | PASS IN AUTOMATED TESTS; ANALYST CONTROLLED | PR #55 adds one-time immutable approval/rejection for fresh HFT article candidates. Approval requires analyst attestation of exact company attribution, claim-level attribution of the selected excerpt, and independent publisher ownership/editorial control, plus a reviewer-supplied score/method/confidence and valid publication date. It atomically creates HFT-scoped reviewed evidence, a commercial metric and audit record; stale, affiliated, same-publisher and duplicate candidates are blocked. |
| HFT external article corroboration | PASS IN AUTOMATED TESTS; NOT QUALIFICATION-READY | PR #52 adds bounded linked-article fetching, exact company attribution, 90-day freshness, explicit HFT activity phrase checks, publisher/duplicate-content warnings, immutable audit storage, CLI and run-cycle integration. **473 tests pass** on the PR head (latest validated head `99d86ef691f6475825b41a81cff3bdfb82e9fbd`). Results remain unreviewed and non-qualifying; editorial independence and current trading activity are not certified. |
| Crypto-payment metric claim review | PASS IN AUTOMATED TESTS; ANALYST CONTROLLED | PR #53 hardens first-party numeric claim extraction and reporting-period matching; PR #54 adds one-time immutable approval/rejection. Approval requires an explicit reporting period and reviewer-supplied score, method, confidence and observation timestamp; it atomically creates crypto-payment evidence and a reviewed metric. Raw amounts are never converted into scores. |
| First-party verification evidence review | PASS IN AUTOMATED TESTS; ANALYST CONTROLLED | PR #56 adds a one-time review of fresh official-domain assessments for both pipelines. A reviewer confirms exact company identity and claim-level attribution; approval atomically promotes only the verified pipeline claims into evidence and writes an immutable review/audit record. It creates no commercial metrics or qualification decision. |
| Autonomous evidence verification | PARTIAL; NOT QUALIFICATION-READY | PR #50 adds deterministic first-party domain/identity/freshness/wording assessments and persists them as immutable, UNREVIEWED, non-qualifying audit records. PR #52 adds bounded HFT external-article attribution, freshness, wording and publisher-relationship candidates with immutable storage. These establish provenance and candidate corroboration, not truth or certified editorial independence. No automated promotion into qualification evidence or commercial metrics is allowed; qualification still consumes explicitly reviewed evidence and metrics only. |
| Default-branch deployment | PASS | PR #45 is merged into `main`; the default-branch regression run passed. Workflows remain manual-only until the durable database and live acceptance gates pass. |

## Current integration branch

PR #50 (`build/first-party-source-verifier`) extends the cycle with bounded new-domain homepage research, same-domain Organization JSON-LD identity candidates, explicit analyst approval/rejection, atomic source-signal linking and pipeline initialization, and a seven-day homepage refresh cooldown with a manual override. PR #52 (`build/hft-external-corroboration`) is stacked on PR #50 and adds HFT external article corroboration to the bounded cycle. PR #52 (`build/hft-external-corroboration`) is stacked on PR #50. After #52, the crypto-payment branch chain is PR #53 → PR #54; the HFT/first-party branch chain is PR #55 → PR #56. PR #51 is an independent main-based encrypted-state integrity change. Integrate #50 first, then #52, then retarget/integrate each dependent chain in order; integrate #51 after independent review. All remain unmerged. The cycle itself still does not create company records or activate schedules.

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
