# Temporary production workflow safety guard

**Status: production bootstrap intentionally disabled pending hardened workflow integration.**

The legacy `.github/workflows/daily-discovery.yml` consumed the repository-level
`BD_MASTER_STATE_KEY`, granted workflow-wide `contents: write`, and uploaded a
readiness report without report encryption. These properties are not acceptable
for a public repository handling prospect and operational data.

This focused change replaces the legacy workflow with a manual, fail-closed
guard. Dispatching it performs no checkout, secret access, database restore,
discovery, artifact upload, or Git push. The default token permission is
read-only. It exits with a clear error so operators cannot mistake a skipped
or partial run for successful production work.

## Re-enabling production safely

Do not remove this guard merely to make the Actions page green. Production
execution can be restored only after all of the following are reviewed and
tested on the current default branch:

1. Environment-scoped `production-state` deployment restriction to `main`.
2. Three distinct environment-only secrets, validated before any state access.
3. Job-scoped least-privilege write permission, not workflow-wide write.
4. Encrypted state and encrypted report publication; no plaintext artifacts.
5. Strict state-branch shape validation and SQLite integrity checks before and after use.
6. A manual isolated restore drill proving correct-key recovery and wrong-key rejection.
7. Two consecutive manual production-state runs and a separate recovery copy.
8. Independent review of workflow changes and security-sensitive restore code.

Until then, the safe operator action is **not to dispatch production discovery**.
The live-source smoke test, which uses a temporary database and dry-run mode,
is a separate non-production acceptance gate and should be integrated/run
independently.

This guard does not claim BD Master is production-ready. It deliberately
prevents unsafe production execution while the hardened replacement is
prepared.
