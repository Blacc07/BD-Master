# Encrypted SQLite state: owner-operated restore drill

The encrypted-state workflow is a controlled SQLite pilot, not a managed
database. CI tests cryptographic round-trips, but production acceptance also
requires the repository owner to verify the GitHub Actions secret and a real
restore from the private state branch.

## 1. Configure the encryption secret

1. Generate a strong, unique passphrase using a password manager or approved
   secret manager.
2. In the private GitHub repository, open **Settings → Secrets and variables
   → Actions → New repository secret**.
3. Set the exact name `BD_MASTER_STATE_KEY` and paste the passphrase into the
   secret-value field.
4. Save it. Do not put the passphrase in source files, workflow inputs, issue
   comments, logs, command-line arguments, or this chat. Do not reuse a personal
   account password.

The workflow fails closed if the secret is missing. The secret value is never
printed by the workflow.

## 2. First manual state initialization

After the encrypted-state integrity workflow change is integrated into
`main`:

1. Open **Actions → daily-discovery → Run workflow**.
2. Select the `main` branch only. The workflow itself checks that it is running
   from `refs/heads/main` before accessing production state.
3. Confirm the run completes successfully.
4. Inspect the private `bd-master-state` branch. It must contain only the
   encrypted SQLite artifact `bd_master.sqlite3.gpg`, not a plaintext
   `.sqlite3` database.
5. Confirm the workflow logs show integrity checks before and after use,
   successful GPG decrypt/byte comparison, and successful encrypted-state
   publication.

The workflow remains manual-only. Do not add a schedule during this drill.

## 3. Verify restore on a second run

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

## 5. Off-site backup and recovery

The code supports verified encrypted S3 upload/download, but no live bucket,
workload role or credentials are configured by this repository change. Before
sustained production, configure a private bucket, least-privilege workload
identity, encryption policy, versioning/retention, audit logs, and a separate
restore drill. Do not treat the private Git branch as the only disaster
recovery copy.

## Acceptance criteria

The operational gate passes only when:

- `BD_MASTER_STATE_KEY` is configured in GitHub Actions secrets.
- Two consecutive manual `main` workflow runs prove restore and republish.
- The private state branch contains ciphertext only.
- A separate-target restore passes integrity and foreign-key checks.
- A wrong-passphrase test leaves the destination untouched.
- An independent protected backup and off-site recovery plan are verified.

Until these steps are completed, encrypted persistence is implemented but
operational acceptance remains pending. Keep production schedules disabled.
