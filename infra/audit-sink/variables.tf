variable "aws_region" {
  description = "AWS region for the independent audit bucket and KMS key."
  type        = string
}

variable "bucket_name" {
  description = "Globally unique, dedicated audit bucket name."
  type        = string

  validation {
    condition     = length(var.bucket_name) >= 3 && length(var.bucket_name) <= 63 && can(regex("^[a-z0-9][a-z0-9.-]+[a-z0-9]$", var.bucket_name))
    error_message = "bucket_name must be a valid 3-63 character lowercase S3 bucket name."
  }
}

variable "application_account_id" {
  description = "12-digit AWS account ID where the BD Master workload role runs."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.application_account_id))
    error_message = "application_account_id must contain exactly 12 digits."
  }
}

variable "application_role_arn" {
  description = "Exact IAM role ARN assumed by the BD Master GitHub Actions workload."
  type        = string

  validation {
    condition     = can(regex("^arn:[a-z0-9-]+:iam::[0-9]{12}:role/.+$", var.application_role_arn))
    error_message = "application_role_arn must be an IAM role ARN."
  }
}

variable "retention_days" {
  description = "Default S3 Object Lock COMPLIANCE retention in days."
  type        = number
  default     = 365

  validation {
    condition     = var.retention_days >= 30 && floor(var.retention_days) == var.retention_days
    error_message = "retention_days must be a whole number of at least 30."
  }
}

variable "tags" {
  description = "Additional resource tags."
  type        = map(string)
  default     = {}
}
