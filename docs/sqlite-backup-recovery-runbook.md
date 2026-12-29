# SQLite backup and recovery operator runbook

## Purpose and limits

This runbook covers the hostless, manually operated SQLite recovery path. It does not make GitHub Actions state a substitute for an independently held offline recovery copy. Never store plaintext databases, encryption keys, passphrases, recovery codes, or customer secrets in Git.

## Before enabling production state

1. Confirm the GitHub Actions environment `production-state` exists.
2. Restrict its deployment branches/tags to `main` only.
3. Confirm the state-encryption secret is environment-scoped, not repository-scoped. Never print or paste its value into an issue, log, chat, or command transcript.
4. Ensure the `bd-master-state` branch is protected against force-push/deletion as appropriate for the state workflow and contains only encrypted snapshot files and non-sensitive metadata.
5. Keep the independent offline recovery passphrase separate from the GitHub Actions secret. Use a different secret for the report-encryption and analyst-key roles.
6. Review the exact workflow YAML and permissions before the first manual dispatch.

## First controlled bootstrap

1. From GitHub, open Actions → daily-discovery → Run workflow.
2. Select `main`; do not dispatch from a feature branch.
3. Confirm the run uses the `production-state` environment and completes the secret validation, encrypted-state restore (empty state is permitted only by the workflow's explicit bootstrap path), discovery, integrity verification, encryption and ciphertext-only publication steps.
4. Inspect the run summary and branch tree. Confirm a ciphertext snapshot was published; do not download/decrypt it on a shared machine.
5. Do not treat a successful workflow badge as proof of independent recoverability.

## Second-run persistence test

1. Dispatch the same workflow on `main` again, without changing or deleting the state branch.
2. Confirm it restores the previous encrypted snapshot, verifies SQLite integrity, completes a new bounded cycle and publishes a new encrypted snapshot.
3. Verify the state branch has the expected new snapshot/manifest and that no plaintext database or key material was committed.
4. Retain both run URLs and the exact main commit SHA in the acceptance record.

## Isolated restore and wrong-key drill

1. Run Actions → restore-drill on `main` only after a valid encrypted snapshot exists.
2. Confirm it restores to a fresh temporary target, runs SQLite integrity and foreign-key checks, and rejects a deliberately incorrect key.
3. Confirm the wrong-key path does not publish or overwrite a destination.
4. Retain the run URL and summary. The drill must not mutate the production state branch.

## Independent offline copy

1. On an owner-controlled device, use the documented CLI encrypted-backup command to create an AES-256 encrypted copy of the SQLite database.
2. Verify the backup by restoring it to a different, empty local path and running the read-only SQLite integrity verifier.
3. Copy only the encrypted backup to removable/offline storage. Keep its recovery passphrase in a separate secure location.
4. Disconnect the storage after verification. Do not store the only copy and its passphrase together.
5. Record date, source commit, backup checksum, restore result and storage location (not the key or sensitive path).

## Recovery acceptance evidence

Release evidence must include: two successful production-state runs on `main`; one successful isolated restore/wrong-key drill; one independently verified offline restore; exact commit SHAs and workflow URLs; confirmation that the state branch contains ciphertext only; and a named human recovery owner.

If any step fails, stop production dispatch, preserve the existing encrypted snapshot, capture redacted logs and investigate. Do not delete, rewrite or force-push the state branch to make a failed check appear successful.
