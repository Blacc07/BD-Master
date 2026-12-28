# Encrypted SQLite state: owner-operated restore drill

The encrypted-state workflow is a controlled SQLite pilot, not a managed
database. CI tests cryptographic round-trips, but production acceptance also
requires the repository owner to configure a protected GitHub Actions
environment and verify a real restore from the encrypted state branch.

## Automated read-only restore drill

The manual `restore-drill` workflow is available on `main` when the protected `production-state` environment contains `BD_MASTER_PRODUCTION_STATE_KEY`. Public repository visibility is supported: the workflow reads only the encrypted state branch, uses temporary runner-local plaintext, publishes no artifact and does not print database contents. It fetches the encrypted state branch, confirms that the branch contains only `bd_master.sqlite3.gpg`, decrypts a comparison copy to a runner-temporary source path, and invokes BD Master's `db-restore` command to publish into a distinct restore target. It verifies the restored target's SQLite integrity and foreign keys, compares its bytes with the decrypted source, then invokes the same application restore command with a wrong key and proves that no destination file is published. It does not upload artifacts, push state, run discovery, or alter the state branch. This is a useful automated preflight, but it does not replace the separate-machine/off-site restore and application-level reconciliation described below.

## 1. Configure the protected production-state environment

1. Generate a strong, unique passphrase using a password manager or approved
   secret manager.
2. In the public GitHub repository, open **Settings → Environments** and
   create an environment named `production-state`.
3. Restrict deployment branches/tags for that environment to the `main`
   branch only. If available, require an independent reviewer for deployments.
4. In the `production-state` environment's secrets, add the exact name
   `BD_MASTER_PRODUCTION_STATE_KEY` and paste its unique passphrase into the
   secret-value field.
5. Add `BD_MASTER_REPORT_ENCRYPTION_KEY` and `BD_MASTER_ANALYST_KEY` to the
   same environment. Generate three distinct high-entropy values, each at
   least 32 UTF-8 bytes. The report key protects public lead-report artifacts;
   the analyst key authenticates autonomous qualification decisions.
6. Do **not** create repository-level secrets with any of these names. The
   workflows must receive all three keys only from the protected environment.
7. Save and independently verify the environment's deployment policy and
   secret scope in GitHub Settings before dispatching the workflow.

Do not put the passphrase in source files, workflow inputs, issue comments,
logs, command-line arguments, or this chat. Do not reuse a personal account
password. Supply a single-line passphrase; backup and restore reject carriage returns, line feeds, and NUL bytes because GPG reads the secret through a line-oriented file descriptor. The workflow fails closed if the protected environment or its secret
is missing. The secret value is never printed by the workflow. The in-file
default-branch check is defense-in-depth; the environment deployment policy is
the credential trust boundary.

## 2. First manual state initialization

After the encrypted-state integrity workflow change is integrated into
`main`:

1. Open **Actions → daily-discovery → Run workflow**.
2. Select the `main` branch only. GitHub's pre-configured `production-state`
   environment must also restrict deployments to `main`; the workflow's
   in-file branch check is defense-in-depth only.
3. Confirm the run completes successfully.
4. Inspect the `bd-master-state` branch. It must contain only the
   encrypted SQLite artifact `bd_master.sqlite3.gpg`, not a plaintext
   `.sqlite3` database.
5. Confirm the workflow logs show integrity checks before and after use,
   successful GPG decrypt/byte comparison, and successful encrypted-state
   publication.

The workflow remains manual-only. Do not add a schedule during this drill.

## 3. Run the isolated application restore drill

After the first successful initialization has created `bd-master-state`, run **Actions → restore-drill** on `main`. Confirm that it restores into a distinct temporary destination, passes SQLite integrity and foreign-key checks, byte-compares with the decrypted source, rejects a wrong key and leaves no destination file. This drill must not change the state branch.

## 4. Verify restore on a second run

Run **Actions → daily-discovery** again from `main`. The second run must fetch
and decrypt the state created by the first run, pass the pre-use integrity
check, complete discovery/qualification, pass the post-use check, and publish
a newly verified encrypted artifact.

A successful first initialization without a successful second-run restore is
not sufficient.

## 4. Separate-target restore drill

Before sustained production use, download a known encrypted backup to a
separate machine or isolated working directory and restore it to a new target
database path. Never restore over the only state copy.

- Use the repository's `db-backup`, `db-restore`, and `db-check` commands
  with `BD_MASTER_BACKUP_PASSPHRASE` supplied through the process environment
  or a secret manager.
- Verify both SQLite `integrity_check` and `foreign_key_check` on the
  restored target.
- Confirm the restored company, evidence, review, decision and submission
  records reconcile with the source backup.
- Test a wrong passphrase against a disposable target and confirm that no
  destination database is published or overwritten.
- Record the backup identifier, restore target, timestamps and outcome.

## 5. Independent backup and recovery

An independent recovery copy is required before sustained production, but AWS
or S3 is not a mandatory deployment dependency. Use an existing access-
controlled off-site backup location or approved encrypted removable/offline
storage, with a separate recovery credential and a documented retention policy.
Do not treat the public Git repository's encrypted state branch as the only
disaster-recovery copy.

BD Master also supports verified S3 upload/download as an optional future
integration. If you choose S3, use a private bucket, least-privilege workload
identity, encryption policy, versioning/retention, audit logs and a separate
restore drill. Do not provision AWS solely to satisfy this release gate.

## Acceptance criteria

The operational gate passes only when:

- The pre-created `production-state` environment restricts deployments to
  `main` only.
- All three distinct, high-entropy keys
  (`BD_MASTER_PRODUCTION_STATE_KEY`, `BD_MASTER_REPORT_ENCRYPTION_KEY`,
  `BD_MASTER_ANALYST_KEY`) are configured as environment secrets, each at
  least 32 UTF-8 bytes, with no repository-level secret of the same names.
- Two consecutive manual `main` workflow runs prove restore and republish.
- The `bd-master-state` branch contains ciphertext only.
- A separate-target restore passes integrity and foreign-key checks.
- A wrong-passphrase test leaves the destination untouched.
- An independent protected backup and off-site recovery plan are verified.

Until these steps are completed, encrypted persistence is implemented but
operational acceptance remains pending. Keep production schedules disabled.


Before uploading a backup, run the read-only bucket protection preflight:

```bash
python -m bd_master db-backup-protection-check --bucket YOUR_PRIVATE_BUCKET --minimum-retention-days 30
```

It requires S3 bucket versioning and a default Object Lock COMPLIANCE retention rule of at least the requested number of days. This command only inspects configuration; it does not create or modify a bucket, grant credentials, upload a backup, or perform a restore. Preserve its output with the recovery-drill record, then separately verify the actual object version and restore process.

The upload command also verifies the individual object's retention metadata after upload and fails unless S3 reports `ObjectLockMode=COMPLIANCE` with a retain-until timestamp at least 30 days ahead. The minimum can be increased explicitly with `--minimum-retention-days`; the CLI and API reject values below 30 days.

Downloads are subject to the same 30-day minimum Object Lock COMPLIANCE check: the downloader verifies the object's mode and retention duration from S3's LastModified timestamp before downloading any bytes. Increase the minimum with `--minimum-retention-days` when policy requires a longer retention period.

The downloader pins the retrieval to the exact non-null S3 VersionId returned by the metadata check, then verifies that GetObject returned that same version before publishing. This avoids a key being overwritten between HEAD and GET and causing the restore to consume a different object.


### Version-pinned S3 upload verification

The uploader uses the S3 `PutObject` API and records the concrete non-null `VersionId` returned by that exact write. It then calls `HeadObject` with that version ID and verifies the returned version, byte count, SHA-256 metadata, server-side encryption, and COMPLIANCE retention. It no longer verifies whichever version happens to be current at the key after a generic `aws s3 cp`; a concurrent later write therefore cannot substitute its object for the upload being verified.

The current single-request uploader is intentionally limited to S3's 5 GB `PutObject` maximum. Larger backup files fail before any S3 request; multipart upload is not implemented. Do not bypass this limit with a generic copy command, because doing so would lose the upload-response version pinning guarantee. A separately reviewed multipart implementation is required if the encrypted database grows beyond the limit.

The uploader also rewinds the anchored source descriptor after hashing it. Duplicated file descriptors share an underlying file offset; without the rewind, the subsequent CLI upload could read from EOF rather than the start of the encrypted artifact. A regression asserts the descriptor offset is zero when the PutObject subprocess starts.

The uploader snapshots the source descriptor's device, inode, size, modification time, and change time before hashing, then rechecks the identity after hashing and immediately before PutObject. If the anchored backup changes during preparation, the upload fails before publication. This narrows the local concurrent-mutation window; it is not a substitute for protecting the backup directory from untrusted writers.
