"""Terraform encodes the disaster-recovery contract (#1281).

Owner targets: RPO 15 min, RTO 4 h, cross-region. This parses the HCL (no AWS,
no provider download) and pins the settings that make those targets true, so a
refactor cannot silently drop them:

* Aurora keeps automated backups (PITR) for >= 7 days, never deletes them with
  the cluster, and is deletion-protected outside development;
* an AWS Backup plan copies recovery points to a vault in the DR region;
* the media bucket is versioned and replicated cross-region with Replication
  Time Control (15 min), a DR-region KMS key, and delete markers NOT
  replicated (removed content stays in S3).
"""

from __future__ import annotations

from pathlib import Path


import hcl2  # python-hcl2: installed by the CI job; a missing install must fail, not skip

TF_DIR = Path(__file__).resolve().parents[2] / "infrastructure" / "terraform"


def _unq(value):
    if isinstance(value, str) and len(value) >= 2 and value[0] == value[-1] == '"':
        return value[1:-1]
    return value


def _load() -> dict[tuple[str, str], dict]:
    out: dict[tuple[str, str], dict] = {}
    for path in sorted(TF_DIR.glob("*.tf")):
        with path.open() as fh:
            doc = hcl2.load(fh)
        for block in doc.get("resource", []):
            for rtype, named in block.items():
                for name, body in named.items():
                    out[(_unq(rtype), _unq(name))] = body
    return out


def _variables() -> dict[str, dict]:
    out = {}
    for path in sorted(TF_DIR.glob("*.tf")):
        with path.open() as fh:
            doc = hcl2.load(fh)
        for block in doc.get("variable", []):
            for name, body in block.items():
                out[_unq(name)] = body
    return out


RES = _load()


def _one(rtype: str, name: str) -> dict:
    assert (rtype, name) in RES, f"{rtype}.{name} is missing from infrastructure/terraform"
    return RES[(rtype, name)]


def _sub(body: dict, key: str) -> dict:
    blocks = body.get(key)
    assert blocks, f"block `{key}` missing"
    return blocks[0]


def test_aurora_has_pitr_retention_and_keeps_backups():
    c = _one("aws_rds_cluster", "postgres")
    assert "var.db_backup_retention" in str(c["backup_retention_period"])
    default = _variables()["db_backup_retention"]["default"]
    assert default >= 7
    # Without this, deleting the cluster deletes the PITR window with it.
    assert c["delete_automated_backups"] is False


def test_aurora_is_deletion_protected_outside_development():
    c = _one("aws_rds_cluster", "postgres")
    expr = str(c["deletion_protection"])
    assert "development" in expr and "!=" in expr, expr
    assert c["storage_encrypted"] is True


def test_aws_backup_plan_copies_aurora_to_dr_region():
    plan = _one("aws_backup_plan", "aurora")
    rule = _sub(plan, "rule")
    copy = _sub(rule, "copy_action")
    assert "aws_backup_vault.dr" in str(copy["destination_vault_arn"])
    assert "aws_backup_vault.primary" in str(rule["target_vault_name"])
    assert _sub(copy, "lifecycle")["delete_after"]
    vault = _one("aws_backup_vault", "dr")
    assert vault["provider"] == "${aws.dr}"
    assert "aws_kms_key.dr_backup" in str(vault["kms_key_arn"])
    sel = _one("aws_backup_selection", "aurora")
    assert "aws_rds_cluster.postgres.arn" in str(sel["resources"])


def test_backup_schedule_is_at_least_hourly():
    default = _unq(_variables()["dr_backup_schedule"]["default"])
    assert default.startswith("cron(0 * * * ? *)"), default


def test_dr_region_is_a_variable_and_differs_from_primary():
    v = _variables()
    assert _unq(v["dr_region"]["default"]) != _unq(v["aws_region"]["default"])
    assert v["dr_enabled"]["default"] is True


def test_media_bucket_is_versioned_and_replicated_with_rtc():
    ver = _sub(_one("aws_s3_bucket_versioning", "videos"), "versioning_configuration")
    assert _unq(ver["status"]) == "Enabled"
    dr_ver = _sub(_one("aws_s3_bucket_versioning", "videos_dr"), "versioning_configuration")
    assert _unq(dr_ver["status"]) == "Enabled"

    rep = _one("aws_s3_bucket_replication_configuration", "videos")
    assert "aws_s3_bucket.videos.id" in str(rep["bucket"])
    rule = _sub(rep, "rule")
    assert _unq(rule["status"]) == "Enabled"
    dest = _sub(rule, "destination")
    assert "aws_s3_bucket.videos_dr" in str(dest["bucket"])
    assert "aws_kms_key.dr_s3" in str(_sub(dest, "encryption_configuration")["replica_kms_key_id"])
    rtc = _sub(dest, "replication_time")
    assert _unq(rtc["status"]) == "Enabled"
    assert _sub(rtc, "time")["minutes"] == 15  # the RPO


def test_removed_content_is_not_deleted_from_the_replica():
    rule = _sub(_one("aws_s3_bucket_replication_configuration", "videos"), "rule")
    assert _unq(_sub(rule, "delete_marker_replication")["status"]) == "Disabled"


def test_dr_bucket_is_private_and_kms_encrypted_in_the_dr_region():
    bucket = _one("aws_s3_bucket", "videos_dr")
    assert bucket["provider"] == "${aws.dr}"
    pab = _one("aws_s3_bucket_public_access_block", "videos_dr")
    assert all(
        pab[k] is True
        for k in (
            "block_public_acls",
            "block_public_policy",
            "ignore_public_acls",
            "restrict_public_buckets",
        )
    )
    sse = _sub(
        _sub(_one("aws_s3_bucket_server_side_encryption_configuration", "videos_dr"), "rule"),
        "apply_server_side_encryption_by_default",
    )
    assert _unq(sse["sse_algorithm"]) == "aws:kms"
    key = _one("aws_kms_key", "dr_s3")
    assert key["provider"] == "${aws.dr}" and key["enable_key_rotation"] is True


# --- Aurora Global Database: cross-region RPO of seconds ---------------------


def test_aurora_global_cluster_exists_and_is_protected():
    g = _one("aws_rds_global_cluster", "postgres")
    assert _unq(g["engine"]) == "aurora-postgresql"
    assert g["deletion_protection"] is True
    assert g["storage_encrypted"] is True
    # Engine version must follow the primary's, or the secondary cannot join.
    assert "var.postgres_version" in str(g["engine_version"])
    assert _one("aws_rds_cluster", "postgres")["engine_version"] == "${var.postgres_version}"


def test_aurora_global_primary_is_attached():
    primary = _one("aws_rds_cluster", "postgres")
    assert "aws_rds_global_cluster.postgres" in str(primary["global_cluster_identifier"])


def test_aurora_global_secondary_is_in_the_dr_region_and_a_member():
    sec = _one("aws_rds_cluster", "postgres_dr")
    assert sec["provider"] == "${aws.dr}"
    assert "aws_rds_global_cluster.postgres" in str(sec["global_cluster_identifier"])
    assert "aws_kms_key.dr_rds" in str(sec["kms_key_id"])
    assert sec["storage_encrypted"] is True
    assert sec["deletion_protection"] is True
    # A Global Database member must not carry its own credentials or a
    # replication source (that is a regular cross-region replica instead).
    for forbidden in (
        "master_username",
        "master_password",
        "manage_master_user_password",
        "replication_source_identifier",
    ):
        assert forbidden not in sec, forbidden
    assert "aws_rds_cluster_instance.postgres" in str(sec["depends_on"])
    inst = _one("aws_rds_cluster_instance", "postgres_dr")
    assert inst["provider"] == "${aws.dr}"
    assert "aws_rds_cluster.postgres_dr" in str(inst["cluster_identifier"])
    for name in ("aws_db_subnet_group", "aws_security_group", "aws_rds_cluster_parameter_group"):
        assert _one(name, "postgres_dr")["provider"] == "${aws.dr}", name
    assert _one("aws_kms_key", "dr_rds")["provider"] == "${aws.dr}"
    assert _one("aws_kms_key", "dr_rds")["enable_key_rotation"] is True


def test_aurora_global_is_gated_by_the_variable_and_on_in_production():
    gate = _variables()["aurora_global_enabled"]
    assert _unq(gate["type"]) in ("bool", "${bool}") and gate["default"] is None
    main = (TF_DIR / "main.tf").read_text()
    # null -> production only; an explicit true/false always wins.
    assert 'var.aurora_global_enabled == null ? var.environment == "production"' in main
    for rtype, name in (
        ("aws_rds_global_cluster", "postgres"),
        ("aws_rds_cluster", "postgres_dr"),
        ("aws_rds_cluster_instance", "postgres_dr"),
        ("aws_kms_key", "dr_rds"),
        ("aws_db_subnet_group", "postgres_dr"),
        ("aws_security_group", "postgres_dr"),
        ("aws_cloudwatch_metric_alarm", "aurora_global_replication_lag"),
    ):
        assert "local.aurora_global" in str(_one(rtype, name)["count"]), (rtype, name)
    assert "local.aurora_global" in str(
        _one("aws_rds_cluster", "postgres")["global_cluster_identifier"]
    )


def test_aurora_global_replication_lag_alarm_fires_over_60_seconds():
    a = _one("aws_cloudwatch_metric_alarm", "aurora_global_replication_lag")
    assert a["provider"] == "${aws.dr}"  # the metric is published in the DR region
    assert _unq(a["metric_name"]) == "AuroraGlobalDBReplicationLag"
    assert _unq(a["namespace"]) == "AWS/RDS"
    assert a["threshold"] == 60000  # milliseconds
    assert _unq(a["comparison_operator"]) == "GreaterThanThreshold"
    assert _unq(a["treat_missing_data"]) == "breaching"
    assert "aws_rds_cluster.postgres_dr" in str(a["dimensions"])


def test_aws_backup_stays_as_second_layer_for_logical_corruption():
    # A Global Database replicates a bad write; recovery points are the way back.
    assert _one("aws_backup_plan", "aurora")
    assert "aws_rds_cluster.postgres.arn" in str(
        _one("aws_backup_selection", "aurora")["resources"]
    )


def test_aurora_global_alarms_notify_an_encrypted_dr_topic():
    topic = _one("aws_sns_topic", "dr_alarms")
    assert topic["provider"] == "${aws.dr}"
    assert "aws_kms_key.dr_sns" in str(topic["kms_master_key_id"])
    for name in ("aurora_global_replication_lag", "aurora_global_rpo_lag"):
        a = _one("aws_cloudwatch_metric_alarm", name)
        assert "local.dr_alarm_actions" in str(a["alarm_actions"]), name
    assert "aws_sns_topic.dr_alarms" in (TF_DIR / "dr_aurora_global.tf").read_text()


def test_aurora_global_secondary_is_monitored_backed_up_and_flow_logged():
    inst = _one("aws_rds_cluster_instance", "postgres_dr")
    assert inst["monitoring_interval"] == 60
    assert "aws_iam_role.rds_monitoring_dr" in str(inst["monitoring_role_arn"])
    sel = _one("aws_backup_selection", "aurora_dr_secondary")
    assert sel["provider"] == "${aws.dr}"
    assert "aws_rds_cluster.postgres_dr" in str(sel["resources"])
    assert _one("aws_backup_plan", "aurora_dr_secondary")["provider"] == "${aws.dr}"
    flow = _one("aws_flow_log", "dr_db")
    assert flow["provider"] == "${aws.dr}" and "aws_vpc.dr_db" in str(flow["vpc_id"])


def test_dr_kms_keys_have_explicit_policies():
    for name in ("dr_rds", "dr_sns", "dr_logs", "dr_backup", "dr_s3"):
        assert "policy" in _one("aws_kms_key", name), name


def test_dr_media_replica_has_logging_lifecycle_and_notifications_and_keeps_versions():
    assert "aws_s3_bucket.dr_logs" in str(
        _one("aws_s3_bucket_logging", "videos_dr")["target_bucket"]
    )
    assert _one("aws_s3_bucket_notification", "videos_dr")["eventbridge"] is True
    life = _sub(_one("aws_s3_bucket_lifecycle_configuration", "videos_dr"), "rule")
    # "Removed" content stays in S3: lifecycle may tier but never expire.
    assert "expiration" not in life and "noncurrent_version_expiration" not in life
