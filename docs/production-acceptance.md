# Production acceptance gates

This checklist distinguishes automated test coverage from verified operational
readiness. A green unit-test run alone is not a production release.

## Current status

| Gate | Status | Evidence / remaining work |
|---|---|---|
| Regression suite and state crypto | PASS in CI | The default-branch suite and GPG/AES-256 round-trip pass; the latest commit-specific Actions run remains the source of the current test count. |
| Pipeline separation | PASS in automated tests | Each pipeline has independent hard checks, metric dimensions, evidence claims, and submissions. |
| Candidate/evidence separation | PASS in current design | RSS, first-party research, new-domain, and external-corroboration candidates remain unreviewed and non-qualifying. |
| Stale evidence and metric handling | PASS in automated tests | Stale facts are excluded; a later ineligible decision supersedes an earlier eligible submission. |
| Scheduled error visibility | PASS in PR #42 | `evaluate-ready --fail-on-error` exits non-zero when any company/pipeline evaluation fails. |
| Git data hygiene | PASS on main | Plaintext SQLite is not committed to Git; the workflow stores only GPG/AES-256 ciphertext on a separate private state branch. |
| SQLite state integrity guards | PASS in CI; operational workflow test pending | Read-only `integrity_check` and `foreign_key_check` run after restore and after qualification; the encrypted artifact is decrypted, byte-compared, and checked again before state-branch publication. A manual end-to-end Actions run is still required. |
| Persistent encrypted state | IMPLEMENTED; OPERATIONAL TEST PENDING | The manual workflow stores only GPG/AES-256 ciphertext on private branch `bd-master-state`. It requires the `production-state` GitHub Actions environment and an environment-scoped `BD_MASTER_PRODUCTION_STATE_KEY`; the same secret must NOT exist at repository scope. Before any dispatch, a repository administrator must pre-create that environment, restrict deployment branches to `main` only, and configure required reviewers if available. An absent or unconfigured environment secret causes a safe failure. The workflow also checks out `main` and rejects non-main dispatch refs, but that in-file guard is defense-in-depth, not the credential trust boundary. CI validates the encryption round-trip. Run the workflow once, verify restore on a second run, confirm integrity checks pass, and create an independent backup before sustained production. This is an encrypted SQLite pilot, not a managed database.
| Live public-source smoke test | PENDING | Manual-only `live-smoke` workflow validates configured RSS/Atom feeds and runs both discovery pipelines in dry-run mode. It must be run after the workflow is present on the default branch. |
| Real-prospect end-to-end trial | PENDING | Test with attributable public sources for actual prospects in both pipelines; verify identity, every hard gate, all required metrics, decision provenance, dedupe, and internal submission behavior. No synthetic company may count as this trial. |
| Autonomous evidence verification | NOT YET PASS | Research candidates are not automatically promoted to reviewed evidence or metrics. Qualification currently consumes explicit reviewed evidence and metric observations. This must be solved without weakening source attribution or quality gates if fully autonomous qualification is required. |
| Default-branch deployment | PASS | PR #45 is merged into `main`; the default-branch regression run passed. Workflows remain manual-only until the durable database and live acceptance gates pass. |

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
`BD_MASTER_PRODUCTION_STATE_KEY` environment secret. Do not create that secret
at repository scope. A successful feed smoke test proves source availability,
not that real prospects qualify.

## Release rule

Do not call BD Master production-ready until all NOT YET PASS and PENDING
gates above have passing evidence, a durable database and restore procedure
are configured, and the required PR chain is integrated and validated on
`main`. Do not lower thresholds to manufacture a passing result.



## Encrypted-state integrity verification

The manual `daily-discovery` workflow performs read-only SQLite integrity and
foreign-key checks after restoring an existing encrypted state database and
again after discovery/qualification. Before publishing the next encrypted
state snapshot, it decrypts the generated ciphertext into a temporary file,
compares it byte-for-byte with the database snapshot, and runs the same
integrity checks against the decrypted copy. A failed check stops the workflow
before the encrypted state branch is updated.

The verifier is also available locally:

```bash
python scripts/verify_sqlite_state.py data/bd_master.sqlite3
```

A successful check confirms SQLite structural integrity and foreign-key
consistency only. It does not prove that the database contains complete,
accurate, or current prospect evidence, and it does not replace an independent
backup or a tested disaster-recovery restore.
