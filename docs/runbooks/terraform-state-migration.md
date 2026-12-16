# Terraform state migration: one state per environment

For #1274. **The owner runs every command here; agents and CI never run Terraform against real AWS.** Before this change `main.tf` had a literal backend key `prod/terraform.tfstate`, so `-var environment=staging` read the production state. Now the backend is partial and each environment has its own file:

| Environment | Backend file | State key |
|---|---|---|
| development | `backends/development.hcl` | `development/terraform.tfstate` |
| staging | `backends/staging.hcl` | `staging/terraform.tfstate` |
| production | `backends/production.hcl` | `production/terraform.tfstate` |
| production DR stack | `backends/production-dr.hcl` | `production-dr/terraform.tfstate` |

(The directory is `backends/`, not `env/`, because the repo `.gitignore` ignores every `env/` directory.)

Same bucket (`wildframe-terraform-state`) and the same lock table (`terraform-locks`); the lock id contains the key, so environments lock independently.

Only **production** has existing state (nothing else has ever been deployed). The migration copies `prod/terraform.tfstate` to `production/terraform.tfstate`. The old object is never deleted by this procedure, so rollback is cheap.

## 0. Preconditions

- Credentials for the state account with read/write on the state bucket and the lock table; `terraform` at the version in CI (1.9.x or later).
- Nobody else is running `plan`/`apply`. Announce a freeze. A leftover lock shows as `Error acquiring the state lock`.
- Work from `infrastructure/terraform`.

```bash
export AWS_REGION=us-east-1
BUCKET=wildframe-terraform-state
cd infrastructure/terraform
```

## 1. Back up the current state (independent copies)

```bash
# 1a. Be on the OLD code (before this PR) so init sees the old backend.
git fetch origin && git checkout <commit-before-this-PR>
rm -rf .terraform && terraform init -input=false

# 1b. Copy from the backend itself
terraform state pull > "$HOME/tfstate-prod-$(date +%Y%m%dT%H%M%S).json"

# 1c. Server-side copy inside the bucket
aws s3 cp "s3://$BUCKET/prod/terraform.tfstate" "s3://$BUCKET/backups/prod-$(date +%Y%m%dT%H%M%S).tfstate"

# 1d. Record the current S3 object version id for rollback
aws s3api list-object-versions --bucket "$BUCKET" --prefix prod/terraform.tfstate \
  --query 'Versions[?IsLatest].[VersionId,LastModified]' --output text | tee "$HOME/tfstate-prod-versionid.txt"

# 1e. Baseline: the plan must be a no-op before you touch anything
terraform plan -var environment=production -var 'eks_public_access_cidrs=["<corp-cidr>"]' -detailed-exitcode
echo "exit=$?"   # 0 = no changes. 2 = drift: STOP and resolve it first.
```

Check the pulled file: `jq '.resources | length' "$HOME"/tfstate-prod-*.json` must print a number greater than 0.

## 2. Migrate to the new backend

```bash
git checkout <this-PR-merge-commit-or-main-after-merge>
terraform init -migrate-state -backend-config=backends/production.hcl
```

Terraform reports that the backend configuration changed and asks `Do you want to copy existing state to the new backend?`. Answer **yes**. If it does not ask (because `.terraform/` was cleared), run `terraform init -reconfigure -backend-config=backends/production.hcl` and push the backup: `terraform state push "$HOME/tfstate-prod-<timestamp>.json"`.

The old object `prod/terraform.tfstate` stays in the bucket untouched.

## 3. Verify

```bash
# 3a. The new key exists and matches the backup
aws s3api head-object --bucket "$BUCKET" --key production/terraform.tfstate
terraform state pull | jq -S 'del(.serial,.lineage)' > /tmp/new.json
jq -S 'del(.serial,.lineage)' "$HOME"/tfstate-prod-<timestamp>.json > /tmp/old.json
diff /tmp/old.json /tmp/new.json && echo IDENTICAL

# 3b. Same resource count
terraform state list | wc -l

# 3c. Plan is a no-op with the new backend
terraform plan -var environment=production -var 'eks_public_access_cidrs=["<corp-cidr>"]' -detailed-exitcode
echo "exit=$?"   # must be 0
```

Any non-zero exit or diff: do not apply anything; go to Rollback.

## 4. Staging and development (no migration)

They have no state yet, so the first init creates it under their own key. Prove isolation before the first apply:

```bash
rm -rf .terraform && terraform init -backend-config=backends/staging.hcl
terraform state list     # must be empty, NOT the production resources
```

Always pass the matching pair: `-backend-config=backends/<env>.hcl` with `-var environment=<env>`. When switching environment in the same checkout, re-init with `-reconfigure`, or use a fresh clone per environment.

## 5. Rollback

Safe at any point: the original object is never modified or deleted by this procedure.

```bash
git checkout <commit-before-this-PR>
rm -rf .terraform && terraform init -input=false      # points at prod/terraform.tfstate again
terraform plan -var environment=production -var 'eks_public_access_cidrs=["<corp-cidr>"]' -detailed-exitcode   # expect 0
```

If `prod/terraform.tfstate` itself was damaged, restore it from any one backup:

```bash
terraform state push "$HOME/tfstate-prod-<timestamp>.json"
aws s3 cp "s3://$BUCKET/backups/prod-<timestamp>.tfstate" "s3://$BUCKET/prod/terraform.tfstate"
aws s3api copy-object --bucket "$BUCKET" --key prod/terraform.tfstate \
  --copy-source "$BUCKET/prod/terraform.tfstate?versionId=<id from 1d>"
```

A stuck lock (only after confirming nobody is running Terraform): `terraform force-unlock <LockID>`.

## 6. Clean-up (after one clean production apply on the new key)

Keep `prod/terraform.tfstate` and `backups/` for 30 days, then remove them. Bucket versioning keeps history either way.

## Not covered

- The state bucket and lock table come from the `manage_terraform_state_bucket` bootstrap in `main.tf`; unchanged.
- CI does not run Terraform yet (#1279). When it does, use `init -backend=false` for `validate` and the matching `backends/*.hcl` for plans.
