# Aurora Global Database: cross-region RPO of seconds (owner decision).
#
# aws_rds_cluster.postgres (main.tf) is the primary member. A standing
# secondary cluster in dr_region replicates from it at the storage layer
# (typical lag well under 1 s). AWS Backup cross-region copy (dr.tf) stays on as
# a second layer: a Global Database replicates a bad DELETE or a corrupted row
# just as faithfully as a good write, so logical corruption needs a point in
# time to go back to (PITR / hourly recovery points), not a replica.
#
# Gotchas (provider docs: aws_rds_global_cluster, aws_rds_cluster):
#   * The global cluster and both members must use the same engine and
#     engine_version. Minor upgrades go through the global cluster.
#   * The secondary sets global_cluster_identifier and a KMS key of its own
#     region, but NO master_username, master password, database_name or
#     replication_source_identifier (those belong to the primary / to a
#     regular cross-region read replica, not to a Global Database member).
#   * The primary needs an instance before the secondary can be created, hence
#     the depends_on.
#   * Pre-existing cluster: global_cluster_identifier forces replacement. For a
#     cluster that already holds data, create the global cluster with
#     source_db_cluster_identifier = <primary arn> instead, and add
#     lifecycle { ignore_changes = [global_cluster_identifier] } to the primary.
#     Nothing is deployed yet, so this file uses the greenfield form.
#   * After a failover or switchover the writer lives in dr_region: terraform
#     plan will show drift on both clusters until the state is reconciled
#     (runbook sections 4 and 8). Do not apply during an incident.
#   * Managed planned switchover (aws rds switchover-global-cluster) is
#     supported for Aurora PostgreSQL 13.4+, 14.x and 15.x; the default
#     postgres_version 15.6 qualifies. Terraform has no switchover resource, so
#     it is a CLI operation.

locals {
  # Explicit key policies: account root delegates to IAM (same effect as the AWS
  # default policy, but declared), plus the AWS service principals each key needs.
  dr_kms_root_statement = {
    Sid       = "EnableIAMPolicies"
    Effect    = "Allow"
    Principal = { AWS = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:root" }
    Action    = "kms:*"
    Resource  = "*"
  }
  dr_kms_policy_default = jsonencode({
    Version   = "2012-10-17"
    Statement = [local.dr_kms_root_statement]
  })
  dr_kms_policy_sns = jsonencode({
    Version = "2012-10-17"
    Statement = [
      local.dr_kms_root_statement,
      {
        Sid       = "AllowCloudWatchAlarmsToPublish"
        Effect    = "Allow"
        Principal = { Service = "cloudwatch.amazonaws.com" }
        Action    = ["kms:Decrypt", "kms:GenerateDataKey*"]
        Resource  = "*"
      },
    ]
  })
  dr_kms_policy_logs = jsonencode({
    Version = "2012-10-17"
    Statement = [
      local.dr_kms_root_statement,
      {
        Sid       = "AllowCloudWatchLogs"
        Effect    = "Allow"
        Principal = { Service = "logs.${var.dr_region}.amazonaws.com" }
        Action    = ["kms:Encrypt*", "kms:Decrypt*", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:Describe*"]
        Resource  = "*"
      },
    ]
  })
}

resource "aws_kms_key" "dr_rds" {
  count    = local.aurora_global ? 1 : 0
  provider = aws.dr

  description             = "KMS key for the secondary Aurora cluster in the DR region"
  deletion_window_in_days = 30
  enable_key_rotation     = true
  policy                  = local.dr_kms_policy_default

  tags = {
    Name = "wildframe-${var.environment}-dr-rds"
  }
}

resource "aws_kms_alias" "dr_rds" {
  count    = local.aurora_global ? 1 : 0
  provider = aws.dr

  name          = "alias/wildframe-${var.environment}-dr-rds"
  target_key_id = aws_kms_key.dr_rds[0].key_id
}

# --- DR-region network for the secondary cluster (database only, no egress) ---

resource "aws_vpc" "dr_db" {
  count    = local.aurora_global ? 1 : 0
  provider = aws.dr

  cidr_block           = var.dr_vpc_cidr_block
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = {
    Name = "wildframe-${var.environment}-dr-db"
  }
}

# The VPC's default security group denies everything (CKV2_AWS_12).
resource "aws_default_security_group" "dr_db" {
  count    = local.aurora_global ? 1 : 0
  provider = aws.dr

  vpc_id = aws_vpc.dr_db[0].id

  tags = {
    Name = "wildframe-${var.environment}-dr-db-default-deny"
  }
}

resource "aws_subnet" "dr_db" {
  count    = local.aurora_global ? length(var.dr_db_subnet_cidrs) : 0
  provider = aws.dr

  vpc_id            = aws_vpc.dr_db[0].id
  cidr_block        = var.dr_db_subnet_cidrs[count.index]
  availability_zone = var.dr_availability_zones[count.index]

  tags = {
    Name = "wildframe-${var.environment}-dr-db-${count.index + 1}"
    Tier = "private"
  }
}

resource "aws_db_subnet_group" "postgres_dr" {
  count    = local.aurora_global ? 1 : 0
  provider = aws.dr

  name       = "wildframe-${var.environment}-dr"
  subnet_ids = aws_subnet.dr_db[*].id

  tags = {
    Name = "wildframe-${var.environment}-dr"
  }
}

resource "aws_security_group" "postgres_dr" {
  count    = local.aurora_global ? 1 : 0
  provider = aws.dr

  name        = "wildframe-${var.environment}-postgres-dr"
  description = "Security group for the secondary Aurora PostgreSQL cluster"
  vpc_id      = aws_vpc.dr_db[0].id

  ingress {
    from_port   = 5432
    to_port     = 5432
    protocol    = "tcp"
    cidr_blocks = var.dr_app_cidr_blocks
    description = "PostgreSQL from the DR-region EKS VPC (peered at failover)"
  }

  # No egress rule: databases never initiate outbound connections (#352).
  tags = {
    Name = "wildframe-${var.environment}-postgres-dr"
  }
}

resource "aws_rds_cluster_parameter_group" "postgres_dr" {
  count    = local.aurora_global ? 1 : 0
  provider = aws.dr

  name        = "wildframe-${var.environment}-dr"
  family      = aws_rds_cluster_parameter_group.postgres.family
  description = "Wildframe Aurora PostgreSQL cluster parameter group (DR region)"

  parameter {
    name  = "log_min_duration_statement"
    value = "1000"
  }

  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }

  parameter {
    name  = "statement_timeout"
    value = "30000"
  }

  parameter {
    name  = "lock_timeout"
    value = "10000"
  }

  parameter {
    name  = "idle_in_transaction_session_timeout"
    value = "60000"
  }

  tags = {
    Name = "wildframe-${var.environment}-dr"
  }
}

# --- Global cluster and secondary --------------------------------------------

resource "aws_rds_global_cluster" "postgres" {
  count = local.aurora_global ? 1 : 0

  global_cluster_identifier = "wildframe-${var.environment}"
  engine                    = "aurora-postgresql"
  engine_version            = var.postgres_version
  database_name             = "wildframe"
  storage_encrypted         = true
  deletion_protection       = true
}

resource "aws_rds_cluster" "postgres_dr" {
  count    = local.aurora_global ? 1 : 0
  provider = aws.dr

  cluster_identifier        = "wildframe-${var.environment}-dr"
  engine                    = aws_rds_global_cluster.postgres[0].engine
  engine_version            = aws_rds_global_cluster.postgres[0].engine_version
  global_cluster_identifier = aws_rds_global_cluster.postgres[0].id

  # No master credentials, database_name or replication_source_identifier: the
  # secondary inherits data and users from the primary through the global cluster.

  backup_retention_period = var.db_backup_retention
  preferred_backup_window = "03:00-04:00"

  deletion_protection       = true
  skip_final_snapshot       = false
  final_snapshot_identifier = "wildframe-${var.environment}-dr-final"
  copy_tags_to_snapshot     = true

  preferred_maintenance_window = "sun:05:00-sun:06:00"

  db_subnet_group_name            = aws_db_subnet_group.postgres_dr[0].name
  db_cluster_parameter_group_name = aws_rds_cluster_parameter_group.postgres_dr[0].name
  vpc_security_group_ids          = [aws_security_group.postgres_dr[0].id]

  enabled_cloudwatch_logs_exports = ["postgresql"]

  iam_database_authentication_enabled = true

  storage_encrypted = true
  kms_key_id        = aws_kms_key.dr_rds[0].arn

  # The primary needs a writer instance before a secondary can join.
  depends_on = [aws_rds_cluster_instance.postgres]

  tags = {
    Name = "wildframe-${var.environment}-dr"
  }
}

resource "aws_rds_cluster_instance" "postgres_dr" {
  count    = local.aurora_global ? var.aurora_global_instance_count : 0
  provider = aws.dr

  cluster_identifier = aws_rds_cluster.postgres_dr[0].id
  instance_class     = coalesce(var.aurora_global_instance_class, var.db_instance_class)
  engine             = aws_rds_cluster.postgres_dr[0].engine
  engine_version     = aws_rds_cluster.postgres_dr[0].engine_version

  auto_minor_version_upgrade            = true
  monitoring_interval                   = 60
  monitoring_role_arn                   = aws_iam_role.rds_monitoring_dr[0].arn
  performance_insights_enabled          = true
  performance_insights_kms_key_id       = aws_kms_key.dr_rds[0].arn
  performance_insights_retention_period = 7
  preferred_maintenance_window          = "sun:05:00-sun:06:00"
  copy_tags_to_snapshot                 = true

  tags = {
    Name = "wildframe-${var.environment}-dr-${count.index + 1}"
  }
}

# --- Enhanced monitoring role for the secondary instances ---------------------

resource "aws_iam_role" "rds_monitoring_dr" {
  count = local.aurora_global ? 1 : 0

  name = "wildframe-${var.environment}-rds-monitoring-dr"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "monitoring.rds.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "rds_monitoring_dr" {
  count = local.aurora_global ? 1 : 0

  role       = aws_iam_role.rds_monitoring_dr[0].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonRDSEnhancedMonitoringRole"
}

# --- Backup coverage for the secondary (second layer in the DR region) --------
# Hourly snapshots of the secondary, independent of the primary region, so a
# logically corrupted replica can still be rolled back from the DR region alone.

resource "aws_backup_vault" "aurora_dr_secondary" {
  count    = local.aurora_global ? 1 : 0
  provider = aws.dr

  name        = "wildframe-${var.environment}-dr-secondary"
  kms_key_arn = aws_kms_key.dr_rds[0].arn

  tags = {
    Name = "wildframe-${var.environment}-dr-secondary"
  }
}

resource "aws_backup_plan" "aurora_dr_secondary" {
  count    = local.aurora_global ? 1 : 0
  provider = aws.dr

  name = "wildframe-${var.environment}-aurora-dr-secondary"

  rule {
    rule_name         = "hourly-secondary"
    target_vault_name = aws_backup_vault.aurora_dr_secondary[0].name
    schedule          = var.dr_backup_schedule
    start_window      = 60
    completion_window = 180

    lifecycle {
      delete_after = var.dr_backup_retention_days
    }
  }

  tags = {
    Name = "wildframe-${var.environment}-aurora-dr-secondary"
  }
}

resource "aws_iam_role" "backup_dr_secondary" {
  count = local.aurora_global ? 1 : 0

  name = "wildframe-${var.environment}-aws-backup-dr-secondary"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "backup.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "backup_dr_secondary" {
  count = local.aurora_global ? 1 : 0

  role       = aws_iam_role.backup_dr_secondary[0].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSBackupServiceRolePolicyForBackup"
}

resource "aws_backup_selection" "aurora_dr_secondary" {
  count    = local.aurora_global ? 1 : 0
  provider = aws.dr

  name         = "wildframe-${var.environment}-aurora-dr-secondary"
  plan_id      = aws_backup_plan.aurora_dr_secondary[0].id
  iam_role_arn = aws_iam_role.backup_dr_secondary[0].arn
  resources    = [aws_rds_cluster.postgres_dr[0].arn]
}

# --- Flow logs for the DR database VPC -----------------------------------------

resource "aws_kms_key" "dr_logs" {
  count    = local.aurora_global ? 1 : 0
  provider = aws.dr

  description             = "KMS key for DR-region CloudWatch log groups"
  deletion_window_in_days = 30
  enable_key_rotation     = true
  policy                  = local.dr_kms_policy_logs

  tags = {
    Name = "wildframe-${var.environment}-dr-logs"
  }
}

resource "aws_cloudwatch_log_group" "dr_db_flow_logs" {
  count    = local.aurora_global ? 1 : 0
  provider = aws.dr

  name              = "/wildframe/${var.environment}/dr-db-vpc-flow-logs"
  retention_in_days = 365
  kms_key_id        = aws_kms_key.dr_logs[0].arn

  tags = {
    Name = "wildframe-${var.environment}-dr-db-flow-logs"
  }
}

resource "aws_iam_role" "dr_db_flow_logs" {
  count = local.aurora_global ? 1 : 0

  name = "wildframe-${var.environment}-dr-db-flow-logs"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "vpc-flow-logs.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "dr_db_flow_logs" {
  count = local.aurora_global ? 1 : 0

  name = "write-flow-logs"
  role = aws_iam_role.dr_db_flow_logs[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
      Resource = ["${aws_cloudwatch_log_group.dr_db_flow_logs[0].arn}:*"]
    }]
  })
}

resource "aws_flow_log" "dr_db" {
  count    = local.aurora_global ? 1 : 0
  provider = aws.dr

  vpc_id          = aws_vpc.dr_db[0].id
  traffic_type    = "ALL"
  iam_role_arn    = aws_iam_role.dr_db_flow_logs[0].arn
  log_destination = aws_cloudwatch_log_group.dr_db_flow_logs[0].arn

  tags = {
    Name = "wildframe-${var.environment}-dr-db-flow-logs"
  }
}

# --- Alert destination (DR region, KMS-encrypted) ------------------------------
# Subscriptions (email, chat, pager) are an owner action: none is created here
# so no address is committed. Extra topics can be added with dr_alarm_actions.

resource "aws_kms_key" "dr_sns" {
  count    = local.aurora_global ? 1 : 0
  provider = aws.dr

  description             = "KMS key for the DR alarm SNS topic"
  deletion_window_in_days = 30
  enable_key_rotation     = true
  policy                  = local.dr_kms_policy_sns

  tags = {
    Name = "wildframe-${var.environment}-dr-sns"
  }
}

resource "aws_sns_topic" "dr_alarms" {
  count    = local.aurora_global ? 1 : 0
  provider = aws.dr

  name              = "wildframe-${var.environment}-dr-alarms"
  kms_master_key_id = aws_kms_key.dr_sns[0].arn

  tags = {
    Name = "wildframe-${var.environment}-dr-alarms"
  }
}

locals {
  dr_alarm_actions = concat(aws_sns_topic.dr_alarms[*].arn, var.dr_alarm_actions)
}

# --- Replication lag alarms (metrics are published in dr_region) -------------

resource "aws_cloudwatch_metric_alarm" "aurora_global_replication_lag" {
  count    = local.aurora_global ? 1 : 0
  provider = aws.dr

  alarm_name          = "wildframe-${var.environment}-aurora-global-replication-lag"
  alarm_description   = "Aurora Global Database replication lag above 60 s: the cross-region RPO is degrading (docs/runbooks/disaster-recovery.md)"
  namespace           = "AWS/RDS"
  metric_name         = "AuroraGlobalDBReplicationLag"
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 5
  datapoints_to_alarm = 3
  threshold           = 60000 # milliseconds
  comparison_operator = "GreaterThanThreshold"
  # No data means replication stopped publishing: treat as a breach.
  treat_missing_data = "breaching"
  alarm_actions      = local.dr_alarm_actions
  ok_actions         = local.dr_alarm_actions

  dimensions = {
    DBClusterIdentifier = aws_rds_cluster.postgres_dr[0].cluster_identifier
  }

  tags = {
    Name = "wildframe-${var.environment}-aurora-global-replication-lag"
  }
}

# RPOLag is the data-loss exposure if the primary region vanished right now.
# The owner target is 15 min.
resource "aws_cloudwatch_metric_alarm" "aurora_global_rpo_lag" {
  count    = local.aurora_global ? 1 : 0
  provider = aws.dr

  alarm_name          = "wildframe-${var.environment}-aurora-global-rpo-lag"
  alarm_description   = "Aurora Global Database RPO lag above 5 min (target 15 min): page before the RPO is breached"
  namespace           = "AWS/RDS"
  metric_name         = "AuroraGlobalDBRPOLag"
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 5
  datapoints_to_alarm = 3
  threshold           = 300000 # milliseconds
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "breaching"
  alarm_actions       = local.dr_alarm_actions
  ok_actions          = local.dr_alarm_actions

  dimensions = {
    DBClusterIdentifier = aws_rds_cluster.postgres_dr[0].cluster_identifier
  }

  tags = {
    Name = "wildframe-${var.environment}-aurora-global-rpo-lag"
  }
}

output "aurora_global_cluster_id" {
  description = "Aurora Global Database identifier (null when disabled)"
  value       = local.aurora_global ? aws_rds_global_cluster.postgres[0].id : null
}

output "aurora_dr_cluster_endpoint" {
  description = "Writer endpoint of the secondary cluster; read-only until promoted (runbook 4)"
  value       = local.aurora_global ? aws_rds_cluster.postgres_dr[0].endpoint : null
}

output "aurora_dr_reader_endpoint" {
  description = "Reader endpoint of the secondary cluster"
  value       = local.aurora_global ? aws_rds_cluster.postgres_dr[0].reader_endpoint : null
}

output "dr_alarm_topic_arn" {
  description = "SNS topic (DR region) that receives the Aurora Global Database lag alarms; subscribe an on-call destination to it"
  value       = local.aurora_global ? aws_sns_topic.dr_alarms[0].arn : null
}

output "aurora_dr_kms_key_arn" {
  description = "KMS key (DR region) that encrypts the secondary cluster"
  value       = local.aurora_global ? aws_kms_key.dr_rds[0].arn : null
}
