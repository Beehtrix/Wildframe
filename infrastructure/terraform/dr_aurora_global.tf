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

resource "aws_kms_key" "dr_rds" {
  count    = local.aurora_global ? 1 : 0
  provider = aws.dr

  description             = "KMS key for the secondary Aurora cluster in the DR region"
  deletion_window_in_days = 30
  enable_key_rotation     = true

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
  performance_insights_enabled          = true
  performance_insights_kms_key_id       = aws_kms_key.dr_rds[0].arn
  performance_insights_retention_period = 7
  preferred_maintenance_window          = "sun:05:00-sun:06:00"
  copy_tags_to_snapshot                 = true

  tags = {
    Name = "wildframe-${var.environment}-dr-${count.index + 1}"
  }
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
  alarm_actions      = var.dr_alarm_actions
  ok_actions         = var.dr_alarm_actions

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
  alarm_actions       = var.dr_alarm_actions
  ok_actions          = var.dr_alarm_actions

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

output "aurora_dr_kms_key_arn" {
  description = "KMS key (DR region) that encrypts the secondary cluster"
  value       = local.aurora_global ? aws_kms_key.dr_rds[0].arn : null
}
