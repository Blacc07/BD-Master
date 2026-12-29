output "audit_bucket_name" {
  description = "Independent Object Lock audit bucket name."
  value       = aws_s3_bucket.audit.bucket
}

output "audit_destination_uri" {
  description = "Set BD_MASTER_AUDIT_DESTINATION to this URI."
  value       = "s3://${aws_s3_bucket.audit.bucket}"
}

output "audit_bucket_owner_account_id" {
  description = "Set BD_MASTER_AUDIT_BUCKET_OWNER_ACCOUNT_ID to this value."
  value       = data.aws_caller_identity.current.account_id
}

output "audit_kms_key_arn" {
  description = "Set BD_MASTER_AUDIT_KMS_KEY_ARN to this value."
  value       = aws_kms_key.audit.arn
}

output "audit_retention_days" {
  description = "Configured default Object Lock COMPLIANCE retention."
  value       = var.retention_days
}

output "application_role_permissions_json" {
  description = "Attach this least-privilege policy to the application-account workload role."
  value       = data.aws_iam_policy_document.application_role_permissions.json
}
