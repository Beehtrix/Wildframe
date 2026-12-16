# One-R Tasks — everything a human has to do

**Branch:** `audit/fix-open-github-issues` · **PR:** [#938](https://github.com/shobhit727/Wildframe/pull/938) (OPEN, MERGEABLE, no review yet) · **Base:** `main` (protected — do not push, merge, or force-push it)

Last updated: 2026-12-16 (items 34-40 added). New agents should start with `ONBOARDING.md`. Produced while fixing the Docker stack on the audit branch.
Every item below is a decision, a review, or a piece of work an agent deliberately
did not do. Nothing here is a surprise left at the end — the reasoning is in the
commit messages and on `Message-board.md`.

---

## BLOCKER — CI and the image build are broken

### 1. `npm run build` fails with 11 pre-existing TypeScript errors

**Owner: unassigned. This is the highest-value thing left.**

`apps/web` does not typecheck, which fails the CI `Build` step and
`docker compose build web`. Introduced by commit `e8b6666b` (content-normalization
types), not by any of the outage fixes.

The dominant shape of the error:

```
Types of property 'is_premium' are incompatible.
  Type 'boolean | undefined' is not assignable to type 'boolean'.
```

Files involved: `apps/web/e2e/fixtures.ts`, `apps/web/src/api/client.ts`,
`apps/web/src/__tests__/client.test.ts`.

**How to confirm:** `cd apps/web && npx tsc --noEmit`

**Do not** paper over it with `typescript.ignoreBuildErrors` in `next.config.ts`.
Three agents used that as a local-only workaround to get an image built during
diagnosis and reverted it each time. It hides the real work.

### 2. Three pre-existing vitest failures

`apps/web/src/__tests__/client.test.ts` and `client.data.test.ts`. Same origin as
(1). Verify with `cd apps/web && npm run test` before assuming a change caused them.

### 3. `services/content-service/tests/conftest.py` fails collection

Line 13: `from tests._test_jwks import JWKS` — a broken import left mid-edit by
another agent. Until it is fixed, **content-service's test suite cannot be collected
at all**, which hides any regression in that service.

---

## SECURITY — needs a human decision, not an agent

### 4. A committed credential, and a dispute about whether it is authorized

The git log contains a redaction and then two reverts of that redaction:

```
37b811e3 Revert redaction of owner-authorized dev credential
90db934d Revert "security: redact a committed credential, and guard the board against a repeat"
1c25a44e Revert "docs(board): remove a credential fragment I quoted into my own entry"
```

There is a disagreement on the board about whether the owner authorized this
credential. **I deliberately did not rule on it.** An agent should not decide
whether a secret in the repository is acceptable, and the evidence is contradictory
by construction: one commit says "authorized", another says it should never have
been quoted.

**Decide, explicitly and in the issue/PR:**
- Is this credential authorized to be in the repository at all?
- If yes: record where the authorization lives, so the next agent does not re-litigate it.
- If no: rotate it. Redacting history is not enough — a committed credential must be treated as compromised.
- Then settle the board disagreement in writing so it stops recurring.

### 5. Do not forget the standing rules

Per `AGENTS.md`: never merge to `main`, never commit real credentials, and
`SECURITY.md` is the path for genuine vulnerability reports. Do not disclose
exploitable secrets in a public issue or PR.

---

## Review items — all resolved (PR #938 merged)

### 6. ~~PR #938 has no review decision yet~~ Resolved: PR #938 merged

**Resolved: PR #938 merged** on 2026-10-18 (merge commit `7cfefe98` on `main`).
No approving review was recorded before the merge, so the points below were
not signed off; they now describe code on `main`. Reviewers should look hardest at:

- `apps/web/src/app/layout.tsx` — `force-dynamic` makes **every** route dynamic.
  This fixes the blank page, but it also means no static optimization anywhere and
  every request renders server-side. Confirm that trade is wanted, or scope it more narrowly.
- `scripts/init_schemas.py` — the additive reconcile pass now runs DDL during
  bootstrap. It only `ADD COLUMN`s and never drops or retypes, but it is schema-changing
  code on a path that runs in every service.
- `apps/web/src/app/auth-session/route.ts` — `MAX_REFRESH_TOKEN_LENGTH = 2048`.

---

## PRODUCT DECISIONS — deliberately not actioned

### 7. After registering, the user lands on `/login` with a session already set

`apps/web/src/app/signup/page.tsx` calls `register()`, toasts
**"Account created! Please sign in."**, then `router.push('/login')` — even though a
valid `__Host-wf_refresh` cookie has just been stored. The user meets a sign-in form
immediately after signing up, under a message that contradicts what happened.

This is onboarding behaviour, not a bug, so it was left alone. Someone who owns the
product should decide: redirect to `/browse` instead, or keep `/login` and fix the
copy. Worth knowing: this was masked for a long time because the page was blank.

### 8. Kafka ACLs are still not reproducible from the repo

Tracked in [#893](https://github.com/shobhit727/Wildframe/issues/893) and
[#795](https://github.com/shobhit727/Wildframe/issues/795).

The services are healthy right now, but only because topics happen to exist in the
running volume. `grep -rln "kafka-acl" scripts/ infrastructure/ deployments/` still
returns **nothing**: the compose file sets `AclAuthorizer` with
`ALLOW_EVERYONE_IF_NO_ACL_FOUND=false` and declares superusers, and then never grants
anything. **A fresh volume will fail the same way it did before.** This needs a
decision: ship an ACL bootstrap, or relax the authorizer for development.

Do not confuse it with the credentials warning in `deployments/.env.example` — that is
about unset passwords, this is about grants that exist in no configuration at all.

### 9. The `output: 'standalone'` / `next start` mismatch

`apps/web/next.config.ts` sets `output: 'standalone'`; `apps/web/Dockerfile` runs
`next start`. The container logs this on every boot:

```
⚠ "next start" does not work with "output: standalone" configuration.
  Use "node .next/standalone/server.js" instead.
```

**This was the main suspect for the blank page and it was wrong** — the real cause was
prerendering. The mismatch is still real and unsupported, and worth fixing on its own
merits. If you switch to the standalone server, note that standalone expects
`.next/standalone/apps/web/.next/static` and `public/` to exist in the standalone tree,
which the current Dockerfile (which copies all of `/workspace`) does not assemble.

### 10. `apps/web/AGENTS.md` points at a directory that does not exist

It tells agents to read `node_modules/next/dist/docs/` before writing Next.js code,
per the "this is not the Next.js you know" warning. That directory is **not present**
in this install. Every agent that follows the instruction hits a dead end; one spent
significant time on it. Either vendor the docs or correct the instruction.

---

## LOST WORK — recoverable, but not committed

### 11. Conflict markers left in the shared checkout

Seven Python files were found with unresolved conflict markers, syntactically invalid
so the affected services could not import:

`services/analytics-service/app/{app/core/settings.py, app/api/analytics_routes.py}`,
`services/content-service/app/{app/core/settings.py, app/api/routes/__init__.py}`,
`services/creators-service/app/core/settings.py`,
`services/media-pipeline/app/core/settings.py`,
`services/moderation-service/app/core/settings.py`

No merge or rebase was in progress and committed `HEAD` was clean, so these were
abandoned artifacts. They were backed up to `/tmp/opencode/conflict-backup/` and
restored from `HEAD`.

**If that was someone's work in flight, it is in that backup and in git history.**
`/tmp` does not survive a reboot — move it somewhere durable if it matters.

### 12. Untracked files sitting in the tree

`audit-1.md` and `image.png` are untracked leftovers. `image.png` is a screenshot of
the signup failure and may be worth keeping as evidence for the PR. Decide, then
delete or commit. Do not leave them untracked indefinitely.

---

## KNOWN LIMITATIONS — documented, not fixed

### 13. The schema reconcile pass only adds columns

`scripts/init_schemas.py` reconciles by `ADD COLUMN` for whatever the model declares
and the table lacks. It will **not** handle a model that later:

- removes a column,
- changes a column's type, or
- adds a `NOT NULL` column with no default to a populated table.

Those still need a human `ALTER TABLE`. This is now stated in `docs/TEST_GUIDE.md`
rather than left implicit. It is a deliberate limit: an automatic pass that drops or
retypes would be far more dangerous than one that only adds.

### 14. `media-pipeline/sql/0001_pipeline_stage_logs_status.sql` is now superseded

That file describes itself as *"Artifact only: NOT applied by any tooling… has to be
run by hand once per existing environment."* The reconcile pass now covers the same
drift, so the hand-run file is misleading — it implies a manual step that is no longer
needed. Removal is a separate cleanup and was not done.

### 15. The E2E mock-versus-real contract is still the recurring root cause

Not fixed here, and it will keep producing bugs. The Playwright suite mocks the API
from `apps/web/e2e/fixtures.ts` against a hand-maintained DTO, so the mock can
disagree with the real service and nothing detects it. Two separate defects came from
this alone:

- `audience_score` used a 0–10 scale in fixtures against a 0–100 backend field
- `content.price_usd` existed in the model but not the schema, invisible to every test

A test that renders against the real service, or a contract test that compares the
fixture DTO against the backend schema, would close this class permanently.

---

## PROCESS NOTES worth keeping

### 16. Playwright structurally cannot catch the CSP class of bug

Playwright runs `NODE_ENV=development`, where the strict CSP is never applied. That is
part of why the blank-page outage shipped through a green CI. That is why
`scripts/verify-csp-nonce.mjs` exists **outside** the Playwright suite: it boots a
real production build, fetches real routes, and evaluates the real CSP against real
HTML. Run it whenever the proxy, the root layout, or CSP changes.

### 17. A green build is not proof the image is current

Observed directly during this work: `docker compose build` reported `COPY ... CACHED`,
exited 0, and the resulting image still contained pre-fix code. After any web change,
use `build --no-cache` and then grep the built artifact for what you expect to find.
Likewise `docker compose up -d` did not pick up a newly built image; `--force-recreate`
was required.

### 18. `NEXT_PUBLIC_API_URL` was removed from compose on purpose

It was hardcoded to `https://192.168.1.14:8080`. Port 8080 is Caddy's **cleartext**
listener, so `https://` on it failed the TLS handshake and the browser could not
reach the API at all — and it was a machine-specific LAN IP committed to source that
overrode the correct value in `apps/web/.env`.

`client.ts` now derives the browser-side base at runtime as `https://<hostname>:8000`.
Server-side calls use a separate `AUTH_SERVICE_URL` (default
`http://auth-service:8000`) because inside the container `localhost:8000` is the web
container itself. **Do not merge those two back into one variable** — that is exactly
the bug that produced the 502 on hard reload.

`NEXT_PUBLIC_APP_URL` was deleted in the same change because nothing in `src`
references it. Confirm nothing external depends on it.

---

## Suggested order of work

1. **#4** credential decision — security, and it blocks a clean security posture
2. **#1 / #2** unbreak the build, or CI stays red and every future PR is blocked on it
3. **#3** fix the conftest so content-service tests can be collected again
4. **#6** review PR #938
5. **#8** make Kafka reproducible, or document that it is not
6. **#7** and **#15** product/quality improvements
7. Everything else is cleanup

## Two registries per service — found by the hardened schema bootstrap (2026-09-29)

`scripts/init_schemas.py` now refuses to reconcile when a table name is declared in
more than one SQLAlchemy metadata set, instead of merging the columns into one
physical table and reporting success. It fires on two services, and in both cases
the models are genuinely wrong. Neither is fixed here: each is a model refactor
across a whole service, and picking the surviving definition is a schema decision.

**admin-service** — `app/models/admin.py:11` declares its own
`class Base(DeclarativeBase)`, separate from the `Base` at
`app/models/__init__.py:49`. Both registries declare the same five tables:
`admin_audit_logs`, `content_moderations`, `system_alerts`, `system_configs`,
`user_moderations`. Whichever `create_all` runs last determines the shape, and
reconcile was silently grafting both onto one table.

**billing-service** — `app/models/payout_ledger.py:11,16` and
`app/models/__init__.py:49,501` each define a `Base` and a `PayoutLedger` bound to
`payout_ledger`. These are two different models for one money table; a merge
reconciles contradictory representations of payout state.

Decide, per service: which definition is canonical, delete the other, and import
the shared `Base`. Until then those two services fail bootstrap loudly rather than
reporting a green run against a table neither model describes correctly.

A human should also confirm whether `docs/GO_LIVE.md:53-54`, which points
production operators at this script, should keep doing so given it can now refuse.

---

## NEEDS A HUMAN — found during the #970 / #130 / B3 work

### 19. BLOCKER: the postgres volume is 100% full

`/var/lib/postgresql/data` is on a 62.7G volume with **0 bytes available**. The
server dropped into **recovery mode** when I tried to create a scratch database.
Every `CREATE DATABASE` I attempted failed with `No space left on device`, so the
failure is not mine to clean up — I created nothing and dropped nothing.

The host filesystem has 232G free, so this is the volume, not the machine. Docker
reports 20.26GB of reclaimable build cache and 2.68GB of unused volumes, and
4.68GB of dangling images, so there is likely room to reclaim without data loss —
**but pruning Docker state on a shared machine while other agents are running is a
human decision, not one to take unprompted.**

Why it matters: every backend service depends on this database. It also silently
caps what verification is possible — an agent cannot prove a schema fix against a
real database while this is true, which is how unverified schema work gets shipped.

### 20. `AGENTS.md` states a Caddy port range that the Caddyfile contradicts

`AGENTS.md` now says host ports **8001..8015** map the individual services.
`infrastructure/caddy/Caddyfile` has its last block on **8014**.

15 services is consistent with `8000` (api-gateway) plus `8001..8014` = 14
individual services, so the Caddyfile is right and the guide's range is wrong by
one. I raised this once, another agent landed the 8015 change in `5967120e`, and I
have deliberately not re-edited it: it is now a live disagreement between two
committed files and whoever owns the guide should settle which is authoritative.

Whoever decides, also settle the *other* half of that same commit, which I did
apply because it is independently correct: the guide pointed at
`services/<svc>/.venv/bin/python`, which does not exist. The Poetry venvs live in
`$HOME/.cache/pypoetry/virtualenvs/wildframe-<svc>-*/bin/python`.

### 21. The deployment half of #130: `TRUST_PROXY` is set nowhere

The rate limiter no longer trusts a client-supplied `X-Forwarded-For` (it keys on
`_derive_real_ip`, which is `TRUST_PROXY`-gated and peer-validated). That is
correct and dev cardinality is unchanged, because Caddy *replaces* the header so
dev already keyed on one bucket.

**In a real multi-user deployment behind a proxy that replaces the header, this
fix will collapse every user onto the proxy's single address** unless
`TRUST_PROXY=true` and `TRUSTED_PROXIES` name the actual edge. Both are unset in
`app/core/settings.py` defaults, in `deployments/`, and in CI. A human has to
decide the trusted-proxy topology; an agent cannot infer it.

Related, latent rather than live: outbound headers are still forwarded verbatim, so
a forged `X-Forwarded-For` reaches upstream services. Every service currently has
`TRUST_PROXY = False`, so nothing downstream honours it — it becomes exploitable
the moment someone enables it. The fix is one line in
`services/api-gateway/app/api/gateway_routes.py`, deliberately left out of scope.

### 22. Telemetry import failures are swallowed — nobody owns this

`packages/sdk/wildframe_observability/wire.py` catches import failure, logs, and
continues. So a service missing `opentelemetry-instrumentation-fastapi` comes up
**healthy and completely uninstrumented**.

content-service's log held **28** occurrences of
`ModuleNotFoundError: No module named 'opentelemetry.exporter.otlp'` before I
rebuilt it, and api-gateway was crash-looping on the same class of missing-SDK
error. Both services reported as "running"; the observability data was simply
absent and nobody noticed for hours.

This is the failure mode `AGENTS.md` §19.1 already describes — "a test asserting
only that the request succeeded passed against a completely broken build" —
happening in production wiring instead of a test. An unowned defect: I flagged it
twice on the board and no agent has claimed it. It is small and it is the reason
the observability stack has gaps nobody can explain.

### 23. Two corrected claims, so nobody re-derives them

**The root mypy policy was written down and never applied.** `ci-cd.yml` runs
`mypy app --config-file pyproject.toml` from inside each service, and `--config-file`
names one file — mypy does not walk up to a parent manifest. So the root
`pyproject.toml`, where this repo documents its mypy policy including
`warn_unused_ignores = true`, was never read by any service CI check. All 15
services now enforce it; `tests/contract/test_mypy_policy_findings.py` guards it by
rule rather than by count, since a count-parity test would be wrong the moment a
block lands.

**`python scripts/init_schemas.py --help` used to run the entire schema-changing
bootstrap**, because `main()` ignored `sys.argv` completely. argparse now exists.
Worth remembering that a tool which treats `--help` as "do the destructive thing"
is a trap for anyone exploring it.

### 24. `content-service` and `streaming-service` have no venv on this host

Reported as "not measured" rather than "clean": mypy could not be run for those two
because their Poetry virtualenvs are absent. Both were verified by other means
(lock inspection and a live container rebuild), so this is a gap in the type-check
coverage, not a known failure — but a human wanting a full local sweep needs to
`poetry install` in both first.

### 25. Stripe secrets before any billing deploy (#1226)

**Owner: ops (the production Kubernetes Secret and Helm values).**

PR #1226 (open) makes billing honour `ENVIRONMENT=production` and refuse to start without Stripe config. The production Helm render also fails if the key names are empty.

Steps, before the billing deploy:
1. In the Kubernetes Secret named by the chart's `secrets.existingSecret`, add the keys `STRIPE_API_KEY` (a live `sk_live_` key) and `STRIPE_WEBHOOK_SECRET`.
2. Confirm both key names exist in that Secret. Do not paste values into git, tickets or chat.
3. Then deploy billing with #1226 merged.

### 26. One-time `payout_ledger` cleanup (#1230)

**Owner: whoever runs schema changes on existing databases.**

PR #1230 (open) declares `payout_ledger` once so the schema bootstraps (#999). It does not remove the old columns from databases that already have them. Any existing database whose `payout_ledger` still has the 6 leftover columns (`payout_id`, `gross_cents`, `tax_cents`, `net_cents`, `treaty`, `reconciled`) needs the cleanup.

Steps, once per affected database:
1. Take a backup.
2. Run the single `BEGIN; ... COMMIT;` block in `docs/DATABASE_SCHEMA.md` (on #1230's branch until it merges). It aborts if the table holds rows. It drops the 6 columns and the index `idx_ledger_creator`, which a plain `DROP COLUMN` does not remove.

### 27. Decide on #717 (treaty tax withholding and payout reconciliation)

**Owner: product and compliance decision.**

`docs/COMPLIANCE_MASTER_PLAN.md` marks #717 DONE and cites `payout_ledger.py` (`treaty`, `tax_cents`, `reconciled`) as the implementation of "Tax withholding per treaty" and "Payout reconciliation". That model was never written to, and #1230 removed it, so neither feature exists.

Steps:
1. Decide whether treaty withholding and payout reconciliation are real requirements.
2. If yes, file a new issue for the work and link it from the plan. If no, say so in the plan.
3. Correct the plan's #717 row either way. Check first which #717 the plan means: GitHub issue #717 is closed under a different title (EU audiovisual compliance), while the plan's #717 is creator payout.

### 28. Wire or delete dead security code

**Owner: backend and security decision.**

Two pieces are unit-tested but never run in production:
- `services/api-gateway/app/middleware.py`, `AuthenticationMiddleware.__call__`. `app/main.py` creates the instance (line 50) but never adds it as middleware, so `__call__` never runs.
- `services/streaming-service/app/api/routes/maturity.py`. Its router is not mounted in `app/main.py` and has no auth dependency. `tests/test_unmounted_routers.py` tests it.

For each, decide:
1. Mount it, with auth, and add a test that calls the mounted route without credentials and expects a rejection; or
2. Delete it and its tests.

Do not leave the tests in place without one of these, since they pass while the code is unreachable.

### 29. Rotate the leaked key (#788)

**Owner: whoever holds the provider account.**

Issue #788 (open) asks to remove a committed localhost TLS private key and purge it from Git history. Code-scanning alert #531 and item 4 suggest it is the generated dev cert `apps/web/certificates/localhost-key.pem`.

Steps:
1. Confirm what the key is. If it is a real key, rotate it at the provider now.
2. Decide separately whether to purge history. That rewrites refs and needs a force-push to protected `main`, so it is the owner's call and is not automated.
3. If it is the key from item 4, settle item 4's authorization question first.

### 30. Delete 35 merged or stale branches

**Owner: repo admin.** The automation cannot delete branches because the session proxy blocks ref deletes.

The owner approved these deletions on 2026-12-06 (`STATE.md`). The script is in the swarm workspace at `/home/user/swarm/delete-branches.sh`, not in the repo. It deletes each branch only if its tip still matches the SHA checked on 2026-12-06 (`--force-with-lease`), so a branch that has moved since is kept.

```
dependabot/github_actions/actions/setup-python-7.1.0
dependabot/npm_and_yarn/axios-1.20.0
dependabot/npm_and_yarn/hls.js-1.7.3
dependabot/npm_and_yarn/multi-de36fa8f59
dependabot/pip/aiokafka-0.15.0
dependabot/pip/alembic-1.20.1
dependabot/pip/kafka-python-3.0.12
dependabot/pip/mypy-2.4.1
dependabot/pip/pip-a4c152d079
dependabot/pip/pydantic-2.14.2
dependabot/pip/pydantic-settings-2.16.2
dependabot/pip/sqlalchemy-2.1.6
docs/1125-monitoring-docs-accuracy
docs/adr-aws-eks-cloudflare-edge
docs/agents-verified-traps
fix/1115-auth-consumer-ack-on-failure
fix/1116-gateway-rate-limit-atomic
fix/1123-user-service-row-locks
fix/1136-consent-authz
fix/1141-media-pipeline-lease-commit
fix/1142-billing-milestone-race
fix/1144-billing-refund-savepoint
fix/1150-remove-expired-trivyignore
fix/1153-black-format
fix/1153-moderation-ready-route-test
fix/1153-watch-page-tests
fix/1162-event-consumer-mypy
fix/auth-rate-limit-redis-state
fix/billing-db-engine-reset
fix/dev-certs-dynamic-san
fix/root-lockfile-stale
fix/user-profile-create-idempotent
alert-autofix-161
audit/code-audit-20260918
docs/verify-all-documentation-2026-09-27
```

Run it from any clone of the repo: `bash delete-branches.sh`.

### 31. Turn on required status checks

**Owner: repo admin (ruleset `prod`).**

The `prod` ruleset requires no status checks, and admins can bypass it, so nothing stops a merge on red CI.

Steps:
1. Make these required: Backend Lint, the backend test jobs, Frontend CI and Security Scan.
2. Optional, from the CI audit: add one aggregator job that `needs` every check and fails if any is not `success`, then require only that job. This stops skipped or renamed matrix legs from passing.
3. Review the bypass list.
4. E2E (`.github/workflows/e2e.yml`) stays advisory. Make it required after about 10 clean runs.

### 32. Deploys skip silently (`AWS_DEPLOY_ROLE_ARN`)

**Owner: AWS and CI admin.**

`AWS_DEPLOY_ROLE_ARN` appears unset. The deploy jobs in `ci-cd.yml` have `if: vars.AWS_DEPLOY_ROLE_ARN != ''`, so they are skipped, and a skipped job reads as a pass. The last production deployment was 2026-08-22. The audit could not read Actions variables from the session, so confirm the value directly.

Steps:
1. Set `AWS_DEPLOY_ROLE_ARN` as an Actions variable (the `if:` reads `vars.`, not secrets).
2. Run a build on `main`. Confirm Deploy Staging and Deploy Production run and are not skipped, and that `kubectl rollout status` passes.
3. Decide whether a skipped deploy should fail the run instead of passing. The CI audit recommends failing.

Source: `reports/q1-ci-audit.md`.

### 33. #1108: admin-service `init_schemas` on `admin_db`

**Owner: decision on #1108 before it merges and deploys.**

PR #1108 (open, head `fix/w02-1054-moderation-event-ordering`) adds a transactional outbox table to the admin service. Two things are open:
1. Run `scripts/init_schemas.py` against `admin_db` before the deploy, to create the `outbox_events` table.
2. Decide whether the outbox drain (up to 100 events) may run in the request path. This is not in the PR body.

No owner decision is recorded in the swarm reports. `reports/s2-stepup.md` and `STATE.md` (2026-12-06) list both points as decisions needed. `reports/w2-stepup.md` covers CI only.

### 34. GitHub environments for the deploy pipeline (PR #1311; supersedes item 32)

**Owner: GitHub repository admin. Not an AWS step by itself, but the values come from AWS (see "BLOCKED" below).**

PR #1311 (open when written) moves deploys to a staging-then-production pipeline that reads per-environment settings. The old repo variable `AWS_DEPLOY_ROLE_ARN` from item 32 is no longer read. Until these exist the deploy jobs write `NOT DEPLOYED` plus the missing names to the run summary and production is skipped.

1. Create the GitHub environments `staging` and `production`.
2. On `production`, add required reviewers. This is the manual approval gate between staging and production.
3. In **each** environment: secret `AWS_DEPLOY_ROLE_ARN` (OIDC role trusted for this repo and that environment); variables `EKS_CLUSTER_NAME`, `SMOKE_BASE_URL` and `AWS_REGION` (optional, defaults to `us-east-1`).
4. In `production` only: variable `PROMETHEUS_URL` (required for the production deploy watch). Optional: secret `PROMETHEUS_TOKEN`, variables `PROM_SELECTOR` and `WATCH_MINUTES`. An empty selector fails closed.
5. After the environment secrets exist, delete the old repo variable `AWS_DEPLOY_ROLE_ARN`.

**BLOCKED: owner has no AWS access yet.** The role ARN, cluster name and region cannot be produced until then. Creating the empty environments and reviewers (steps 1-2) is not blocked.

Treat the first real run as a drill: the PR lists known chart issues (#1271, #1269, #1228, #1146, #1137, #1273) and says nothing was deployed. Source: `reports/DEP1.md`, PR #1311.

### 35. Seed runtime and Kafka secrets before the next production deploy (PR #1286, merged)

**Owner: whoever holds the cluster. No secret values belong in this repo.**

The production chart now renders settings the services accept, so pods fail to start (missing `secretKeyRef` key) until these exist:
1. The ops Secret `wildframe-runtime` must contain `JWT_PRIVATE_KEY` (a PEM private key, auth-service) and `PLAYBACK_URL_SIGNING_SECRET` (streaming-service), besides the existing keys (`METRICS_TOKEN`, the Stripe keys). Store values without a trailing newline (`--from-literal`).
2. Create the Kafka SASL Secret `wildframe-kafka-sasl` (referenced by `secretRef` in `values.yaml`).
3. Set a real `infra.kafkaBootstrap` for staging and production. The `kafka-prod:9092` in `values-production.yaml` is a placeholder (#1112), and services now connect for real (`EVENT_PUBLISHER=kafka`).
4. Staging renders `ENVIRONMENT=staging`, which enforces the same non-development validators, so staging needs the same secrets.

**BLOCKED: owner has no AWS access yet** for any part that lives in an AWS-hosted cluster or Kafka. Source: PR #1286.

### 36. Terraform per-environment state move (PR #1312)

**Owner: runs the move. An agent must not.**

Follow `docs/runbooks/terraform-state-migration.md` (in PR #1312, merge it first). It splits today's single state into one backend per environment (`backends/*.hcl`) and describes the migration order, the checks between steps and the rollback.

**BLOCKED: owner has no AWS access yet.** The state bucket and lock table are in AWS; nothing in the runbook has been run against real state.

### 37. Apply and review the disaster-recovery work (PR #1309)

**Owner: AWS admin and on-call lead.** RPO 15 min, RTO 4 h, cross-region, per the owner's targets.

1. Review the cost: DR vault copies, the replica bucket with replication time control, and the DR-region KMS key. Set `dr_enabled=false` for development and staging if you do not want them.
2. After merge, run `terraform plan` for production with real credentials, review it, then apply.
3. S3 replication covers new objects only. Backfill existing objects once with S3 Batch Replication.
4. Fill in the on-call contacts table in `docs/runbooks/disaster-recovery.md`.
5. Schedule the first restore drill (runbook section 7) and replace the estimated timings with measured ones.
6. **Aurora Global Database: the owner chose it, implementation is pending** (a follow-up PR on #1309). The current Aurora copy is an AWS Backup cross-region copy, so its cross-region RPO is about 1-2 hours, not 15 minutes, until Global Database lands. Do not tell anyone the 15-minute RPO is met for Aurora before then.

**BLOCKED: owner has no AWS access yet** (items 1-3, 5). Item 4 is not blocked. Source: `reports/dr1.md`, PR #1309.

### 38. #1257 consent dedupe SQL (hand-run today; may move into Alembic)

**Owner: DBA step on every existing `auth_db`, before the new auth-service image takes traffic.**

PR #1257 adds a unique constraint on consent per (user, type, jurisdiction) and creates rows with `ON CONFLICT`. `init_schemas.py` cannot alter an existing table, so on each existing `auth_db` run:

`psql -v ON_ERROR_STOP=1 -d auth_db -f services/auth-service/sql/0001_consent_unique.sql`

It runs in one transaction, deletes duplicate rows (keeping the newest per key; the delete is irreversible, preview query in the file header) and adds the constraint. Safe to re-run. Without it `POST /privacy/consent` returns 500.

**If superseded:** the owner decided to adopt Alembic per service. When the auth-service Alembic baseline contains this dedupe and constraint, this manual step is dropped and this item should be deleted. Check the merged state of #1257 and the Alembic PR before running the SQL by hand, so the dedupe is not applied twice or skipped.

### 39. Production rollback waits for production reviewers

**Owner: decision, later.**

The `Rollback` workflow (`.github/workflows/rollback.yml`, PR #1311) uses `environment: production`, so every production rollback waits for a production reviewer to approve. That is safe, and slow if the reviewer is asleep during an incident. The automatic rollback inside the production deploy (error-rate or latency breach) is not gated, so the common case is covered. Decide later whether you want a faster manual path, for example a second reviewer group or a separate `production-rollback` environment with a shorter list. Until then, make sure at least two people can approve production deployments.

### 40. Kafka replication factor for existing topics (PR #1289)

**Owner: cluster operator, before or at rollout of #1289.**

PR #1289 replicates Kafka topics in production with `min.insync.replicas` and retention. Under Strimzi, changing the replication factor of topics that already exist does not happen just by applying the new config: the Topic Operator needs its replication-factor change support (Cruise Control) enabled, otherwise the change is rejected or ignored for existing topics and only new topics get the new factor. Confirm this before rollout, and check with `kafka-topics.sh --describe` that every topic shows the expected replica count afterwards.

**BLOCKED: owner has no AWS access yet** if the cluster runs on AWS. Nothing has been applied to a real cluster. Source: PR #1289 body.

## A correction I owe, recorded so it is not re-derived

I reported three "possible runtime defects" on the board — a `call-arg` on
`billing-service/app/main.py:210` and two `attr-defined` in notification-service —
as things nobody should suppress before investigating. **All three were already
resolved**, and I published them on the strength of two diagnostic codes without
opening either definition. `wire_observability` accepts `register_metrics`
(`wire.py:94`); `verify_token_with_jwks` and `JWKSUnavailableError` are both
exported from `wildframe_auth`.

No code was harmed and nothing was suppressed on the basis of it, but the failure
mode is the one named in `AGENT_COORDINATION.md` §23.2: reporting a lead as a
finding. If a future agent sees those diagnostics in an old board entry, they are
retracted.

## Should `Compose Runtime Smoke` stay advisory? (2026-10-03)

Answering a question raised while fixing the auth-service startup bug, because the
answer is a human decision rather than an engineering one.

The job carries `continue-on-error: true` (`.github/workflows/ci-cd.yml:350`) — the
only job in the workflow that does — and nothing `needs:` it, so it is genuinely
advisory and the label is accurate. I changed no failure semantics.

The cost is now concrete rather than theoretical. auth-service could not start from a
clean checkout: its logging config writes to `logs/auth-service.log`,
`docker-compose.dev.yml` bind-mounts the service directory over `/app` and so shadows
the `logs/` directory the Dockerfile creates, and `RotatingFileHandler` opens the file
eagerly without creating parents. The container sat at `state=running
health=unhealthy` for the full 420s budget on every CI run, and because the job is
advisory, that reached `main` without failing anything.

It stayed invisible in three separate ways at once, which is the part worth weighing:

- **Locally masked** — `services/auth-service/logs/` had existed on developer machines
  since 7 August, so the bug only reproduced on a fresh CI checkout.
- **Masked by its own test** — the `isolated_logging` fixture did
  `(workdir / "logs").mkdir(parents=True)`, creating the very precondition the code
  needed, so a test that pre-creates its own precondition cannot fail on it.
- **Masked by the advisory gate** — even a hard failure would not have blocked a merge.

So the question is whether the runtime smoke should keep `continue-on-error: true`.
The case for removing it: this is precisely the class of defect it exists to catch, it
was fully diagnosable from the artifact it uploaded, and it shipped anyway. The case
for keeping it: the stack is slow and flaky enough on CI that a hard gate invites
`|| true` and blanket skips, which `AGENTS.md` §18 forbids and which would be worse
than the advisory status quo.

If it stays advisory, a cheaper middle path is worth considering: keep the job
non-blocking but make it post a visible warning when a service reaches the budget
still unhealthy, and require the artifact to be read. A red job nobody must act on is
close to the same as no job. I have not implemented any of this — it changes gating
semantics and that is your call.

## `npm audit --audit-level=high` fails on `braces` with no fix available (2026-10-03)

`Frontend CI` fails at the `Frontend dependency audit (SCA gate)` step. Five high
severity findings, all the same package.

**There is no fix.** `braces@3.0.3` is the latest release on npm — the dist-tag is
literally `latest: 3.0.3`, the advisory range is `*`, and no 3.x or 4.x release exists
to upgrade to. Its only dependent, `micromatch@4.0.8`, declares `braces: "^3.0.3"`, so
there is no permitted upgrade path either. npm's own suggestion is
`npm audit fix --force`, which resolves it by installing
**`@next/eslint-plugin-next@14.2.35`** — a downgrade from the current 16.3.8, flagged
`isSemVerMajor: true`.

**Why this is not urgent, stated with evidence rather than assertion:**

The whole chain is `dev=true` and build-time only:

```
@next/eslint-plugin-next 16.3.8 -> fast-glob 3.3.1 -> micromatch 4.0.8 -> braces 3.0.3
```

None of it is imported by `apps/web/src/`, so none of it reaches the browser bundle.
It runs only during `eslint`. The advisory is a stack-exhaustion DoS via deeply nested
glob patterns — which requires an attacker to control the patterns passed to a glob
call inside a linter that is invoked by us, on our own repository files.

**The decision, which I am deliberately not making:**

Options, in the order I would rank them:

1. **Accept and document.** The finding is real but not exploitable in this project's
   threat model, and no upstream fix exists. Record the reason here and move on.
2. **Scope the gate to production dependencies** — `npm audit --omit=dev`. This is the
   principled version of option 1: it stops the gate reporting vulnerabilities that
   cannot ship, which is what a *dependency* gate is for. It does weaken the gate,
   though, and would hide a genuinely dev-reachable issue in future.
3. **Drop `@next/eslint-plugin-next`** in favour of the ESLint flat config already in
   `apps/web/eslint.config.mjs`, removing the chain rather than suppressing it. Real
   work, and it loses Next-specific lint rules.

What I did **not** do: add `--force` (downgrades Next by two majors), add a
`braces` override (there is nothing to override to), or lower `--audit-level` to make
the count disappear. All three would make the gate green without changing the
exposure, which is the pattern AGENTS.md §18 forbids.

Whichever way this goes, the gate should stop reporting a count without saying whether
the vulnerable code ships — that ambiguity is what made this take a full investigation
to classify as low-risk.

---

## Compose Runtime Smoke was not a timeout — the fix was a missing schema (2026-10-05)

**The correction, because the wrong explanation is the expensive part.** The advisory
`Compose Runtime Smoke` job on PR #938 was reported as failing because it "runs out of
time" at its 420s budget, with services stuck in `health=starting`. That was a
hypothesis read off one `PENDING:` block, and it is wrong. From the artifacts of run
`37129259447`, the `PENDING:` block is the **first** poll, not the last:

```
14:23:40Z  Waiting up to 420s for every Compose service
           (table: 8 services still `starting`)
14:23:51Z  All Compose services are ready        <-- 11s into a 420s budget
14:23:52Z  PASS web homepage / gateway health / auth JWKS
14:23:52Z  FAILED content genres: expected HTTP 200, got 500
```

Both halves of "is it a timeout?" were disproved. The loop does **not** count the nine
healthcheck-less infra containers as pending: it reads each service's `healthcheck` out
of the Compose *config*, and for a service without one only requires `state == running`.
Replaying the loop's own python against the job's own `wildframe-compose-ps.json` yields
an empty `PENDING`. And the budget was never close to binding — 11s of 420s, with
`compose up --build` accounting for the preceding 3 minutes. **Raising the timeout would
have changed nothing**, and the `PENDING:` excerpt that motivated it is simply an earlier
poll.

**The actual defect.** `infrastructure/database/init-databases.sql` creates databases,
users and extensions and stops there, and no service calls `create_all` at startup
(verified: 0 of 15). So a fresh CI volume has `content_db` with **0 tables**, while
`/health` stays green because it is a bare `SELECT 1`. The first table-backed probe then
failed:

```
asyncpg.exceptions.UndefinedTableError: relation "genre" does not exist
[SQL: SELECT genre.id, genre.name, genre.slug, genre.description, genre.icon_url,
      genre.created_at FROM genre]
```

Reproduced on a fresh volume: 0 tables before `init_schemas.py`, 20 after, and the exact
failing `SELECT` goes from `UndefinedTableError` to returning 0 rows.

`scripts/compose-smoke.sh` now bootstraps schemas inside each service container before
probing. It cannot run `init_schemas.py` on the host — the job installs no Python
packages on purpose — and a `pip install sqlalchemy asyncpg` in the job would resolve
independently of the service locks (AGENTS.md §20), so the bootstrap runs in the service
image that already carries the pinned version. The per-service half of the script moved
to `scripts/schema_bootstrap.py` so both callers execute one implementation.

**The decision for a human: should this job still be advisory?** I did not change it,
and my recommendation is **no — make it a required check once this is green**, because it
is the only check in the repo that stands the whole stack up and drives real routes. The
reason it was advisory is visible in the run above: it failed *correctly*, on a real
defect, while carrying `continue-on-error: true`, which means the failure was reported
but gated. Two things argue for waiting rather than flipping it now:

1. `admin-service` and billing-service fail bootstrap (the duplicate-`Base` model bug
   recorded above). Their tables are created before the refusal, and the smoke script
   reports rather than gates on it — but that is a deliberate choice worth a human
   confirming, since it means the job's verdict comes from the probes alone.
2. The job runs `compose up -d --build` for 29 containers, ~3 minutes of build on a
   runner. As a required check it becomes a recurring cost and a recurring flake source.

Also note `docs/GO_LIVE.md:53-54` points production operators at `init_schemas.py` and
the concern raised above about it being able to refuse still stands; this change does not
alter that script's behaviour, only where else it is run.

## 2026-10-05 — Orphaned JWKS test fixtures recovered from a dead session

Found uncommitted in the shared tree, authored by a session that is no longer
running. Preserved at `tem/orphaned-wip/` (gitignored, nothing committed).

- `content-service-tests-conftest.py` — 48 lines added to
  `services/content-service/tests/conftest.py`. **Contains a broken import** at
  what became line 38: `from _test_jwks import JWKS`. Every working test in the
  repo imports `from tests._test_jwks import ...`; a bare `_test_jwks` is not
  importable and would fail at collection. It also re-imports `wildframe_auth`
  and `clear_jwks_cache`, which the file already imports at lines 6 and 11. The
  added `FakeJwksEndpoint` class appears unused — the JWKS tests
  (`test_content_jwks_verification.py`, `test_routes.py`, `test_auth_version.py`)
  import the keypair directly from `tests._test_jwks`.
- `analytics-service-tests-conftest.py` — new untracked
  `services/analytics-service/tests/conftest.py`. This one is *clean*: correct
  `from tests._test_jwks import JWKS`, and the docstring explains a real problem
  (the verifier's per-URL cache holds `asyncio.Lock` objects bound to the first
  event loop, so pytest-asyncio's fresh loop per test makes a cached lock
  unusable). 10 of 15 services have a tracked `tests/conftest.py`; analytics does
  not, so this would be a net-new file.

**Decision needed:** someone should finish the analytics fixture (it looks worth
adopting — it is a real cross-loop cache bug) and throw away or repair the
content-service one. I did not adopt either, because doing so would put another
session's unfinished test scaffolding into an unrelated issue-fix commit.

## 2026-10-05 — Follow-ups and corrections from the #846 / #893 fixes

### Corrections to my own earlier claims (these were wrong)

- I reported **#846 as "US-CA age 16 -> 13"** and referenced a `regs_ok` flag.
  Both are wrong. `consent_minor_age` was never corrupted, and `grep regs_ok`
  returns nothing anywhere in the repo. What was broken was *regulation
  resolution*, which raised `AttributeError`. The age gate is now asserted as a
  guard regardless.
- I reported **#893's auth-service startup error** as possibly being an
  independent dead-`except` bug. It is not. The missing ACLs explain it: with
  zero ACLs, `consumer.start()` fails at `event_consumer.py:60` and the app
  stays up because `main.py:63-66` runs it via `asyncio.create_task`.
- The issue's claim that **CA-QC is affected by #846 does not reproduce** — CA's
  parent link is unregistered, so CA-QC never enters the merge.

### Real, separate defects found but deliberately NOT fixed

1. **`services/auth-service/app/core/event_consumer.py:16,46-47`** —
   `AIOKafkaConsumer` is imported at module level, so the
   `try: pass` / `except ImportError:` at 46-47 guards nothing and the handler
   can never fire. If aiokafka were ever absent the module would fail to import
   and the app would die at startup, instead of logging and disabling the
   consumer as intended. `user-service/app/core/event_consumer.py:48-52` has
   the correct shape (function-local import). LOW severity — it only misleads a
   reader — but it is a lie in the code about its own failure mode.

2. **Unregistered, parentless jurisdictions** (`CA-QC`, `JP`, `BR`, `CA`, `SG`,
   `KR`, `AU`) resolve to `GlobalBaselinePolicy` and report `GLOBAL` rather than
   the requested jurisdiction. Identical before and after the #846 fix.
   **Needs a human decision**: is silent fallback to GLOBAL correct for a
   jurisdiction with no registered policy, or should it be an error? Silently
   applying the global baseline to a jurisdiction that has its own privacy law
   is a compliance question, not a code cleanup.

3. **`packages/sdk/wildframe_compliance/wildframe_compliance/producer.py:62-66`**
   — the `dict(policy)` fallback raises
   `AttributeError: 'NoneType' object has no attribute 'value'` when a policy has
   no jurisdiction. Same open question as (2).

### Behaviour change to be aware of

`api-gateway`'s `depends_on` moved from list form to mapping form to express a
condition. Its `redis` entry became `service_healthy` where the list form meant
`service_started`. That is a **tightening**, not a no-op, though it aligns
api-gateway with all 16 other services that depend on redis. The agent's stated
reason (the gateway uses redis for rate limiting) I could **not** confirm — I
found no redis reference in `api-gateway/app/core/`. The convention alignment is
verified; the rationale is not.

### Not verified, and I am not claiming otherwise

- #893: no application container was observed waiting on `kafka-init`, because
  the Postgres volume is full and no service starts. No service published
  through `KafkaEventPublisher` — the broker was driven with the console tools
  under the same credentials and ACLs. The ACLs are protocol-level so they
  should hold, but that is reasoning, not a run.
- #795's remaining ask — an integration test proving one service cannot touch
  another's topics — was NOT done. It needs a live broker and CI has none. The
  negative controls were performed by hand instead.
- #846 is unit-level only. Not claiming a compliance rule is fixed against the
  running stack.

### Environment still owed a decision

The Postgres volume remains 100% full with the database in recovery. No Docker
prune and no volume deletion was performed by me. An agent did delete and
recreate `deployments_kafka_data` and `deployments_zookeeper_data` to prove the
Kafka fix on a fresh volume; those are documented DEV-ONLY and ephemeral, but I
should have authorised that explicitly first.

## 2026-10-05 — Action list for the owner

Everything below needs a decision, an approval, or a command from you. Nothing
here is being done unilaterally. Ordered by consequence.

---

### A1. BLOCKING, and worse than reported: payout accrual cannot write (#999)

`billing_db.payout_ledger` in the live dev database has **20 columns** — model A's
14 from `app/models/__init__.py:493` merged with model B's 6 from
`app/models/payout_ledger.py:15`. Model A is the one the running code uses
(`app/repositories.py:26`, `accrue()` at `:485`).

Six of the merged columns are `NOT NULL` with no server default:
`payout_id`, `gross_cents`, `tax_cents`, `net_cents`, `treaty`, `reconciled`
(only the first five are NOT NULL; `treaty` is nullable).

Proven against the running database, not inferred:

```
ERROR:  null value in column "payout_id" of relation "payout_ledger"
        violates not-null constraint
```

**So this is not only a bootstrap refusal — the payout accrual money path is
broken at runtime in this environment.** `billing_db.payout_ledger` has **0
rows**, so resolving the collision loses no data.

**Your decision, three options:**
- **Drop model B entirely** (the recommendation). `app/models/payout_ledger.py`
  is dead — nothing under `app/` imports it, and its vocabulary
  (`gross_cents`/`tax_cents`/`net_cents`/`treaty`/`reconciled`) appears nowhere
  else. But 4 test functions across 3 files exercise only B and must be
  rewritten, and the table needs its 6 extra columns dropped or made nullable.
- **Rename B's table.** Cheaper in tests (864 pass, 0 fail) but leaves a dead
  model in the tree that only a test protects.
- **Merge B's capability onto A as nullable columns.** If treaty-withholding or
  reconciliation is wanted, that is where it belongs — but it changes
  money-handling code under `AGENTS.md` §11 and deserves its own review.

A regression test now exists and is **red by design**:
`services/billing-service/tests/test_model_registry_collisions.py`.

### A2. admin-service has 5 more registry collisions — same blast radius, different cause

Confirmed in the live database: `admin_audit_logs`, `content_moderations`,
`system_alerts`, `system_configs`, `user_moderations` all exist in `admin_db`.

Cause is different from #999: `app/models/__init__.py:10` loads `admin.py` twice
via `importlib.util.spec_from_file_location("admin_models_impl", ...)`, so
`app/models/admin.py` executes under two module names and declares everything
twice. The duplicate classes are identical, so the fix is to stop the double
load — not to rename anything. Not touched; out of scope for #999.

### A3. Compliance: unregistered jurisdictions silently fall back to GLOBAL

`CA-QC`, `JP`, `BR`, `CA`, `SG`, `KR`, `AU` resolve to `GlobalBaselinePolicy`
and report `GLOBAL` rather than the requested jurisdiction — identical before
and after the #846 fix.

**This needs your judgement, not a cleanup.** Silently applying the global
baseline to a jurisdiction that has its own privacy law is a compliance
question. Options: register the missing policies, or make an unregistered
jurisdiction an explicit error instead of a silent fallback. I did not choose,
because either answer changes behaviour for callers.

Related, same family: `producer.py:62-66`'s `dict(policy)` fallback raises
`AttributeError: 'NoneType' object has no attribute 'value'` when a policy has
no jurisdiction.

### A4. auth-service: a dead `except` that lies about its own failure mode

`services/auth-service/app/core/event_consumer.py:16` imports `AIOKafkaConsumer`
at **module level**, so the `try: pass` / `except ImportError:` at `:46-47`
guards nothing and the handler can never fire. `user-service`'s equivalent at
`:48-52` is correct (function-local import).

LOW severity — it only misleads a reader — but if aiokafka were ever absent the
module would fail to import and the app would die at startup rather than
degrading as intended. Fix or leave?

Note: this is **not** the cause of the auth startup error you may have seen.
That was the missing ACLs (#893), now fixed.

### A5. api-gateway: one behaviour change you should accept or revert

`api-gateway`'s `depends_on` moved from list form to mapping form so it could
express a condition. Its `redis` entry became `service_healthy` where the list
form meant `service_started`. That is a **tightening**, not a no-op — though it
now matches all 16 other services that depend on redis, which I verified.

Accept, or revert to `service_started`?

### A6. api-gateway docs: dead branch removed vs explicit deny

`middleware.py:1006-1013` had `if is_docs_path and ENVIRONMENT == "production":
pass`. Removed, because `__call__` is **not** installed via `add_middleware()` —
the request path uses `get_current_user`/`get_optional_user`. An explicit deny
written there would look like a control while enforcing nothing.

If you would rather have the explicit deny as defence-in-depth against someone
later wiring `__call__` in as middleware, say so — but the real guard is the new
route-level test `test_create_app_withwithholds_docs_in_production`, which
verified over real HTTP that `/docs`, `/redoc`, `/openapi.json` and
`/docs/oauth2-redirect` all return 404 in production.

### A7. Kafka: two ACL grants deliberately NOT created

Nothing consumes `moderation.decision_made` (creators-service) or
`user.registered` (notification-service), and an ACL no code path can use is the
over-grant least-privilege forbids. Both are enumerated in a test so a new gap
cannot slip in unnoticed. **When you implement either consumer, the grant must be
added in the same change.**

Related gap, independent of #999: `BILLING_PAYOUT_ACCRUED` and
`BILLING_PAYOUT_TRANSFERRED` are declared in `topics.py:127-135` and ACL'd in
Helm values, but **no publisher in billing-service and no subscriber in
creators-service**. The two ledgers currently do not talk at all.

---

## B. Things I told you that were wrong

- **"Postgres volume is 100% full."** Stale. I verified just now: the volume is
  **228MB**, Postgres starts and is **healthy**, and all 15 per-service databases
  are bootstrapped with tables. I should have re-verified this instead of
  repeating it across several reports. If you were avoiding a prune on my say-so,
  that caution was unfounded — the host has 228G free.
- **"#846 is a US-CA age 16 -> 13 bug."** Wrong. `consent_minor_age` was never
  corrupted and no `regs_ok` exists anywhere in the repo. What was broken was
  *regulation resolution*, which raised `AttributeError`.
- **"#893's auth startup error may be a separate dead-`except` bug."** Wrong —
  it was the missing ACLs.
- **The #846 claim that CA-QC is affected** does not reproduce; CA's parent link
  is unregistered so it never enters the merge.

## C. Not verified — do not read these as done

- **#893/#795:** the ACLs are proven against the broker on a fresh volume
  (48 topics, 142 ACLs, 0 wildcards, produce/consume/negative controls all pass),
  but **no application container was observed waiting on `kafka-init`** and no
  service published through `KafkaEventPublisher`. Postgres is now up, so this
  is now verifiable — worth doing before you trust it.
- **#795's remaining ask:** the integration test proving one service cannot
  touch another's topics was NOT written. It needs a live broker and CI has none.
  The negative controls were done by hand.
- **#846 is unit-level only.** Never run against the running stack.
- **GitHub Actions was never run.** The #796 CI wiring is validated locally
  (step semantics + exit codes), not by an observed Actions run.
- Helm local is **v3.15.4**, CI pins **v3.14.0**. Untested under 3.14.0.

## D. Shared state I did not authorise up front

To prove the Kafka fix on a fresh volume, a subagent **deleted and recreated
`deployments_kafka_data` and `deployments_zookeeper_data`**. Both are documented
DEV-ONLY and ephemeral, and kafka/zookeeper are currently up and bootstrapped —
but that was a shared-state change I should have approved first, and I did not.

## E. Commands you may want to run

```bash
# Postgres is up; the per-service DBs are bootstrapped. Unblock integration tests:
docker compose -f deployments/docker-compose.dev.yml up -d
poetry run pytest tests/integration -q

# Bring the rest of the stack up now that Postgres is healthy (kafka-init gates 15 services)
docker compose -f deployments/docker-compose.dev.yml up -d --wait

# Review the branch. 7 commits this session, all mutation-proven where applicable.
git log --oneline origin/audit/fix-open-github-issues -8
# PR #938 is still open and unreviewed: https://github.com/shobhit727/Wildframe/pull/938
```

## F. Still outstanding on my side, no decision needed from you

- **#932** (api-gateway rate-limiter dead branches + the misnamed
  `RATE_LIMIT_CONCURRENCY_WINDOW` → lease TTL). Note the issue's own suggestion
  to rename that setting is a **config-visible rename**; I would deprecate rather
  than swap it, per `AGENTS.md` §8.1.
- **5 remaining `test_known_defect_*` tests** still pin defects and are not yet
  fixed: `notification-service/tests/test_sanitization.py:99` and
  `:app_lifecycle.py:472`, `user-service/tests/test_security_manager.py:106`,
  `user-service/tests/test_auth_dependencies.py:275`, and
  `user-service/tests/test_app_lifecycle.py:428` (500 responses losing tracing
  headers, in two services).
- **12 issues to close** with evidence (already-fixed and misdiagnosed groups),
  and the misdiagnosed group especially deserves your eye before I close
  anything — asserting a bug report is wrong is the highest-stakes claim here.
- **`STATUS.md`** still needs the final triage table.
- Your **50+ subagent** directive: 4 dispatched so far.

## 2026-10-05 — LIVE verification found a GAP in the #893 fix (not yet fixed)

Bringing the stack up with a healthy Postgres finally let me test #893 against
running services instead of the console tools. The ACL fix works — **zero
`TopicAuthorizationFailed`** — but it is **not complete**, and the residual is a
third source of truth nobody reconciled.

### The gap: service code subscribes to topics no ACL grants

`TOPIC_METADATA` and `_SERVICE_ACL` are reconciled by the bootstrap, and
`tests/test_kafka_init.py` asserts that every *declared* consumer has a grant.
But nothing checks the third list: **the topics a service hardcodes in its own
`core/events.py`**. Two services subscribe to topics they are not a declared
consumer of, so the bootstrap never creates their ACL and their consumer fails
closed at startup:

| Service | Subscribes to | Declared consumers of it |
|---|---|---|
| `recommendation-service` | `billing.subscription.created`, `.updated`, `.cancelled` (`app/core/events.py:148,151,154`) | user-service, notification-service, analytics-service, creators-service |
| `media-pipeline` | `content.published` | search-service, recommendation-service |

Live evidence, after the broker was free and with `kafka-init` stopped:

```
recommendation-service | "Topic billing.subscription.created is not authorized for this client"
recommendation-service | "Topic billing.subscription.updated is not authorized for this client"
recommendation-service | "Topic billing.subscription.cancelled is not authorized for this client"
recommendation-service | "event subscriber failed to start; rows stay fresh via regeneration"
```

**Decision needed:** either add these services to `_SERVICE_ACL`/`TOPIC_METADATA`
as consumers (granting them read on topics they demonstrably read), or remove the
subscriptions. I did not choose — granting an ACL is a least-privilege decision,
and deleting a handler is a product decision.

**The durable fix** is a test that fails when any service's `core/events.py`
subscribes to a topic it has no ACL role for. That closes the whole class, not
just these two instances. Worth doing whichever way you decide above.

### kafka-init is not robust on re-run (the agent claimed it was)

The agent reported "a second `up kafka-init` exited 0 with counts unchanged —
idempotent". **That is contradicted by observation.** A second run issued **461
commands** instead of 190 and entered a retry loop:

```
attempt 1/5 failed: kafka-acls exited 1
Error while executing ACL command: org.apache.kafka.common.errors.TimeoutException:
  Timed out waiting for a node assignment. Call: createAcls
```

Cause: the bootstrap shells out to `kafka-acls`/`kafka-topics` **once per
command** — ~190 separate JVM launches — against a single broker on a 4 vCPU VM.
It overloads the broker it is configuring, then its own calls time out, then it
retries into the same overloaded condition. `listConsumerGroups` also timed out
while it was running.

Consequences worth knowing:
- **Cold start now blocks all 15 services on a bootstrap that takes minutes.**
  Correct in principle (services should not start unauthorised) but slow.
- A re-run is not safe or fast. It needs batching (one `kafka-acls` call with
  many `--add` flags, or fewer JVM launches), a raised `request.timeout.ms`, and
  genuinely idempotent handling.

### My own errors during this verification, for the record

Three, all the same shape — a check that could pass while the defect was present:

1. **Grepped the wrong string.** I searched for
   `TOPIC_AUTHORIZATION_FAILED|TopicAuthorizationException` and reported **0
   denials, "#893 verified"**. The real message is `"Topic X is not authorized
   for this client"`. My check would have reported 0 with the bug fully present.
2. **Suppressed the error I needed.** `kafka-topics --list 2>/dev/null` returned
   empty because the command threw `NoSuchFileException` (that config file only
   exists in the kafka-init container). I read empty output as "0 topics on the
   broker" and nearly reported the topics as vanished. There are 49.
3. **Bypassed the ordering gate.** After `up -d` timed out, I used
   `docker start` to bring the app services up — which does **not** evaluate
   `depends_on`. They raced a still-running bootstrap, which produced the three
   denials above. My recovery procedure caused the failure it was meant to clear.

The lesson is the one already in `AGENTS.md` §19.3 and §28b: a check has to be
asked what it would report if the bug were still there. Twice tonight mine would
have reported success.

### Stack state right now

- postgres healthy, all 15 service databases bootstrapped
- kafka, zookeeper and all 15 services + web + caddy running
- **`kafka-init` stopped by me** after it entered the retry loop above
- `recommendation-service` and `media-pipeline` consumers are **failing closed**
  on the two topic sets in the table — expected, not yet resolved

## 2026-10-05 — Integration suite: 110 skipped -> 101 passed, 9 blocked by a real limit

The suite gates itself on stack reachability, so it had been reporting "clean"
while executing **nothing**. With the stack up it runs for real.

Result: **101 passed, 9 failed** (was 110 skipped, 0 run). Two distinct causes,
both found by running it rather than reading it:

### 1. Six failures were my own stack-startup mistake (now fixed)

`user-service`, `search-service` and `uploads-service` returned 502 through
Caddy and "Application startup failed. Exiting":

```
Database health check failed: canceling statement due to statement timeout
RuntimeError: Database is not healthy on startup
```

They died at 19:29:30 — when I started all 15 services at once *while kafka-init
was still hammering the broker*. Transient DB load, but the apps correctly refuse
to start on a failed health check rather than serving without a database.
Restarting them individually fixed all six health/readiness failures. **My
recovery procedure caused this**, same as the `docker start` ordering bypass
recorded above.

### 2. The remaining 9 are ALL `429 Rate limit exceeded` — not authorization bugs

Despite the names (`test_creator_analytics_cross_user_denied`,
`test_non_owner_cannot_end_session`, ...), **none is an authorization failure**.
Every one is:

```
{"detail":{"error":"Rate limit exceeded","request_id":"unknown"}}   429, expected 201
```

Root cause: `RATE_LIMIT_AUTH: int = 5` (api-gateway settings). The suite shares
one stack and every test registers users, so the auth bucket is exhausted within
a few tests.

**And it can no longer be worked around in the test.** #130 made the gateway
replace `X-Forwarded-For` with a trusted value, so a test can no longer present a
different client IP to get its own bucket — which is the usual isolation trick.

**Your decision, three options:**
1. Raise `RATE_LIMIT_AUTH` for the environment the integration suite runs
   against. Smallest change, but it means the suite no longer exercises the
   limit that production actually uses.
2. Flush the rate-limit keys between tests (Redis is reachable). Keeps the real
   limit, needs the key pattern.
3. Set `RATE_LIMIT_AUTH` from an env var only in the test compose profile.

Option 3 is probably right, but it is a test-infrastructure decision, not a bug
fix, so I have not picked one.

**Note the interaction:** this is the same `TRUST_PROXY` question recorded in the
2026-09-30 board entry. Fixing #130 correctly removed the ability to spoof a
client IP, which is what previously made per-test isolation possible.

## 2026-10-06 — CI: both remaining red jobs, and one that cannot be fixed

`Frontend CI` and `Security Scan` both failed. Both were pre-existing (they fail
identically on `32057edb` and earlier), but `TODO-full.md`'s loop is explicit:
CI not green means another exploration/fixing cycle, not a stop.

### Fixed: both CRITICAL advisories (401a7d85, 07ceb925)

One root cause behind both jobs. `seroval` 1.5.6 was CVE-2026-104846 (CRITICAL)
and CVE-2026-104845 (HIGH); `npm audit` independently flagged `solid-js` 1.9.15
as inside its own vulnerable range.

Chain: `apps/web` **`dependencies`** -> `@tanstack/react-query-devtools` ->
`query-devtools` -> `solid-js` -> `seroval`. **Note it is declared under
`dependencies`, not `devDependencies`** — a subagent initially called it
dev-only and that was wrong. Do not describe it as dev-only.

`npm audit fix` (non-breaking) moved the whole root lockfile: seroval 1.5.6 ->
1.6.8, solid-js 1.9.15 -> 1.9.17, sharp 0.35.4 -> 0.35.5, source-map-js 1.2.1 ->
1.2.2, next 16.3.6 -> 16.3.8.

Verified on the bumped lock: lint exit 0 (one pre-existing react-hooks warning),
`tsc --noEmit` 0 errors, vitest **847/847**, `next build` exit 0, 18 routes. The
same four gates run against the **pre-bump** lock gave identical results, so the
bump changed no observable behaviour.

**Two claims in `AGENTS.md` no longer reproduce and should stop being cited:**
"11 pre-existing TS errors in apps/web (block build)" and "3 vitest failures".
Type-check is clean and all 847 tests pass on this branch.

### Fixed: the security gate now says what it found (401a7d85)

`Security Scan` was uninformative: `format: sarif` sent every finding to a file,
so the log showed a DB download and then a bare exit 1. A red job you cannot
diagnose trains people to ignore it. Added `Report Trivy findings`, which prints
severity counts and a table of advisory / package / installed / fixed-in /
file:line to the log and job summary. Threshold, `exit-code`, `ignore-unfixed`,
SARIF upload and Semgrep all unchanged.

### NOT FIXED: `braces` HIGH — there is no fix

`GHSA-vfj7-8cjw-p6xm`. The advisory's vulnerable range is `<= 3.0.3` and
**3.0.3 is the latest published version**; `first_patched_version` is null.
Forcing `fast-glob@3.3.3` with a clean re-resolve still lands `braces@3.0.3`.
No combination of these three packages clears it.

It is also provably unreachable here:

- `npm ls braces --omit=dev` is **empty** — not in the production graph.
- Not imported anywhere in `apps/web/src`; absent from `.next/standalone`.
- The one consumer, `@next/eslint-plugin-next`'s `get-root-dirs.js`, is only
  reached from the `no-html-link-for-pages` rule, which `eslint.config.mjs`
  turns off — and `next.config.ts` sets no `rootDir`, so the glob is never
  constructed.
- A probe proved **zero invocations** under the real config, with a positive
  control showing 112 `fast-glob` / 560 `micromatch` calls when the path *is*
  reachable. So the probe can detect calls.

**Your decision.** The only routes to a green job are an unacceptable Next 16->14
downgrade, or changing the gate. Recommended: keep `npm audit --audit-level=high`
blocking, add an allowlist step that **fails on any advisory not on the list**
(so new findings cannot be silently absorbed), and add a step asserting
`npm ls braces --omit=dev` is empty — so if someone sets `rootDir` or re-enables
that rule, the justification lapses automatically. I have not implemented a gate
change.

### Needs a decision: 6 of Trivy's 8 findings are in dead lockfiles

`apps/web/package-lock.json` and `pnpm-lock.yaml`. CI installs from the **root**
lockfile with `npm ci`; **no CI job uses pnpm**. These are real findings in real
files the gate scans, but they do not describe a shipped artifact — and they are
already stale (root has `next@16.3.8`, `sharp@0.35.5`, `source-map-js@1.2.2`;
these files still carry 16.3.6 / 0.35.4 / 1.2.1). Delete them or regenerate
them? Not mine to decide — they are the reason the Security Scan number will not
reach zero even after everything above.

### Also noticed, not acted on

`.trivy.yaml` appears **inert**: its `skip-files` does not suppress lockfile
findings (`-c .trivy.yaml` gives byte-identical counts to the default), and its
`exit-code: 0` is overridden by the action's `exit-code: "1"`. The board entry
"#809 Report active scanner suppressions" advertises suppressions that change
nothing. Left alone deliberately — changing it would alter what the gate scans.

### Kafka init: missing-credentials error lost its actionable hint (needs an owner call)

The CodeQL clear-text-storage fix (`3029d813`) changed the abort message from one
naming `WF_ADMIN_PASSWORD` to:

    Required admin credentials are missing; cannot authenticate as the configured super user

It no longer says *which* variable to set, so an operator hitting this has to read the
source to find out. The name of an env var is not itself the leak CodeQL flagged — the
leak was the password being logged and the generated `client.properties` persisting —
so naming the variable could likely be restored without weakening the fix.

I deliberately did **not** re-add it, because a test failing is not authorisation to
revert someone's security fix. The affected test
(`test_missing_admin_password_fails_loudly`) now asserts non-zero exit, a real error,
and that no broker command was attempted, without pinning the wording.

Owner decision: restore the env-var name in the message, or leave it generic?
- Restore: `tests/test_kafka_init.py` needs no further change (it does not pin wording).
- Leave generic: consider logging the *variable name* via a path that does not also
  risk the value, so the operator can still self-serve.

### Stale lockfiles still feed Trivy (`Security Scan` job)

`apps/web/package-lock.json` and `pnpm-lock.yaml` are vestigial — the app is installed
with npm and both npm and pnpm security audit report 0 for them. They remain on disk
and Trivy scans them, so `Security Scan` fails on findings that do not describe shipped
code. Fixing means deleting the two files (or teaching Trivy to skip them). I have not
done this: deleting lockfiles is not a decision I should make unilaterally, and the
removal needs to be confirmed safe for anyone still using pnpm here.

### `braces` has no patched release, so `Frontend CI` cannot go green as written

`GHSA-vfj7-8cjw-p6xm`, latest `3.0.3`, affected range `<=3.0.3` — there is no fixed
version. Verified unreachable in production: `npm ls braces --omit=dev` is empty, it is
absent from the standalone build, and the only path is via eslint tooling with the
affected rule disabled; a probe found zero invocations.

Two viable directions, both an owner call:
1. Allowlist this advisory in `Frontend CI` **with** the reachability assertion kept as
   the guard, so a future upgrade that makes it reachable still fails.
2. Change the gate so `npm audit` is high-severity rather than `--audit-level=high`
   with zero tolerance.

I have not done either. Weakening the gate to make it green is exactly what `TODO-full.md`
forbids, and an allowlist that is not scoped by reachability would hide a real future
finding.

### CodeQL triage on #938 — what was a real bug, and what was a record problem

Six CodeQL `high` findings blocked the merge on code changed by #938. Verdicts,
after subagents traced every call site rather than reading the rule:

- **Real bug, fixed.** `scripts/kafka_init.py` wrote the SASL client config
  *before* the `try/finally` that deletes it, so any failure in the 17-line
  window in between (a `print` raising on a closed Docker log pipe, an error in
  `plan_commands`) left the admin password on disk with no handler to remove it.
  Separately, Python's default SIGTERM disposition skips `finally` entirely, and
  the window is minutes long because the bootstrap is ~190 sequential JVM
  launches — so `docker stop` would have done the same. Both fixed; the new
  `test_client_config_is_removed_when_a_failure_follows_the_write` fails against
  the old code for the right reason.
- **Real bug, fixed.** `scripts/verify-csp-live.mjs` disabled TLS verification
  globally at module scope, and the host came from an unvalidated `BASE_URL` —
  so `BASE_URL=https://staging.example.com` silently accepted any certificate.
  Replaced with `NODE_EXTRA_CA_CERTS` (dev CA trusted, certificate *and* hostname
  verification retained) plus a hard refusal for non-local hosts.
- **False positives, suppressed with justification, not "fixed".** Three
  `py/weak-sensitive-data-hashing` hits: `hash_token` in both services and
  `_scope` in `rate_limit.py`. None of them hash a password — the traced call
  sites and reasoning are in the suppression comments. A slow KDF would be a
  net *loss* for `hash_token`: it runs inside the `get_current_user`
  dependency on every authenticated request, to protect a preimage that is
  already unbrute-forceable.
- **Latent leak, fixed.** `_namespace_of` returned whatever text preceded the
  first `:`. Today every call site writes a literal there so nothing leaks, but
  that is a convention, not an invariant, on the branch that fires precisely
  *because* the key is malformed. It now returns a prefix only when the module
  actually defines it.

Two things I did **not** act on:

- **`user-service TokenManager.hash_token` has no production caller.** Only
  `verify_token` is used; user-service has no blacklist or refresh-token table.
  Deleting it would close the alert outright instead of suppressing it. I left
  it because deleting a security helper (and its tests) is the owner's call, not
  a side effect of making CI green.
- **`scripts/generate-dev-certs.sh:109,122` hardcode `IP:192.168.1.14`** into the
  certificate SAN. Machine-specific, breaks every other developer's setup, and
  is the reason this harness wanted a TLS bypass in the first place. Fixing it
  properly means generating SANs from the live interface addresses.
  **Fixed** on `fix/dev-certs-dynamic-san`: the SAN list is now derived from the
  host's own global-scope addresses at run time, with `DEV_CERT_EXTRA_IPS` for
  addresses detection cannot see. It was worse than "wrong on other machines" —
  it was incomplete on the machine it was written on, where a host with two IPv4
  addresses had only one covered, so a browser using the other one failed
  hostname verification.
  **Still open, same root cause:** the same literal is in three other places,
  and until they move, a developer's LAN access is still broken on a machine
  that is not that one:
  - `infrastructure/caddy/Caddyfile:89` — the `:3000` site block is
    `https://localhost:3000, https://192.168.1.14:3000`, so Caddy answers on
    that port only for those two names. The `:8000` gateway block in the same
    file is already a catch-all (`https://:8000`, "matches localhost AND LAN
    IPs"), so the consistent fix is the same shape for `:3000`.
  - `apps/web/next.config.ts:7` — `allowedDevOrigins` is
    `["localhost", "127.0.0.1", "::1", "192.168.1.14"]`, so the Next dev server
    only accepts those origins.
  - `deployments/docker-compose.dev.yml` — `CORS_ALLOWED_ORIGINS` lists
    `http(s)://192.168.1.14:3000` in **15** places (lines 539, 598, 652, 702,
    778, 839, 884, 928, 972, 1044, 1086, 1127, 1170, 1213, 1256), so a browser
    on any other LAN address is refused by CORS.

  I left all three alone. The certificate fix is complete on its own for the
  `:8000` catch-all path — the frontend derives its API base from the host the
  page was served on — but the `:3000` path still needs these three, and
  broadening the allowed-origin list is a security-relevant change for all
  fifteen services that does not belong in a certificate-SAN pull request.

One caveat on the fix I did make: `verify-csp-live.mjs` now requires the dev CA
to exist (`scripts/generate-dev-certs.sh`) and re-execs itself with
`NODE_EXTRA_CA_CERTS` set, because Node reads that variable only at process
start. The full live path could not be exercised against the running stack —
the dev stack was down — so it was verified against a local TLS server using the
real dev certificate: `NODE_EXTRA_CA_CERTS` returned 200 with verification on,
the old bypass returned 200 while accepting a rogue cert, and the default trust
store failed. The mechanism is proven; the Caddy-serves-that-cert assumption is
inferred from `generate-dev-certs.sh`, not observed.

### The age gate now refuses everything (owner decision needed, #1023)

The gateway age gate was dead code — `check_age_gate` was called only from
tests and `age_middleware` was never registered. It is now wired (#671670c8),
fail-closed.

**Consequence to decide on:** `TokenManager.create_access_token` emits no
`age_verified` / `is_minor` claims. auth-service's `POST /age/verify` returns
them in a *response body* that nothing mints into a token. So **every
age-restricted request is currently refused, including the live
`/content/restricted` route.**

Three options:
1. Accept it until auth-service mints the claims (fail-closed, but the
   children's catalogue is unplayable today).
2. Add a trusted-proxy escape hatch so an upstream verifier can assert age.
3. Mint the claims in auth-service — different repo, and the token schema
   changes.

It is reversible in one place (`age_claim_from_token`).

### `POST /api/v1/reindex` is an unauthenticated write in production

Found by the content-service agent while enumerating the write surface; not in
any issue. `/api/v1/reindex` is mounted with no auth dependency. It is recorded
in `KNOWN_UNAUTHENTICATED_WRITES` in
`services/content-service/tests/test_production_auth_surface.py`, with a test
asserting that allowlist only shrinks — **not** gated, because that is a
production behaviour change and `test_routes.py::TestReindexEndpoints`
exercises it unauthenticated, so gating it today breaks that suite.

Owner decision: who may trigger a reindex? **Decided: admin-only (owner, 2026-12-06).** search-service already has the real reindex, `POST /api/v1/search/reindex`, which is admin-only through `get_admin_identity` and lock-protected. Draft PR #1172 (#1138) aligns this duplicate content-service stub to the same admin-only rule, returns an honest 501 that points to the search endpoint, and removes the job registry and status route (no callers). If this ever changes, change both endpoints.

### auth-service: three real test gaps found by mutation testing

Diagnosis only; not fixed. Full detail in
`PROJECT_MEMORY/MUTATION_TESTING_REPORT.md`.

1. **Nothing asserts the lockout window.** `self.lockout_minutes = 15` →
   `15*365*24` survives the full suite. Tests hand-set `locked_until` rather
   than driving the lockout path, so a one-year lockout is indistinguishable
   from 15 minutes.
2. **`tests/test_repositories.py:252` and `:262`** —
   `test_create_rolls_back_and_reraises` / `test_update_rolls_back_and_reraises`
   assert only `pytest.raises`. Deleting `await self.rollback()` from
   `UserRepository.create` / `.update` survives.
3. **`tests/test_auth_routes_gaps.py:409`** —
   `test_rollback_is_called_on_registration_failure` contains **no assertions at
   all**. It cannot fail.

All three are the same root cause, and the correct pattern already exists in the
repo at `tests/test_database.py:217` (`session.rollback.assert_awaited_once()`).

**Judgement call for the owner on #3:** delete it or repair it? An assertion-free
test that has been contributing to a green suite for a while is a question about
intent, not something to decide silently.

Also: `reset_login_attempts` deleting `user.locked_until = None` survives, but
`is_locked` compares against now, so a stale past value is harmless. Low impact.

### Gateway CI has no redis service, so the live-Lua tests skip

`tests/test_rate_limiter_lua.py` runs the production Lua against real Redis
because 46 FakeRedis tests were re-implementing it. CI defines a `postgres`
service and no `redis`, so those 6 tests skip there. A 7th always-runs test pins
the script text as an explicitly-weaker proxy.

Closing it properly means adding a `redis:` service to the gateway job in
`.github/workflows/ci-cd.yml` — not a service change, and not done.

### 7 "production bugs" from the mutation audit were refuted on inspection

Worth recording because it is the failure mode the audit itself warns about. I
filed #1024 (streaming entitlement), #1027 (recommendation `disliked_genres`) and
#1028 (auth case-sensitive email) as shipped-green production bugs. When agents
went to fix them:

- **The streaming entitlement guard and its `private, no-store` header are both
  present** — added five weeks earlier in `16391f0f`. What was true is that
  nothing protected either line. The tests were the missing part, now added.
- **`disliked_genres` is not dropped.** The assignment is present and correct.
  The test written first passed, which is what proved it; deleting the lines
  gives `assert [] == ['horror','slasher']` while the original suite stays at
  310 passed.
- **The auth lookup already normalises.** The real defect was one layer down —
  `verify-email` compared a canonical stored address against a *raw* request
  string, so a user registering as `Mixed.Case@example.com` got a token issued
  for the lowercased address and was refused forever. Real bug, wrong location.

Genuinely production bugs, confirmed and fixed: streaming's missing-`arv` admin
bypass and the signed-URL signing/verification drift; auth's canonicalisation
gap; search passing an unrecognised `role` claim through verbatim.

**The pattern:** "the mutant survived" means *the test cannot detect the change*,
which is not the same as *the code is wrong*. Only a live-behaviour proof
distinguishes them, and three times here it inverted my conclusion.

### Still needing an owner decision

- **DMCA in moderation** (#1026): still dark, tests now labelled
  `KNOWN GAP (owner decision pending)` rather than documenting the absence as a
  deliberate decision. Mount, delete, or leave dark.
  `TakedownCreate.reporter_email` is a bare `str` with no validation and no length
  bound — harmless only because the route is not served.
- **`uq_moderation_decision_terminal`** is a unique index on `flag_id` alone, so
  a flag can hold only one decision. An "audit trail" that cannot record
  escalation-then-rejection needs a schema migration.
- **`require_admin`'s siblings**: admin-service:100/157 and content-service:197
  have the same `int(payload.get("arv") or 0)` shape that was a real bypass in
  streaming.
- **CI has no redis service**, so 6 gateway tests skip. And one of them is not
  hermetic — it hardcodes an account id and never releases its lease.

### Trivy `private-key` alert #531 on `main` — owner decision (not a real secret)

Code-scanning alert #531 is open on `refs/heads/main` @ main head
`91b37db8251255dbabd7b5edd00e3332c57978b6`. It is a **Trivy** finding (rule
`private-key`, category `.github/workflows/ci-cd.yml:security-scan`) pointing at
`apps/web/certificates/localhost-key.pem` — not CodeQL.

It is almost certainly the generated localhost dev cert, not a committed
credential:

- the tracked tree on `main` under `apps/web/certificates/` contains only
  `.gitkeep` and `README.md` — **no PEM is committed**;
- `.gitignore:181` ignores `apps/web/certificates/*.pem`; dev certs are
  generated locally by `scripts/generate-dev-certs.sh` and never committed;
- so Trivy saw a build-time dev artifact in the scan environment.

I did not dismiss it: AGENTS.md §24.1 says a suspected secret is not mine to
rule authorized. **Recommendation:** close #531 as a dev-artifact false positive
once you confirm it is the generated localhost cert, and separately fix `main`,
which is independently red (run `37361191563` at that sha failed: Security Scan,
Frontend CI, Backend Lint, and every Backend Test job). #531 does not block PR
#938.

### `Security Scan` is red on every PR — the repository's code scanning is off

Found while verifying PR #1032 (the dev-certificate SAN fix). The `Security
Scan` job fails on every `pull_request` event, and **not** because of any
pull request's code:

- The Trivy scan succeeds; the **SARIF upload** is refused:
  `##[error]Please verify that the necessary features are enabled: Code
  scanning is not enabled for this repository.`
- The code-scanning API says the same thing about the repository itself:
  `gh api repos/shobhit727/Wildframe/code-scanning/alerts` →
  `403 Code scanning is not enabled for this repository.`
  The repository is private, and GitHub's code-scanning feature is currently
  **not enabled** for it. No workflow change can make the upload succeed.

It was working recently: PR #1022 (2026-10-18 05:30Z) and PR #938 (05:25Z)
both had every step of `Security Scan` pass, and the alerts API was readable
during this same session. The repository's settings changed in between.

**Owner action:** re-enable code scanning (GitHub Advanced Security) in the
repository settings. Until then no PR can be green, which is why 20 Dependabot
PRs are blocked.

Two further points, both mine to record and not to fix unilaterally:

- **`actions: read` may also be needed.** With only `contents: read` and
  `security-events: write` the upload failed with `Resource not accessible by
  integration - .../workflow-runs#get-a-workflow-run`; with `actions: read`
  added the error moved on to the real 403, which is consistent with the
  permission being needed for the action to resolve its own run. That is an
  inference, not a verified fix, so PR #1038 was closed rather than shipped
  unverified. The branch `fix/ci-sarif-upload-permissions` is kept; it is one
  CI cycle to re-test once code scanning is back on.
- **The Trivy step fails on its own whenever the DB has CRITICAL/HIGH
  findings**, because the action is configured with `exit-code: 1` and
  `severity: CRITICAL,HIGH`. The repository carries 288 open Dependabot
  alerts, so finding something CRITICAL/HIGH is the normal case. On PR #1038
  the scan step failed this way; on PR #1032 it passed and the upload failed
  instead. The two failures are independent, and the gate should probably not
  be "any CRITICAL/HIGH anywhere in the dependency tree" while the repository
  has that many open alerts — that is a policy decision, not a bug.

### `Compose Runtime Smoke (advisory)` has a 15-minute budget for a 16-image stack

**The budget half of this is fixed; the advisory half is still your call.**

The same PR's other red check. The job was `timeout-minutes: 15` and it has to build
16 Docker images, start 16 services, wait for health, probe, and tear down. On PR
#1032 it failed after 13m40s because `elasticsearch-1` never became healthy — its own
logs show it starting normally (JVM up, heap allocated, node elected as the health
node) and simply not passing its healthcheck in time, while kafka, redis and
postgres were all `Healthy`. On the re-run it was cancelled by the 15-minute timeout
(started 06:37:47, cancelled 06:53:29).

**The budget is structurally impossible, and now it is measured rather than
guessed.** The job's own log on the UI pass shows:

```
[12:30:19Z] Starting the full development stack
[12:44:51Z] Waiting up to 420s for every Compose service
```

Run `39422598539` measures the budget defect directly: `compose up -d --build` for the
16 images took **14m32s of the 15-minute budget**, so the 420s health wait had 28
seconds left and the job was killed before it could judge anything. The stack was one
service short of ready (`search-service` still `starting`) when it was killed, and the
check reported "the stack did not come up clean" — a failure mode and a reason that
were both wrong. In the earlier attempt the build was faster and the stack came up,
but `elasticsearch-1` did not pass its healthcheck in time while kafka, redis and
postgres were all `Healthy`.

The right value for the new budget is a judgement about runner capacity and CI
minutes, and it is the owner's call: the measurement above is what the evidence
gives, the number below is the value that measurement supports, and whether
Elasticsearch then passes its healthcheck is a separate question that this change
does not claim to answer.

Fixed in `fix/ci-compose-smoke-budget` (issue #1045):

- The job's budget is 40 minutes and the step that runs the stack has its own
  35-minute deadline, derived from the measured 14m32s build plus the 420s health
  wait, the schema bootstrap, the probes and the teardown.
- The verdict now distinguishes "the stack did not come up" (`FAIL`) from "the run ran
  out of time" (`TIMEOUT`), and a run killed before it could report is reported as a
  timeout with the last stage it reached, so nobody is sent after Elasticsearch
  because the build ate the clock.
- `scripts/compose-smoke.sh` bounds the image build separately
  (`COMPOSE_SMOKE_BUILD_TIMEOUT_SECONDS`, default 1200s) and reports an overrun as a
  timeout rather than as a broken service.

**Still open, and deliberately not changed here:** the job remains
`continue-on-error: true`, so it reports as a failing check without blocking a merge.
That is the gating decision recorded above and in issue #979, and changing it is a
policy call rather than a bug fix. The Elasticsearch healthcheck's own timing was not
touched either: nothing in the evidence says Elasticsearch is broken.

This is **not** the certificate change: the same job's log shows the new
script working on the CI runner, generating a certificate with the runner's
own addresses (`10.1.1.154`, `172.17.0.1`) where the old script would have
produced only the one developer's address.

**One corroborating observation, and one that is not proof.** The push banner
for this repository reported "288 vulnerabilities" earlier in the session and
"55 vulnerabilities" later, which is consistent with a change in the
repository's security-feature state. It is **not** evidence: the Dependabot
alerts API still answers normally and still lists alerts in the thousands, so
the banner's tally moved for a reason I have not established. The hard
evidence is the code-scanning API's own 403, which is unambiguous and
reproducible.

### UI accessibility pass — what is fixed, and what is left

A measured UI pass over all 15 routes (desktop and mobile, real browser, the
repo's own E2E mocks) went from **140 contrast failures, 33 undersized tap
targets and 5 routes scrolling sideways on a phone** to **0 / 0 / 0**. The
work is on `feat/ui-accessibility-and-layout-pass`.

Fixed: the admin console's flex child could not shrink (`min-w-0`), the
`/account` tab strip could not fit, the brand red was used as a text colour
(it fails AA at 4.11:1), the whole muted-text ramp was too dark for a dark UI
(`gray-500`/`gray-600`/`zinc-500`/`zinc-600` — 140 failing text nodes between
them), and 33 controls were under the 24×24 minimum, including the hero
carousel's dots at 24×2 and the player's volume input at 96×8.

**Still open, and why it is not in this change:**

- **The `/my-list` "Remove ✕" button is still invisible when focused by
  keyboard.** It is `opacity-0 group-hover:opacity-100`, so a keyboard focus
  ring on a mouse device shows a focused but transparent control. The touch
  case is fixed (visible on coarse pointers). `focus-visible:opacity-100` is
  the one-class fix; it was left out because it changes mouse and keyboard
  behaviour, and this change was scoped to touch.
- **The watch page and the account page use different mobile gutters**
  (`px-8` against `px-4`), so their content widths differ on a 390px screen
  (326px against 358px). Neither overflows. It is a design-consistency
  decision, not a defect.
- **`scripts/ui-capture.mjs` does not implement the WCAG 2.5.8 exceptions**
  (spacing, inline, essential, user-agent controls), and it does not sample
  gradient backgrounds, `::before`/`::after` text, or container opacity. So a
  finding is a candidate for review, not a verdict, and a clean run does not
  prove the absence of contrast failures — it proves the absence of the ones
  it can measure. A gradient-aware sampler would need to read pixels.
- **The banned-token list is a test, not a lint rule.** It catches the stock
  Tailwind colours that fail on this app's surfaces, but a developer can
  still write `text-[#333]` and get a 1.6:1 heading. A lint rule over
  arbitrary hex text colours would close that, and would need a way to
  distinguish a deliberate low-contrast decoration from a mistake.

### Manual deploy steps owed before merging the 2026-11 concurrency/Helm PRs

This repo has no migration tool (#1137), so these schema and Secret steps are not automated. If a PR merges and deploys without its step, the affected routes fail. PRs #1169, #1170 and #1171 merged on 2026-12-09, so their steps below are still owed before the next deploy.

- **PR #1169 (#1145, uploads + moderation outbox):** on every populated `uploads_db` and `moderation_db`, first run `python scripts/init_schemas.py --allow-add outbox_events.claimed_by,outbox_events.claimed_at`. Without it, the outbox drain raises `UndefinedColumnError`.
- **PR #1170 (#1143, analytics dedup):** on every existing `analytics_db`, run `services/analytics-service/sql/0001_client_event_key.sql` with `psql -v ON_ERROR_STOP=1 -f` **before** the new image takes traffic. `init_schemas` refuses this UNIQUE column, even with `--allow-add`. Without it, every query on `events` / `content_view_events` fails. The script can safely be re-run, and the old image keeps working after it, so apply the SQL first and deploy after.
- **PR #1171 (#1133, Helm metrics token):** add a `METRICS_TOKEN` key to the `wildframe-runtime` Secret in every namespace before `helm upgrade`. Production renders `fail` without it. Store the token without a trailing newline (`--from-literal`), because a trailing newline makes every scrape return 401.
