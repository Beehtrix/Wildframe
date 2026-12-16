# Disaster recovery runbook

Closes #1281 and the backup/restore part of #1264. Owner decision: **RPO 15 min, RTO 4 h, cross-region.**

Terraform that backs this runbook: `infrastructure/terraform/dr_aurora_global.tf` (Aurora Global Database secondary, lag alarms), `infrastructure/terraform/dr.tf` (cross-region backup copies, S3 replica) and the `aws_rds_cluster.postgres` block in `main.tf` (PITR, deletion protection). The contract test is `tests/contract/test_terraform_disaster_recovery.py`.

**Status: not yet drilled.** Every duration below is an estimate. The first drill (section 7) replaces them with measured numbers; until then treat the 4 h budget as unproven.

## 1. What is protected, and how

| Store | Authoritative? | Protection | RPO achieved | Restore path |
|---|---|---|---|---|
| Aurora PostgreSQL (all 15 service DBs) | Yes | Automated backups + native PITR, retention `db_backup_retention` (default 30 d, min 7), kept even if the cluster is deleted; deletion protection outside development; **Aurora Global Database** with a standing secondary cluster in the DR region (`aurora_global_enabled`, production by default); hourly AWS Backup snapshot copied to the DR region (`dr_backup_retention_days`, default 35 d) as the second layer | In-region PITR: ~5 min. **Cross-region: seconds** with the Global Database (typically under 1 s lag, alert on `AuroraGlobalDBReplicationLag` above 60 s); about 1 to 2 h from the hourly copy where it is off or after logical corruption | 4.0 (Global DB), 4.2 / 4.3 (backup restore) |
| S3 media bucket | Yes (video objects) | Versioning + cross-region replication with S3 Replication Time Control (99.99 % within 15 min), KMS key in the DR region. Delete markers are not replicated, so "removed" content stays in the replica | 15 min | 4.5 |
| Redis (ElastiCache) | No | Nightly snapshot, 7 d retention (main.tf) | n/a, reconstructable | 5 |
| Kafka (Strimzi, in cluster) | No (see 5) | Topic definitions are in Helm (`kafka-topics.yaml`) | n/a, replayable from the outbox | 5 |
| Terraform state | Yes | Versioned S3 bucket + DynamoDB lock | object versions | `docs/runbooks/terraform-state-migration.md` |
| Secrets (Aurora master password) | Yes | Managed by RDS in Secrets Manager, recreated on restore | n/a | 4.4 |

### Cross-region database: Aurora Global Database (owner decision), plus backups

Owner decision: use an Aurora Global Database so cross-region RPO meets 15 min. `aws_db_instance_automated_backups_replication` does not work on Aurora clusters, and the hourly AWS Backup copy alone gives about 1 to 2 h, so Terraform now runs two layers:

| Layer | Protects against | Cross-region RPO | Terraform |
|---|---|---|---|
| Aurora Global Database (standing secondary in `dr_region`) | Region loss, primary-region outage | Seconds (typically under 1 s lag) | `dr_aurora_global.tf`; primary attached in `main.tf` |
| AWS Backup hourly snapshot, copied to the DR vault | Logical corruption (bad migration, dropped table, bad deploy): the Global DB replicates the damage within a second, so a replica cannot undo it | 1 to 2 h | `dr.tf` |
| In-region PITR | Same, recent window | ~5 min | `main.tf` |

Rules of the Global DB layer:

- `aurora_global_enabled` is `null` by default, meaning **on in production, off elsewhere**. Set it explicitly to override. With it off, the cross-region database RPO falls back to 1 to 2 h and this runbook's section 4.0 does not apply.
- **Cost:** a standing secondary cluster (default 1 instance of `db_instance_class`), its storage, cross-region replication I/O and a small DR VPC. Roughly the price of one more production database instance plus data transfer. Staging and development leave it off.
- Primary and secondary must run the same engine version. Minor upgrades go through the *global* cluster, not each member.
- Alarms (in the DR region): `wildframe-<env>-aurora-global-replication-lag` fires above 60 s (3 of 5 minutes) and `...-aurora-global-rpo-lag` above 5 min. Both treat missing data as a breach. Set `dr_alarm_actions` to an SNS topic in `dr_region` once an on-call destination exists; until then they only change state.
- The DR-region database sits in its own database-only VPC (`dr_vpc_cidr_block`, no internet route). The DR EKS VPC is peered to it at failover (4.1). `dr_app_cidr_blocks` must be the DR EKS VPC CIDR.
- Not covered: Redis and Kafka (reconstructable, section 5), the DR-region EKS and load balancer (built at failover, 4.1).
- Not yet verified on real AWS: nothing here has been applied (no AWS access). The first `terraform plan` and the section 7 drill must confirm the topology.

## 2. Who to call

No on-call roster or paging tool is configured in the repo (`docs/OPERATIONS.md` lists no destinations; Alertmanager sends nowhere). The owner must fill this table before the first drill; the incident commander declares a disaster and starts the clock.

| Role | Responsibility | Name / contact (owner to fill) |
|---|---|---|
| Incident commander | Declares DR, owns the decision to fail over, keeps the timeline | |
| Infrastructure lead | Runs sections 4.1 to 4.5 | |
| Database owner | Section 4.2/4.3 and verification (6) | |
| Application lead | Helm redeploy, smoke tests (4.6) | |
| AWS Support | Restore or copy stuck; quota raises in the DR region | AWS console, Business support case severity "Production system down" |

## 3. Decide: which restore?

| Situation | Action | Section |
|---|---|---|
| Bad write, dropped table, bad migration, primary region healthy | PITR clone in the same region to just before the event | 4.2 |
| Whole primary region unavailable, Global DB enabled | Promote the secondary (detach), stand up compute in `dr_region`, repoint | 4.0, 4.1, 4.4 to 4.6 |
| Whole primary region unavailable, Global DB off or lost | Rebuild in `dr_region` from the cross-region recovery point + replicated bucket | 4.1 to 4.6 |
| Bad write replicated to the secondary (logical corruption) | PITR clone in the primary region, or a recovery point restore; do **not** fail over | 4.2 |
| Planned move of the writer (maintenance, drill) | Managed switchover, no data loss | 8.1 |
| Cluster deleted by mistake | PITR from the retained automated backups (`delete_automated_backups = false`), else the final snapshot `wildframe-production-final` | 4.2 |

Never restore *over* the existing cluster. Always restore to a new cluster identifier, verify, then switch traffic.

## 4. Regional failover, step by step (RTO budget)

Environment: `ENV=production`, `PRIMARY=us-east-1`, `DR=us-west-2` (the defaults of `aws_region` and `dr_region`).

| # | Step | Estimate | Cumulative |
|---|---|---|---|
| 0 | Detect, confirm the region is down, declare DR | 15 min | 0:15 |
| 4.1 | Stand up network, EKS and Redis in the DR region (Terraform) | 40 min | 0:55 |
| 4.2 | Restore Aurora from the newest recovery point | 75 min | 2:10 |
| 4.3 | Add instances, parameter groups, verify | 20 min | 2:30 |
| 4.4 | Secrets, DNS and config | 15 min | 2:45 |
| 4.5 | Point the app at the replicated media bucket | 10 min | 2:55 |
| 4.6 | Helm deploy, smoke tests, verification queries (6) | 30 min | 3:25 |
| | Buffer | 35 min | **4:00** |

With the Global Database enabled, 4.2 and 4.3 are replaced by 4.0 and the serial sum drops to about 2 h (second table). Steps 4.1 and 4.2 run in parallel in practice (different people); the table is the conservative serial sum, which still fits 4 h with a 35 min buffer.

RTO with the Global Database (estimates, undrilled):

| # | Step | Estimate | Cumulative |
|---|---|---|---|
| 0 | Detect, confirm the region is down, declare DR | 15 min | 0:15 |
| 4.0 | Detach and promote the secondary, add a second instance | 15 min (promotion about 1 to 2 min, instance 10 to 15 min, overlaps 4.1) | 0:30 |
| 4.1 | Network, EKS and Redis in the DR region, peering | 45 min (parallel with 4.0) | 1:00 |
| 4.4 | Secrets, DNS and config | 15 min | 1:15 |
| 4.5 | Media bucket | 10 min | 1:25 |
| 4.6 | Helm deploy, smoke tests, verification | 30 min | 1:55 |
| | Buffer | 125 min | **4:00** |

### 4.0 Promote the Global Database secondary (about 15 min, RPO seconds)

Prerequisites: `aurora_global_enabled` was on. Do **not** run `terraform apply` during the incident.

1. Check how far behind the secondary is (this is the data you will lose; the primary region is probably unreachable, so use the DR region's own metric):

```bash
aws cloudwatch get-metric-statistics --region us-west-2 --namespace AWS/RDS \
  --metric-name AuroraGlobalDBRPOLag --dimensions Name=DBClusterIdentifier,Value=wildframe-production-dr \
  --start-time "$(date -u -d '-30 min' +%FT%TZ)" --end-time "$(date -u +%FT%TZ)" --period 60 --statistics Maximum
```

2. Detach the secondary from the global cluster. It becomes a standalone, writable cluster. **This is one-way**: the old primary can never rejoin (failback, section 8.2, rebuilds it).

```bash
aws rds remove-from-global-cluster --region us-west-2 \
  --global-cluster-identifier wildframe-production \
  --db-cluster-identifier "$(aws rds describe-db-clusters --region us-west-2 --db-cluster-identifier wildframe-production-dr --query 'DBClusters[0].DBClusterArn' --output text)"
aws rds wait db-cluster-available --region us-west-2 --db-cluster-identifier wildframe-production-dr
aws rds describe-db-clusters --region us-west-2 --db-cluster-identifier wildframe-production-dr \
  --query 'DBClusters[0].[Status,Endpoint,DBClusterMembers[].[DBInstanceIdentifier,IsClusterWriter]]'
```

   The cluster is writable when its member shows `IsClusterWriter` true. Alternative while the primary region is still partly reachable: `aws rds failover-global-cluster --allow-data-loss --target-db-cluster-identifier <dr cluster arn>`, which keeps the global cluster and demotes the old primary into a secondary when it returns (this is the same path as 8.2 without a rebuild).
3. Add capacity (a standing secondary has one instance by default):

```bash
aws rds create-db-instance --region us-west-2 --db-instance-identifier wildframe-production-dr-2 \
  --db-cluster-identifier wildframe-production-dr --engine aurora-postgresql --db-instance-class db.r6g.xlarge
```

4. Use the cluster writer endpoint from step 2 as the database host in 4.4. Secrets: the managed master secret lives in the failed region; create one in the DR region as in 4.4 (`--manage-master-user-password`). Existing users and grants were replicated, so only the master credential changes. Application database users are unchanged.
5. Run the section 6 queries; the newest row timestamp is the measured RPO.

### 4.1 Infrastructure in the DR region (about 40 min)

The root module is regional. Use a **separate state key** so the DR stack never touches the primary state (see the state-migration runbook for the per-environment backend files).

```bash
cd infrastructure/terraform
terraform init -backend-config=backends/production-dr.hcl   # key: production-dr/terraform.tfstate
terraform apply -var environment=production -var aws_region=us-west-2 \
  -var 'availability_zones=["us-west-2a","us-west-2b","us-west-2c"]' \
  -var dr_enabled=false -var eks_public_access_cidrs='["<corp-egress-cidr>"]' \
  -target=aws_eks_cluster.main -target=aws_eks_node_group.general \
  -target=aws_elasticache_replication_group.redis
```

`dr_enabled=false` (and `-var aurora_global_enabled=false`) is deliberate: the DR stack must not try to replicate back into the failed region or create a second global cluster. Its own VPC is the application VPC; peer it to the standing database VPC and open the route both ways:

```bash
aws ec2 create-vpc-peering-connection --region us-west-2 --vpc-id <dr eks vpc> --peer-vpc-id <wildframe-production-dr-db vpc>
aws ec2 accept-vpc-peering-connection --region us-west-2 --vpc-peering-connection-id <pcx>
# add routes in both VPC route tables (10.20.0.0/16 <-> the EKS VPC CIDR); dr_app_cidr_blocks must equal the EKS VPC CIDR
```

If the primary Terraform state is unreachable, the DR key keeps working because it lives in its own object; if the state bucket's region is down, restore the bucket object from its replica or recreate the stack with a local state and import later (the DR stack is small).

### 4.2 Restore Aurora from a recovery point (about 75 min; Global DB off, or logical corruption)

List cross-region recovery points and pick the newest `COMPLETED` one:

```bash
VAULT=wildframe-production-dr
aws backup list-recovery-points-by-backup-vault --region us-west-2 \
  --backup-vault-name "$VAULT" --by-resource-type Aurora \
  --query 'sort_by(RecoveryPoints,&CreationDate)[-1].[RecoveryPointArn,CreationDate,Status]' --output text
```

Restore it as a new cluster (Aurora needs the cluster API, not `restore-db-instance-from-db-snapshot`):

```bash
aws backup start-restore-job --region us-west-2 \
  --recovery-point-arn "<arn from above>" \
  --iam-role-arn "$(aws iam get-role --role-name wildframe-production-aws-backup --query Role.Arn --output text)" \
  --metadata '{"DBClusterIdentifier":"wildframe-production-dr","Engine":"aurora-postgresql","DBSubnetGroupName":"<dr subnet group>","VpcSecurityGroupIds":"<sg id>","KmsKeyId":"<dr rds kms key>","DeletionProtection":"true"}'
aws backup describe-restore-job --region us-west-2 --restore-job-id <id>   # until COMPLETED
```

In-region PITR (bad write, primary region healthy) is a different command:

```bash
aws rds restore-db-cluster-to-point-in-time --region us-east-1 \
  --db-cluster-identifier wildframe-production-pitr \
  --source-db-cluster-identifier wildframe-production \
  --restore-to-time 2026-12-11T09:55:00Z \
  --db-subnet-group-name wildframe-production-postgres --vpc-security-group-ids <sg id> \
  --kms-key-id <rds kms key arn> --deletion-protection
```

(Use `--use-latest-restorable-time` instead of `--restore-to-time` for "as late as possible". Check the window first: `aws rds describe-db-clusters --db-cluster-identifier wildframe-production --query 'DBClusters[0].[EarliestRestorableTime,LatestRestorableTime]'`.)

### 4.3 Add instances (about 20 min)

A restored cluster has no instances. Create them (same class as `db_instance_class`):

```bash
for i in 1 2; do
  aws rds create-db-instance --region us-west-2 --db-instance-identifier wildframe-production-dr-$i \
    --db-cluster-identifier wildframe-production-dr --engine aurora-postgresql --db-instance-class db.r6g.xlarge
done
aws rds wait db-instance-available --region us-west-2 --db-instance-identifier wildframe-production-dr-1
```

### 4.4 Secrets, DNS, config (about 15 min)

- The restored cluster does not carry the managed master secret. Set one: `aws rds modify-db-cluster --db-cluster-identifier wildframe-production-dr --manage-master-user-password --apply-immediately`, then read the new secret ARN from `describe-db-clusters` (`MasterUserSecret`).
- Update the external-config secret the chart reads (`infra.*` values: database host = the new cluster endpoint, Redis host = the new replication group, Kafka bootstrap unchanged in-cluster). Do not put passwords in values files.
- Lower DNS TTL beforehand (drill item) and repoint the API record to the DR load balancer.

### 4.5 Media (about 10 min)

The replica bucket is `terraform output dr_media_bucket`. Objects are already there; nothing is copied. Point the services at it by overriding the media bucket value in the DR Helm values, and give CloudFront an origin for the replica (or serve directly via presigned URLs until the distribution is recreated). Objects are encrypted with the DR-region KMS key `dr_s3_kms_key_arn`; the services' IAM roles need `kms:Decrypt` on it.

### 4.6 Deploy and smoke (about 30 min)

```bash
helm upgrade --install wildframe infrastructure/helm/wildframe -n wildframe-production \
  -f <dr-values.yaml> --wait --timeout 20m
kubectl -n wildframe-production get pods
```

Then run the verification queries (6) and the pipeline smoke tests against the DR endpoint.

## 5. Redis and Kafka: what is reconstructable

**Redis (ElastiCache, nightly snapshot).** Holds rate-limit counters, caches and idempotency keys. All of it is reconstructable: caches refill, rate-limit windows reset, idempotency keys expire. The one thing that matters is token revocation (logout revokes immediately): after a Redis loss, revoked-but-unexpired access tokens become valid until they expire. For a DR failover, either restore the latest snapshot into the new replication group (`restore-from-snapshot`, 5 to 10 min, loses up to 24 h of revocations) or, safer, keep the access-token lifetime short and force a global session reset (rotate the JWT signing key) as part of failover. Decision for the incident commander; default is to rotate the key.

**Kafka (Strimzi in cluster, replication factor 1 today, see #1282).** Topics are declared in Helm and recreated by the topic operator on deploy. Event data is not the system of record: services write state to Postgres first and publish through an outbox, so after a restore the outbox republishes unpublished rows. Consumers must tolerate replay (event-id dedupe is tracked in #1246). Consumer offsets are lost with the cluster: new consumers start from the configured reset policy, so check each consumer's `auto.offset.reset` and replay the outbox from the restored timestamp. If Kafka topics must be preserved, that requires replication factor 3 and a persistent volume backup (Velero or MirrorMaker 2); that is not in scope here and is the reason the RPO claim covers Postgres and S3 only.

## 6. Verification queries

Run after 4.3 and again after 4.6. Connect with the new master secret via a bastion or `kubectl run psql`.

```sql
-- 1. Freshness: how much data was lost (compare with the incident start time)
SELECT max(created_at) AS newest_row FROM users;          -- auth DB
SELECT max(created_at) AS newest_row FROM content;        -- content DB
-- 2. Newest billing write (each service owns its database; there are no cross-database joins)
SELECT max(created_at) AS newest_row FROM subscriptions;   -- billing DB
-- 3. Extensions and migrations present
SELECT extname FROM pg_extension ORDER BY 1;
SELECT version_num FROM alembic_version;                   -- per service, once Alembic lands
-- 4. Row counts of critical tables match the last known figures from monitoring
SELECT relname, n_live_tup FROM pg_stat_user_tables ORDER BY n_live_tup DESC LIMIT 10;
```

Table names are the `__tablename__` values in each service's models (`users`, `content`, `subscriptions`); run each query in that service's database and adjust if a column differs. Application checks: log in as a test user, play a video (proves the media bucket and KMS), start a checkout in the Stripe test mode, confirm `/health` and `/ready` on every service.

Record: restore start and end times, the newest row timestamp (= measured RPO), and the time of the first successful smoke test (= measured RTO).

## 7. Quarterly restore drill

Run every quarter, in a scratch AWS account or a dedicated `drill` environment, never over production. Owner: database owner. Put the result in `docs/runbooks/dr-drill-log.md` (create on first run).

1. **Prepare (T-1 week).** Confirm the contacts table (section 2) is current; confirm DR vault has recovery points less than 2 h old (`list-recovery-points-by-backup-vault`) and the replica bucket's replication metrics show no failed objects (`ReplicationLatency`, `OperationsFailedReplication` in CloudWatch).
2. **Start the clock** at the simulated declaration.
3. **PITR drill (in-region).** Restore to a point 30 min ago into `wildframe-drill-pitr`; run the section 6 queries; record elapsed time and `max(created_at)` gap.
4. **Cross-region drill.** With the Global DB: do the switchover (8.1) and back in a drill account, record the write-pause time and the lag; also rehearse 4.0 on a throwaway global cluster. Without it, run 4.2 and 4.3 in the DR region into `wildframe-drill-dr`; record backup-to-restore time and the age of the recovery point (the achieved RPO).
5. **Media drill.** Read three random object versions from the replica with the DR KMS key; confirm a deliberately deleted test object still exists in the replica.
6. **Full-stack drill (twice a year).** Do 4.1, 4.4 to 4.6 against the restored cluster.
7. **Teardown.** Delete the drill clusters and instances (`--skip-final-snapshot` is acceptable only for drill identifiers), confirm no `wildframe-drill-*` resources remain.
8. **Record** in the drill log: date, who, recovery point age, each step's duration, total vs the 4 h RTO, defects found, and the follow-up issues. A drill that exceeds RTO or RPO is a P1 follow-up.
9. **Close the loop.** Replace the estimates in section 4 with the measured durations.

Docs also fixed in this change: the snapshot and restore snippets in `docs/OPERATIONS.md` now use the Aurora cluster API and point here.

## 8. Planned switchover, failback and Terraform reconciliation

### 8.1 Planned switchover (no data loss, for maintenance or drills)

Managed switchover is supported for Aurora PostgreSQL 13.4+, 14.x and 15.x (default `postgres_version` is 15.6). It waits for the secondary to catch up, then swaps roles; topology stays intact and the old primary becomes a secondary. Typical duration is minutes; writes are paused for the final sync (plan for 1 to 2 min of write errors, so announce it). Terraform has no switchover operation, so it is a CLI action.

```bash
aws rds switchover-global-cluster --region us-east-1 \
  --global-cluster-identifier wildframe-production \
  --target-db-cluster-identifier <arn of wildframe-production-dr>
aws rds describe-global-clusters --region us-east-1 --global-cluster-identifier wildframe-production \
  --query 'GlobalClusters[0].GlobalClusterMembers[].[DBClusterArn,IsWriter]'
```

Then repoint the services (Helm values `infra.*` database host to the new writer endpoint, or the DNS record if a CNAME fronts the cluster) and run the smoke tests. Do not switch over while `AuroraGlobalDBReplicationLag` is above 60 s; resolve the lag first.

### 8.2 Failback after a region-loss failover

After 4.0 the old primary can never rejoin, so failback is a rebuild. Do it in a calm window, not during the incident.

1. Treat the promoted DR cluster (`wildframe-production-dr`) as the new primary. Create a new global cluster from it: `aws rds create-global-cluster --global-cluster-identifier wildframe-production-b --source-db-cluster-identifier <dr cluster arn>`.
2. Once `us-east-1` is healthy, add a secondary there: `aws rds create-db-cluster --region us-east-1 --db-cluster-identifier wildframe-production-b --engine aurora-postgresql --engine-version <same> --global-cluster-identifier wildframe-production-b --kms-key-id <rds kms key arn> --db-subnet-group-name wildframe-production --vpc-security-group-ids <sg>` and one instance. Wait until `AuroraGlobalDBReplicationLag` is near zero.
3. Planned switchover (8.1) back to `us-east-1`, repoint the services, and keep the old primary names for Terraform (8.3).
4. Media: S3 replication is one-way. Before failing back, copy objects written in the DR bucket to the primary bucket (`aws s3 sync` with versions preserved, or a reverse replication rule), and keep the "removed content stays in S3" rule.
5. Record the dates and the data lost (measured in 4.0 step 5).

### 8.3 Terraform after a failover or switchover

Terraform's view (writer in `us-east-1`) no longer matches AWS. Until reconciled, do not apply the root module. Options: `terraform state rm` the global cluster and the secondary, then `terraform import` them under the new roles; or, for a long-lived swap, re-point `aws_region`/`dr_region` for a new stack. This is the least-tested part: rehearse it in the drill before relying on it.

### 8.4 Alerts to watch

`AuroraGlobalDBReplicationLag` above 60 s (alarm `wildframe-production-aurora-global-replication-lag`) and `AuroraGlobalDBRPOLag` above 5 min: investigate (long-running writes, network, undersized secondary). A sustained lag above 15 min means the RPO target is already breached; escalate to the incident commander.
