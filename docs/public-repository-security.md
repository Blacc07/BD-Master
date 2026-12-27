# Public-repository security and lead-report handling

BD Master intentionally operates from a public GitHub repository so the project can use the available public-repository CI allowance. Public visibility is not, by itself, a release blocker. Publishing plaintext commercial research is unacceptable, so the production workflow uses a ciphertext-only public surface.

## Required environment secrets

Create or use the GitHub Actions environment named `production-state`, restrict it to the `main` branch, and configure these as **environment secrets**, not repository secrets:

- `BD_MASTER_PRODUCTION_STATE_KEY`: high-entropy key used only for the encrypted SQLite state branch.
- `BD_MASTER_REPORT_ENCRYPTION_KEY`: a separate high-entropy key used only for report bundles.
- `BD_MASTER_ANALYST_KEY`: HMAC key used to authenticate autonomous qualification decisions.

Use three independently generated high-entropy values. The production preflight rejects any missing key, any key shorter than 32 UTF-8 bytes, line breaks or NUL characters, and any reused value across the state, report and analyst keys. Keep recovery copies in an approved password manager or offline secret store. Never put secret values in source, workflow arguments, issue comments, logs, artifacts or this document.

## What is public and what is protected

- Source code, workflow definitions, commit metadata, artifact names and artifact sizes are public.
- The `bd-master-state` branch must contain only `bd_master.sqlite3.gpg`; the discovery workflow checks this allowlist before restoring state, and its contents are encrypted with AES-256.
- The daily workflow redirects prospect-bearing command output away from Actions logs.
- It creates a `report-manifest.json` containing SHA-256 hashes, byte sizes, repository, exact commit SHA and workflow-run identity for every report; it then packages the manifest with the CSV and JSON lead/readiness reports, encrypts the archive with AES-256, verifies the decrypt/compare round-trip, deletes plaintext report files from the workspace, and uploads only the encrypted `.gpg` artifact.
- Public visitors may download that ciphertext artifact. Without the separate report key, they must not be able to read its contents. The workflow retains the artifact for 30 days; download it promptly if a durable business copy is required.
- Live smoke tests do not upload prospect output or print the dry-run report.
- Do not add `cat`, `tee`, debug dumps, plaintext artifact paths or unredacted prospect output to public workflows.

The public repository still exposes operational metadata (for example, when a run occurred and the encrypted artifact size). Do not put confidential customer data, credentials, private contact details or secrets into commit messages or artifact names.

## Download and decrypt a lead-report bundle

1. Open the repository's **Actions** tab and select the successful `daily-discovery` run.
2. Download the artifact named `bd-master-encrypted-lead-reports`. The downloaded file is `bd-master-reports.tar.gz.gpg`.
3. On a trusted local machine with GnuPG installed, make the report key available through a protected local secret manager as the environment variable `BD_MASTER_REPORT_ENCRYPTION_KEY`.
4. Decrypt the bundle using a permission-restricted temporary key file:

```bash
set -euo pipefail
umask 077
keyfile="$(mktemp)"
archive="bd-master-reports.tar.gz"
trap 'rm -f "$keyfile"' EXIT
: "${BD_MASTER_REPORT_ENCRYPTION_KEY:?Set the report key in your local secret manager first}"
printf '%s' "$BD_MASTER_REPORT_ENCRYPTION_KEY" > "$keyfile"
gpg --batch --yes --pinentry-mode loopback \
  --passphrase-file "$keyfile" \
  --decrypt --output "$archive" bd-master-reports.tar.gz.gpg
tar -tzf "$archive"
mkdir -p bd-master-reports
tar -xzf "$archive" -C bd-master-reports
rm -f "$archive"
```

The extracted bundle contains `service-prospects.csv`, `service-prospects-run-report.json`, `autonomous-run-report.json`, `portfolio-readiness.json` and `report-manifest.json`. Verify every report hash before importing or sharing it; from the extracted directory run:

```bash
python -c 'import json,hashlib,pathlib; m=json.load(open("report-manifest.json")); assert all(hashlib.sha256(pathlib.Path(x["path"]).read_bytes()).hexdigest()==x["sha256"] for x in m["files"]); print("Report hashes verified")'
```

Confirm the manifest commit SHA and workflow-run ID match the Actions run you downloaded. Treat the extracted directory as confidential business data and store it only in an access-controlled location. Remove local plaintext copies when no longer needed.

## Key rotation and incident response

If either key is exposed or suspected compromised:
1. Stop scheduled discovery and do not publish further reports/state.
2. Generate a new high-entropy key and update the matching environment secret.
3. Preserve required encrypted artifacts and audit evidence under the incident process.
4. Re-encrypt the latest trusted SQLite state with the new state key before resuming.
5. Treat historical report artifacts as compromised if the old report key was exposed; remove accessible artifacts where possible and assess any copies already downloaded.
6. Record the rotation and verify a restore/decryption drill before resuming.

## Release checks for public operation

- Confirm the environment is restricted to `main` and all three secrets are environment-scoped.
- Confirm no plaintext prospect output appears in Actions logs.
- Confirm the report artifact contains only ciphertext and that the local decryption procedure works for an authorized operator.
- Confirm the state branch contains exactly one encrypted database file.
- Run the production `db-restore` drill to a separate destination and verify wrong-key rejection.
- Never treat the fact that an artifact is encrypted as proof of access control: the artifact itself remains public.
