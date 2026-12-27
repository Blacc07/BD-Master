# Independent audit outbox delivery

Status: implementation and a manual GitHub Actions workflow are present. No
production AWS account, bucket, KMS key, workload role, or live delivery has
been configured or verified. Do not enable or dispatch the workflow until the
controls below have been independently checked.

## Storage boundary

The audit sink must be a dedicated, versioned S3 Object Lock bucket owned by an
AWS account different from the BD Master application account. The bucket must
have Object Lock enabled. The KMS key must be a customer-managed key owned by
the independent audit account. The workflow refuses same-account storage and
requires the KMS key ARN's account to match the configured audit bucket owner.

The worker verifies its AWS caller account with STS before upload and supplies
S3's expected-bucket-owner condition on both write and read. It writes one
deterministic object per outbox event using conditional creation, KMS
server-side encryption, a SHA-256 checksum, and per-object COMPLIANCE
retention. It then reads the exact uploaded version and verifies the object
version ID, byte count, checksum, event and payload digests, KMS key, and
server-reported retention period. An existing deterministic object is accepted
on retry only if its independently read metadata matches the same event.

Choose the retention period with legal, compliance, and records-management
owners. The code requires at least 30 days; the workflow requires an explicit
configured value. Do not interpret that minimum as a recommended legal period.

## Outbox worker

`python -m bd_master audit-outbox-deliver` claims a bounded lease batch,
uploads each immutable event, and acknowledges it only after remote verification
returns a concrete S3 object version. Failures are stored as a generic error
code, retried with bounded exponential backoff, and moved to a terminal
dead-letter state after the configured attempt limit. Provider error text,
credentials, and tokens are not written into delivery state.

The local audit event and its delivery record are created in the same
transaction as the protected mutation by
`execute_protected_review_transaction`. That transaction also reserves a
principal-scoped idempotency key and stores the immutable response. Mutation,
outbox, and idempotency changes roll back together on failure.

## GitHub Actions workflow

`.github/workflows/audit-outbox-delivery.yml` is manual-only and restricted to
`main`. It shares the state-writer concurrency group with daily discovery,
restores the encrypted SQLite state, verifies it, assumes an AWS role through
GitHub OIDC, runs the worker, verifies the database, and persists the updated
encrypted state branch. It does not schedule itself. It supports the public
repository operating model: event-level delivery output is redirected to the
ephemeral runner workspace, never printed to Actions logs or uploaded as a
public artifact; only the encrypted state branch and independently protected
Object Lock sink retain authoritative event details.

Before dispatch, an administrator must pre-create and protect the
`production-state` GitHub environment, restrict it to the default branch,
and configure:

| Environment setting | Purpose |
| --- | --- |
| Secret `BD_MASTER_PRODUCTION_STATE_KEY` | Decrypt and re-encrypt the existing state branch |
| Variable `BD_MASTER_AUDIT_ROLE_ARN` | Application-account workload role trusted for this repository/environment OIDC subject |
| Variable `BD_MASTER_AWS_REGION` | AWS region for the workload role and audit bucket |
| Variable `BD_MASTER_AUDIT_DESTINATION` | Dedicated `s3://bucket/prefix` audit destination |
| Variable `BD_MASTER_AUDIT_KMS_KEY_ARN` | Customer-managed KMS key ARN in the audit account |
| Variable `BD_MASTER_AWS_APPLICATION_ACCOUNT_ID` | Account ID returned by the workflow's STS identity |
| Variable `BD_MASTER_AUDIT_BUCKET_OWNER_ACCOUNT_ID` | Different account ID that owns the audit bucket and KMS key |
| Variable `BD_MASTER_AUDIT_RETENTION_DAYS` | Approved integer COMPLIANCE retention, at least 30 |

The application role must be least-privilege and must not have permission to
shorten retention or delete protected audit objects. The cross-account bucket
policy must require TLS, enforce the expected application role, deny object
deletion and retention bypass, and permit only the required object creation and
verification actions. The KMS key policy must grant only the required
cross-account cryptographic operations. An independent administrator must
retain control of bucket policy, Object Lock, and KMS key administration.

## Remaining acceptance evidence

- [ ] Real audit AWS account and bucket are provisioned and independently owned.
- [ ] Bucket versioning and Object Lock are enabled and verified.
- [ ] Cross-account KMS key policy and application workload role are reviewed.
- [ ] GitHub OIDC trust is restricted to this repository, environment, and main branch.
- [ ] A real test event is written, read back by exact version, and shown retained in COMPLIANCE mode.
- [ ] Retry, duplicate delivery, expired lease, and dead-letter behavior are exercised against the real sink.
- [ ] The acknowledged delivery state is persisted to the encrypted state branch and survives a restore.
- [ ] Independent security review and operational alert/runbook sign-off are complete.

The existence of the code and workflow does not satisfy any live infrastructure
or production acceptance check. Keep reviewer mutation routes disabled until
the transaction boundary is wired into every protected operation, the
administrator provisioning path exists, and the independent audit sink passes
the live drill.
