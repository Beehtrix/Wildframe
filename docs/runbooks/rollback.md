# Runbook: roll back a deployment

Status: written for a pipeline that has **never run against a real cluster**
(see "What has not been verified" in docs/DEPLOYMENT_GUIDE.md). Treat the first
real rollback as a drill and fix this page with what you learn.

## Names the pipeline uses

| | Staging | Production |
|---|---|---|
| Helm release | `wildframe-staging` | `wildframe-prod` |
| Namespace | `wildframe-staging` | `wildframe-production` |
| Values file | `infrastructure/helm/values-staging.yaml` | `infrastructure/helm/values-production.yaml` |
| GitHub environment | `staging` | `production` |

Image tags are `sha-<40-char commit>`; the commit is in the run's summary.

## Automatic rollback (nothing to do)

`Deploy Staging` / `Deploy Production` in `.github/workflows/ci-cd.yml` roll back
by themselves when:

1. `helm upgrade --atomic --wait` fails (Helm reverts, the job fails), or
2. rollout verification or `scripts/deploy/smoke.sh` fails, or
3. (production) `scripts/deploy/watch-prometheus.sh` sees the 5xx ratio above
   `MAX_ERROR_RATE` (2%) or p95 above `MAX_P95_SECONDS` (1.5 s) for
   `BREACH_SAMPLES` (3) consecutive samples inside `WATCH_MINUTES` (10), or
   cannot query Prometheus at all.

In cases 2 and 3 the job runs `helm rollback <release> <previous revision>`
(the revision recorded before the upgrade) and stays **red**. The run summary
says `ROLLED BACK to revision N`. If it was a first install there is no previous
revision; the job fails with an error and you must investigate by hand.

## Manual rollback

Use the **Rollback** workflow (Actions > Rollback > Run workflow):

- `environment`: staging or production (production asks the `production`
  reviewers for approval, as the deploy does; have a reviewer ready).
- `revision`: a number from `helm history`, or blank for the previous revision.
- `reason`: free text, recorded in the run summary.

It rolls back, waits for every deployment, runs the smoke test and prints
`helm history`. It shares the `deploy-<env>` concurrency group, so it queues
behind an in-flight deploy instead of racing it.

### By hand (pipeline or GitHub down)

```bash
aws eks update-kubeconfig --name <EKS_CLUSTER_NAME> --region <AWS_REGION>
helm history wildframe-prod -n wildframe-production --max 10
helm rollback wildframe-prod <REVISION> -n wildframe-production --wait --timeout 15m
kubectl get deployments -n wildframe-production
kubectl rollout status deployment/api-gateway -n wildframe-production
```

Pick the revision whose `STATUS` is `superseded` or `deployed` and whose
`DESCRIPTION` is the last release you trust. Do not use `kubectl rollout undo` on
single Deployments: it drifts the release away from Helm's record.

## Verify

```bash
kubectl -n wildframe-production port-forward svc/api-gateway 18080:80 &
SMOKE_BASE_URL=https://<production host> SMOKE_INTERNAL_URL=http://127.0.0.1:18080 \
  scripts/deploy/smoke.sh
```

Then watch error rate and p95 on the Grafana dashboards for 10 minutes.

## Database changes are NOT rolled back

`helm rollback` restores Kubernetes objects only. If the failed release ran a
migration, the old code now runs against the new schema.

- Migrations must be backward compatible with the previous release (add
  columns/tables first, remove them one release later). Then a rollback is safe.
- If a migration was not backward compatible, do not roll back blindly:
  restore from backup (RPO 15 min) or ship a forward fix.
- Until Alembic lands (#1137) the pipeline applies no migrations at all; see
  `scripts/deploy/migrate.sh`.

## After a rollback

1. Leave the failed commit alone; revert or fix forward on `main`. The next push
   deploys staging again and will be gated the same way.
2. Open an incident note: commit, revision, breached metric, who approved.
3. If the automatic watch fired on a false positive, tune the thresholds in the
   workflow/variables rather than disabling the watch.
