# S3 access logging, lifecycle and event notifications for the primary-region
# buckets, plus CloudFront and WAF logging (checkov CKV_AWS_18/61/62/86,
# CKV2_AWS_31/61/62).
#
# "Removed" content stays in S3: no lifecycle rule here expires current objects
# or deletes noncurrent versions of the media or state buckets.

# --- Log buckets ---------------------------------------------------------------

# S3 server access logs. SSE-S3 only: S3 log delivery cannot write to an
# SSE-KMS bucket.
resource "aws_s3_bucket" "logs" {
  # checkov:skip=CKV_AWS_145:S3 server access log delivery does not support SSE-KMS target buckets; SSE-S3 is the only option for a log bucket
  # checkov:skip=CKV_AWS_144:Access logs are diagnostic and regenerable; cross-region replication of logs is not worth the cost
  bucket = "wildframe-logs-${var.environment}-${data.aws_caller_identity.current.account_id}"

  tags = {
    Name = "wildframe-logs-${var.environment}"
  }
}

resource "aws_s3_bucket_versioning" "logs" {
  bucket = aws_s3_bucket.logs.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_public_access_block" "logs" {
  bucket = aws_s3_bucket.logs.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "logs" {
  bucket = aws_s3_bucket.logs.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "logs" {
  bucket = aws_s3_bucket.logs.id

  rule {
    id     = "expire-access-logs"
    status = "Enabled"

    filter {}

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }

    expiration {
      days = 365
    }

    noncurrent_version_expiration {
      noncurrent_days = 30
    }
  }
}

resource "aws_s3_bucket_notification" "logs" {
  bucket      = aws_s3_bucket.logs.id
  eventbridge = true
}

resource "aws_s3_bucket_policy" "logs" {
  bucket = aws_s3_bucket.logs.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "DenyInsecureTransport"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:*"
        Resource  = [aws_s3_bucket.logs.arn, "${aws_s3_bucket.logs.arn}/*"]
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      },
      {
        Sid       = "AllowS3ServerAccessLogs"
        Effect    = "Allow"
        Principal = { Service = "logging.s3.amazonaws.com" }
        Action    = "s3:PutObject"
        Resource  = "${aws_s3_bucket.logs.arn}/*"
        Condition = {
          StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id }
        }
      },
    ]
  })

  depends_on = [aws_s3_bucket_public_access_block.logs]
}

# The log bucket logs to itself: the terminal case, a log bucket needs no further bucket.
resource "aws_s3_bucket_logging" "logs" {
  bucket        = aws_s3_bucket.logs.id
  target_bucket = aws_s3_bucket.logs.id
  target_prefix = "self/"
}

# CloudFront standard logs need ACLs, so they get their own bucket.
resource "aws_s3_bucket" "cloudfront_logs" {
  # checkov:skip=CKV_AWS_145:CloudFront standard log delivery writes with ACLs and does not support SSE-KMS target buckets
  # checkov:skip=CKV_AWS_144:CDN access logs are diagnostic and regenerable; cross-region replication of logs is not worth the cost
  bucket = "wildframe-cdn-logs-${var.environment}-${data.aws_caller_identity.current.account_id}"

  tags = {
    Name = "wildframe-cdn-logs-${var.environment}"
  }
}

resource "aws_s3_bucket_versioning" "cloudfront_logs" {
  bucket = aws_s3_bucket.cloudfront_logs.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_public_access_block" "cloudfront_logs" {
  bucket = aws_s3_bucket.cloudfront_logs.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "cloudfront_logs" {
  # checkov:skip=CKV2_AWS_65:CloudFront standard logging delivers with ACLs and requires an ACL-enabled bucket (BucketOwnerPreferred); the bucket is private (public access block) and holds only CDN access logs
  bucket = aws_s3_bucket.cloudfront_logs.id

  rule {
    object_ownership = "BucketOwnerPreferred"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "cloudfront_logs" {
  bucket = aws_s3_bucket.cloudfront_logs.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

data "aws_canonical_user_id" "current" {}

# Grant the CloudFront log-delivery account (awslogsdelivery) write access.
resource "aws_s3_bucket_acl" "cloudfront_logs" {
  bucket = aws_s3_bucket.cloudfront_logs.id

  access_control_policy {
    owner {
      id = data.aws_canonical_user_id.current.id
    }

    grant {
      permission = "FULL_CONTROL"
      grantee {
        id   = data.aws_canonical_user_id.current.id
        type = "CanonicalUser"
      }
    }

    grant {
      permission = "FULL_CONTROL"
      grantee {
        # awslogsdelivery, the fixed CloudFront standard-logging canonical user
        id   = "c4c1ede66af53448b93c283ce9448c4ba468c9432aa01d700d3878632f77d2d0"
        type = "CanonicalUser"
      }
    }
  }

  depends_on = [
    aws_s3_bucket_ownership_controls.cloudfront_logs,
    aws_s3_bucket_public_access_block.cloudfront_logs,
  ]
}

resource "aws_s3_bucket_lifecycle_configuration" "cloudfront_logs" {
  bucket = aws_s3_bucket.cloudfront_logs.id

  rule {
    id     = "expire-cdn-logs"
    status = "Enabled"

    filter {}

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }

    expiration {
      days = 365
    }

    noncurrent_version_expiration {
      noncurrent_days = 30
    }
  }
}

resource "aws_s3_bucket_notification" "cloudfront_logs" {
  bucket      = aws_s3_bucket.cloudfront_logs.id
  eventbridge = true
}

resource "aws_s3_bucket_logging" "cloudfront_logs" {
  bucket        = aws_s3_bucket.cloudfront_logs.id
  target_bucket = aws_s3_bucket.logs.id
  target_prefix = "cloudfront-logs/"
}

# --- Media bucket ----------------------------------------------------------------

resource "aws_s3_bucket_logging" "videos" {
  bucket        = aws_s3_bucket.videos.id
  target_bucket = aws_s3_bucket.logs.id
  target_prefix = "videos/"
}

resource "aws_s3_bucket_lifecycle_configuration" "videos" {
  bucket = aws_s3_bucket.videos.id

  rule {
    id     = "tier-noncurrent-and-abort-multipart"
    status = "Enabled"

    filter {}

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }

    noncurrent_version_transition {
      noncurrent_days = 90
      storage_class   = "GLACIER_IR"
    }
  }

  depends_on = [aws_s3_bucket_versioning.videos]
}

resource "aws_s3_bucket_notification" "videos" {
  bucket      = aws_s3_bucket.videos.id
  eventbridge = true
}

# --- Terraform state bucket (bootstrap only) ----------------------------------------

resource "aws_s3_bucket_logging" "terraform_state" {
  count = var.manage_terraform_state_bucket ? 1 : 0

  bucket        = aws_s3_bucket.terraform_state[0].id
  target_bucket = aws_s3_bucket.logs.id
  target_prefix = "terraform-state/"
}

resource "aws_s3_bucket_lifecycle_configuration" "terraform_state" {
  count = var.manage_terraform_state_bucket ? 1 : 0

  bucket = aws_s3_bucket.terraform_state[0].id

  rule {
    id     = "abort-multipart-and-tier-old-versions"
    status = "Enabled"

    filter {}

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }

    noncurrent_version_transition {
      noncurrent_days = 90
      storage_class   = "GLACIER_IR"
    }
  }

  depends_on = [aws_s3_bucket_versioning.terraform_state]
}

resource "aws_s3_bucket_notification" "terraform_state" {
  count = var.manage_terraform_state_bucket ? 1 : 0

  bucket      = aws_s3_bucket.terraform_state[0].id
  eventbridge = true
}

# --- WAF logging -------------------------------------------------------------------------
# A CLOUDFRONT-scope web ACL lives in us-east-1, as does this stack's default region.

resource "aws_cloudwatch_log_group" "waf" {
  # WAF requires the aws-waf-logs- prefix.
  name              = "aws-waf-logs-wildframe-${var.environment}-videos"
  retention_in_days = 365
  kms_key_id        = aws_kms_key.logs.arn

  tags = {
    Name = "wildframe-${var.environment}-waf-logs"
  }
}

resource "aws_cloudwatch_log_resource_policy" "waf" {
  policy_name = "wildframe-${var.environment}-waf-logs"
  policy_document = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowWAFLogDelivery"
      Effect    = "Allow"
      Principal = { Service = "delivery.logs.amazonaws.com" }
      Action    = ["logs:CreateLogStream", "logs:PutLogEvents"]
      Resource  = "${aws_cloudwatch_log_group.waf.arn}:*"
      Condition = {
        StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id }
      }
    }]
  })
}

resource "aws_wafv2_web_acl_logging_configuration" "videos" {
  resource_arn            = aws_wafv2_web_acl.videos.arn
  log_destination_configs = [aws_cloudwatch_log_group.waf.arn]

  redacted_fields {
    single_header {
      name = "authorization"
    }
  }

  depends_on = [aws_cloudwatch_log_resource_policy.waf]
}
