# Independent immutable audit sink (AWS)

This Terraform stack creates the **audit account** side of BD Master's remote audit boundary. Apply it in an AWS account that is separate from the BD Master application/workload account.

It creates:
- A dedicated S3 bucket with Object Lock enabled at creation.
- Versioning and default Object Lock **COMPLIANCE** retention.
- Public-access blocks and bucket-owner-enforced object ownership.
- Default SSE-KMS encryption with a dedicated rotating KMS key.
- Cross-account bucket/key policies allowing only the configured BD Master workload role to write and verify audit objects.
- Explicit denial of insecure transport, unencrypted/wrong-key writes and deletion by the workload role.

The bucket and KMS key have Terraform `prevent_destroy` lifecycle guards. This is intentional: the audit archive must not be casually destroyed through a normal Terraform plan.

## Two-account deployment model

1. **Application account:** hosts the GitHub Actions OIDC-assumable role used by `.github/workflows/audit-outbox-delivery.yml`. The role ARN must be the exact role that the workflow assumes. It should trust only GitHub's OIDC provider, repository `Blacc07/BD-Master`, the intended protected environment/ref, and the intended workflow subject. Do not use long-lived AWS access keys.
2. **Audit account:** a separately administered AWS account that owns the bucket and KMS key created by this stack. The application account ID and role ARN are explicit inputs.
3. The Terraform operator must authenticate directly to the **audit account** before applying this stack. Never use the BD Master application role as the Terraform administrator.

## Apply

Copy `terraform.tfvars.example` to a private `terraform.tfvars`, replace every example value, and authenticate to the audit account using an approved administrator identity.

```bash
cd infra/audit-sink
terraform init
terraform fmt -check
terraform validate
terraform plan
terraform apply
```

The `application_role_arn` must already exist in the application account. The KMS policy grants that role only encryption/decryption/data-key operations through S3 for this bucket's encryption context. The S3 bucket policy grants object write/read-for-verification/retention operations only under `audit-events/*`. Attach the `application_role_permissions_json` output as an inline or managed IAM policy to that workload role; cross-account KMS access requires both the audit-account key policy and the application-account role policy.

For the GitHub Actions trust relationship, use `github-oidc-trust-policy.example.json` as a starting point. Replace the example AWS account ID with the **application account** ID and ensure the IAM OIDC provider `token.actions.githubusercontent.com` exists in that account with audience `sts.amazonaws.com`. The trust policy pins the repository ID, owner ID, `production-state` environment subject and exact audit workflow on `main`. Keep the environment protected to `main`; do not broaden the subject to all branches or all workflows. If the workflow file or repository identity changes, update the trust policy deliberately and review it before deployment.


## Configure the GitHub `production-state` environment

Copy the Terraform outputs into environment **variables** (not secrets):

- `BD_MASTER_AUDIT_DESTINATION` ← `audit_destination_uri`
- `BD_MASTER_AUDIT_KMS_KEY_ARN` ← `audit_kms_key_arn`
- `BD_MASTER_AUDIT_BUCKET_OWNER_ACCOUNT_ID` ← `audit_bucket_owner_account_id`
- `BD_MASTER_AUDIT_RETENTION_DAYS` ← `audit_retention_days`
- `BD_MASTER_AWS_REGION` ← the selected region
- `BD_MASTER_AWS_APPLICATION_ACCOUNT_ID` ← the application account ID
- `BD_MASTER_AUDIT_ROLE_ARN` ← the OIDC-assumable application-account role ARN

The existing `BD_MASTER_PRODUCTION_STATE_KEY` remains an environment secret and must never be copied into Terraform variables or this repository.

## Acceptance tests before enabling delivery

- Confirm the bucket is in the separate audit account and Object Lock is enabled.
- Confirm bucket versioning is enabled and default retention is COMPLIANCE for the approved period.
- Confirm public access is blocked and default encryption is the dedicated KMS key.
- Confirm the workload role can upload and read object metadata, but cannot list unrelated objects or delete objects/versions.
- Upload a synthetic test event and verify the returned object version, SHA-256 checksum, KMS key ARN and COMPLIANCE retention with `head-object`.
- Verify an attempted delete is rejected during retention.
- Verify a duplicate event ID cannot overwrite the existing object and the delivery worker safely verifies/acknowledges the existing version.
- Run the audit-outbox workflow manually only after the protected environment and all variables are configured. Do not schedule it until two consecutive delivery/recovery checks and independent review pass.

No AWS account, bucket, KMS key, IAM role, or cloud credential is created by this repository change. Terraform plan/apply and the live acceptance tests remain explicit administrator actions.
