# Disaster recovery: cross-region Aurora backups and S3 media replication.
#
# Targets (owner decision): RPO 15 min, RTO 4 h, cross-region.
#   * Aurora, in-region: automated backups + native PITR (aws_rds_cluster
#     backup_retention_period, see main.tf). Restorable to ~5 min ago.
#   * Aurora, cross-region (seconds): Aurora Global Database, see
#     dr_aurora_global.tf (production by default, `aurora_global_enabled`).
#   * Aurora, cross-region (second layer): AWS Backup takes an hourly snapshot
#     and copies it to dr_region. Kept because a Global Database replicates
#     logical corruption within a second; recovery points are the way back.
#     (aws_db_instance_automated_backups_replication is for RDS *instances* and
#     is not supported on Aurora clusters.) Alone it gives ~1-2 h RPO.
#   * S3 media: versioning + replication with S3 Replication Time Control
#     (99.99% of objects within 15 min) into a KMS-encrypted DR bucket.
#     Delete markers are NOT replicated: removed content stays in S3.
#   * Redis and Kafka are reconstructable; see the runbook.

provider "aws" {
  alias  = "dr"
  region = var.dr_region

  default_tags {
    tags = {
      Application = "wildframe"
      Environment = var.environment
      ManagedBy   = "terraform"
      Purpose     = "disaster-recovery"
    }
  }
}

# --- DR region KMS keys -----------------------------------------------------

resource "aws_kms_key" "dr_backup" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  description             = "KMS key for the DR AWS Backup vault (Aurora recovery points)"
  deletion_window_in_days = 30
  enable_key_rotation     = true
  policy                  = local.dr_kms_policy_default

  tags = {
    Name = "wildframe-${var.environment}-dr-backup"
  }
}

resource "aws_kms_alias" "dr_backup" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  name          = "alias/wildframe-${var.environment}-dr-backup"
  target_key_id = aws_kms_key.dr_backup[0].key_id
}

resource "aws_kms_key" "dr_s3" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  description             = "KMS key for the DR media bucket replica"
  deletion_window_in_days = 30
  enable_key_rotation     = true
  policy                  = local.dr_kms_policy_default

  tags = {
    Name = "wildframe-${var.environment}-dr-s3"
  }
}

resource "aws_kms_alias" "dr_s3" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  name          = "alias/wildframe-${var.environment}-dr-s3"
  target_key_id = aws_kms_key.dr_s3[0].key_id
}

# --- Aurora: AWS Backup with cross-region copy --------------------------------

resource "aws_backup_vault" "primary" {
  count = var.dr_enabled ? 1 : 0

  name        = "wildframe-${var.environment}-primary"
  kms_key_arn = aws_kms_key.rds.arn

  tags = {
    Name = "wildframe-${var.environment}-primary"
  }
}

resource "aws_backup_vault" "dr" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  name        = "wildframe-${var.environment}-dr"
  kms_key_arn = aws_kms_key.dr_backup[0].arn

  tags = {
    Name = "wildframe-${var.environment}-dr"
  }
}

resource "aws_backup_plan" "aurora" {
  count = var.dr_enabled ? 1 : 0

  name = "wildframe-${var.environment}-aurora-dr"

  rule {
    rule_name         = "hourly-with-cross-region-copy"
    target_vault_name = aws_backup_vault.primary[0].name
    schedule          = var.dr_backup_schedule
    start_window      = 60
    completion_window = 180

    lifecycle {
      delete_after = var.db_backup_retention
    }

    copy_action {
      destination_vault_arn = aws_backup_vault.dr[0].arn

      lifecycle {
        delete_after = var.dr_backup_retention_days
      }
    }
  }

  tags = {
    Name = "wildframe-${var.environment}-aurora-dr"
  }
}

resource "aws_iam_role" "backup" {
  count = var.dr_enabled ? 1 : 0

  name = "wildframe-${var.environment}-aws-backup"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "backup.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "backup" {
  count = var.dr_enabled ? 1 : 0

  role       = aws_iam_role.backup[0].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSBackupServiceRolePolicyForBackup"
}

resource "aws_iam_role_policy_attachment" "backup_restore" {
  count = var.dr_enabled ? 1 : 0

  role       = aws_iam_role.backup[0].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSBackupServiceRolePolicyForRestores"
}

resource "aws_backup_selection" "aurora" {
  count = var.dr_enabled ? 1 : 0

  name         = "wildframe-${var.environment}-aurora"
  plan_id      = aws_backup_plan.aurora[0].id
  iam_role_arn = aws_iam_role.backup[0].arn
  resources    = [aws_rds_cluster.postgres.arn]
}

# --- S3 media: cross-region replication ---------------------------------------

resource "aws_s3_bucket" "videos_dr" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  bucket = "wildframe-videos-${var.environment}-${data.aws_caller_identity.current.account_id}-dr"

  tags = {
    Name = "wildframe-videos-${var.environment}-dr"
  }
}

resource "aws_s3_bucket_versioning" "videos_dr" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  bucket = aws_s3_bucket.videos_dr[0].id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_public_access_block" "videos_dr" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  bucket = aws_s3_bucket.videos_dr[0].id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "videos_dr" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  bucket = aws_s3_bucket.videos_dr[0].id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "videos_dr" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  bucket = aws_s3_bucket.videos_dr[0].id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.dr_s3[0].arn
    }
  }
}

# Access logging, lifecycle and event notifications for the replica.
# The log bucket takes S3 server access logs, which cannot be delivered to an
# SSE-KMS bucket, so it uses SSE-S3 (see the skip below).

resource "aws_s3_bucket" "dr_logs" {
  # checkov:skip=CKV_AWS_145:S3 server access log delivery does not support SSE-KMS target buckets; SSE-S3 is the only option for a log bucket
  # checkov:skip=CKV_AWS_144:Access logs are diagnostic and regenerable; the bucket is already in the DR region, so cross-region replication would only copy logs back to the failed region
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  bucket = "wildframe-logs-${var.environment}-${data.aws_caller_identity.current.account_id}-dr"

  tags = {
    Name = "wildframe-logs-${var.environment}-dr"
  }
}

resource "aws_s3_bucket_versioning" "dr_logs" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  bucket = aws_s3_bucket.dr_logs[0].id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_public_access_block" "dr_logs" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  bucket = aws_s3_bucket.dr_logs[0].id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "dr_logs" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  bucket = aws_s3_bucket.dr_logs[0].id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "dr_logs" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  bucket = aws_s3_bucket.dr_logs[0].id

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

resource "aws_s3_bucket_policy" "dr_logs" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  bucket = aws_s3_bucket.dr_logs[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "DenyInsecureTransport"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:*"
        Resource  = [aws_s3_bucket.dr_logs[0].arn, "${aws_s3_bucket.dr_logs[0].arn}/*"]
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      },
      {
        Sid       = "AllowS3ServerAccessLogs"
        Effect    = "Allow"
        Principal = { Service = "logging.s3.amazonaws.com" }
        Action    = "s3:PutObject"
        Resource  = "${aws_s3_bucket.dr_logs[0].arn}/*"
        Condition = {
          StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id }
        }
      },
    ]
  })
}

# The log bucket logs to itself (a log bucket cannot be logged elsewhere
# without another bucket; self-logging is the AWS-documented terminal case).
resource "aws_s3_bucket_logging" "dr_logs" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  bucket        = aws_s3_bucket.dr_logs[0].id
  target_bucket = aws_s3_bucket.dr_logs[0].id
  target_prefix = "self/"
}

resource "aws_s3_bucket_logging" "videos_dr" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  bucket        = aws_s3_bucket.videos_dr[0].id
  target_bucket = aws_s3_bucket.dr_logs[0].id
  target_prefix = "videos-dr/"
}

resource "aws_s3_bucket_notification" "dr_logs" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  bucket      = aws_s3_bucket.dr_logs[0].id
  eventbridge = true
}

# "Removed" content stays in S3: nothing here expires current objects or deletes
# noncurrent versions. Only cost-tiering and cleanup of failed uploads.
resource "aws_s3_bucket_lifecycle_configuration" "videos_dr" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  bucket = aws_s3_bucket.videos_dr[0].id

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

  depends_on = [aws_s3_bucket_versioning.videos_dr]
}

# EventBridge delivery of bucket events (no targets yet; rules can be added
# without touching the bucket).
resource "aws_s3_bucket_notification" "videos_dr" {
  count    = var.dr_enabled ? 1 : 0
  provider = aws.dr

  bucket      = aws_s3_bucket.videos_dr[0].id
  eventbridge = true
}

resource "aws_iam_role" "s3_replication" {
  count = var.dr_enabled ? 1 : 0

  name = "wildframe-${var.environment}-s3-replication"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "s3.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "s3_replication" {
  count = var.dr_enabled ? 1 : 0

  name = "replicate-videos"
  role = aws_iam_role.s3_replication[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:GetReplicationConfiguration", "s3:ListBucket"]
        Resource = [aws_s3_bucket.videos.arn]
      },
      {
        Effect = "Allow"
        Action = [
          "s3:GetObjectVersionForReplication",
          "s3:GetObjectVersionAcl",
          "s3:GetObjectVersionTagging",
        ]
        Resource = ["${aws_s3_bucket.videos.arn}/*"]
      },
      {
        Effect = "Allow"
        Action = [
          "s3:ReplicateObject",
          "s3:ReplicateTags",
        ]
        Resource = ["${aws_s3_bucket.videos_dr[0].arn}/*"]
      },
      {
        Effect   = "Allow"
        Action   = ["kms:Decrypt"]
        Resource = [aws_kms_key.s3.arn]
      },
      {
        Effect   = "Allow"
        Action   = ["kms:Encrypt", "kms:GenerateDataKey"]
        Resource = [aws_kms_key.dr_s3[0].arn]
      },
    ]
  })
}

resource "aws_s3_bucket_replication_configuration" "videos" {
  count = var.dr_enabled ? 1 : 0

  # Versioning must be enabled on both buckets first.
  depends_on = [
    aws_s3_bucket_versioning.videos,
    aws_s3_bucket_versioning.videos_dr,
  ]

  role   = aws_iam_role.s3_replication[0].arn
  bucket = aws_s3_bucket.videos.id

  rule {
    id       = "videos-to-dr"
    status   = "Enabled"
    priority = 1

    filter {}

    # "Removed" content stays in S3 and is hidden by the application, so
    # deletes (delete markers) must never propagate to the replica.
    delete_marker_replication {
      status = "Disabled"
    }

    source_selection_criteria {
      sse_kms_encrypted_objects {
        status = "Enabled"
      }
    }

    destination {
      bucket        = aws_s3_bucket.videos_dr[0].arn
      storage_class = "STANDARD"

      encryption_configuration {
        replica_kms_key_id = aws_kms_key.dr_s3[0].arn
      }

      # S3 Replication Time Control: 99.99% of objects within 15 minutes.
      replication_time {
        status = "Enabled"
        time {
          minutes = 15
        }
      }

      metrics {
        status = "Enabled"
        event_threshold {
          minutes = 15
        }
      }
    }
  }
}

# --- Outputs used by the DR runbook -----------------------------------------

output "dr_backup_vault_arn" {
  description = "ARN of the cross-region AWS Backup vault holding Aurora recovery points"
  value       = var.dr_enabled ? aws_backup_vault.dr[0].arn : null
}

output "dr_media_bucket" {
  description = "Name of the cross-region S3 replica of the media bucket"
  value       = var.dr_enabled ? aws_s3_bucket.videos_dr[0].id : null
}

output "dr_s3_kms_key_arn" {
  description = "KMS key (DR region) that encrypts the media replica"
  value       = var.dr_enabled ? aws_kms_key.dr_s3[0].arn : null
}
