# Wildframe Status

**Last reviewed:** 6 December 2026

## Current state

**Active development. Not production-ready** (as `README.md` says). Every
fact below was checked on 6 December 2026 against `main` at `934926fc`; each
line says how to re-check it.

- **Open issues: 126.**
  Check: `gh api 'search/issues?q=repo:shobhit727/Wildframe+is:issue+is:open&per_page=1' --jq .total_count`
- **CI on `main` is red, and has been since 2026-11-17.** Every `CI/CD` push
  run on `main` from `155ec2b8` (2026-11-17) to `934926fc` (2026-11-29) that
  was not cancelled concluded `failure`.
  Check: `gh api 'repos/shobhit727/Wildframe/actions/runs?branch=main&event=push&per_page=30' --jq '.workflow_runs[]|"\(.created_at) \(.head_sha[0:8]) \(.conclusion)"'`
- **Cause: an OpenTelemetry version mismatch.** `services/auth-service`,
  `services/user-service` and `services/admin-service` `requirements.txt` pin
  `opentelemetry-api==1.45.1` beside `opentelemetry-sdk==1.43.0`, so the
  Docker Build Smoke jobs for those three services fail in pip's resolver.
  Tracked in **#1153** (open), which also lists the other failing jobs and
  their causes. A fix for **#1163** (move the whole OpenTelemetry family to
  1.45.2 / 0.66b2) is in progress: branch `fix/1163-otel-family-1452` exists,
  with no PR yet. Draft PR #1158 proposes the alternative (realign to 1.43.0).
  Check: `grep -n '^opentelemetry-\(api\|sdk\)==' services/{auth,user,admin}-service/requirements.txt`
  and `gh api 'repos/shobhit727/Wildframe/commits/main/check-runs?per_page=100' --jq '.check_runs[]|select(.conclusion=="failure")|.name'`
- **Critical open issues** (all open on 6 December 2026):
  - #999 — billing `payout_ledger` declared twice with disjoint columns; every creator payout fails
  - #1023 — gateway age gate is never called
  - #1024 — streaming `GET /manifests/{id}` has no entitlement check
  - #1025 — search-service treats a token with no role claim as admin
  - #1026 — moderation-service DMCA endpoints are unreachable
  - #1153 — CI is running again and `main` is red
  Check: `for n in 999 1023 1024 1025 1026 1153; do gh api repos/shobhit727/Wildframe/issues/$n --jq '"\(.number) \(.state) \(.title)"'; done`

---

## October 2026 sweep (historical)

Kept as a record of the 6 October 2026 review. Branch and PR states below
describe that date, not today.

### Issue-fix sweep

A triage of the open issue backlog found **31 issues verified: 10 already fixed,
11 misdiagnosed (fixing them as written would have been a regression), 10 real.**
All 10 real ones were fixed on `audit/fix-open-github-issues` (the head branch
of PR #938, merged to `main` on 2026-10-18; the branch no longer exists); every fix was
mutation-tested, meaning the source change was reverted and the test watched go
red for the named defect.

| Area | Issues fixed | What was wrong |
|---|---|---|
| auth-service | #852 | `get_by_user_id` ordered but never limited, so a user with two refresh tokens raised `MultipleResultsFound` instead of returning the newest |
| user-service | #850 | JSON formatter used `%(timestamp)s`/`%(level)s`, which do not exist on a `LogRecord`; every line shipped `"level": null, "timestamp": null` |
| notification | #856, sanitization | `parse_delivery_errors` raised `AttributeError` on valid non-object JSON, 500-ing every read path; `sanitize_plain` ate bare comparisons so "5 < 6 & 7 > 2" arrived as "5  2" |
| analytics | #873 | `resolve_content_owner` assumed a JSON object; a scalar body escaped as `AttributeError` past an authorization gate that only caught its own error type, so the request 500ed instead of denying with 503 |
| compliance SDK | #846 | `use_enum_values` coerced jurisdiction enums to strings; 16 US policy variants resolved the wrong regulations. Two defects, both load-bearing |
| Kafka | #893, #795 | **Nothing in the repo ever created a topic or an ACL.** Every publish died with `TOPIC_AUTHORIZATION_FAILED`; the stack logs carried 28 of them |
| api-gateway | #808, #932 | Unreachable docs branch, dead `br` encoding, dead decompressor flush, dead ratio limit, and a lease TTL derived from a setting named for a window |
| media-pipeline | #862, #883 | `_read_capped` discarded the chunk that tripped its cap, so ffmpeg diagnostics froze at 60 of 100 bytes; plus three dead paths |
| CI / Helm | #796 | 27 chart policy tests existed and **nothing invoked them**; deleting a production guard left CI green |

#### Two findings that changed how we measure things

**Tests that pin the bug are a convention here, and they work.** Of the defects
above, several had a test named `test_known_defect_*` or `test_known_drift_*`
asserting the broken behaviour, with a docstring saying it was "expected to be
replaced when production code is fixed". Each was flipped into an invariant. A
green suite therefore proves nothing about these areas on its own.

**A passing test is not evidence the app works.** The integration suite gated
itself on stack reachability, so it reported clean while executing **zero** of its
110 tests. With the stack up it runs 101 passed / 9 failed.

#### State of the local stack

Postgres, Kafka, Zookeeper and all 15 services plus web and Caddy run together.
Verified live: the Kafka ACL fix yields zero `TopicAuthorization_FAILED`
across all services, and `kafka-init` bootstraps 48 topics and 142 ACLs with no
wildcards.

**Two consumers still fail closed by design of the ACL table** --
`recommendation-service` and `media-pipeline` subscribe in their own
`core/events.py` to topics `TOPIC_METADATA` does not list them as consumers of,
so no ACL is created. Awaiting a grant-or-remove decision (see `oner-task.md`).

#### Open decisions

`oner-task.md` holds the full owner action list. The ones that gate further work:
the payout ledger model collision (#999, deferred), whether unregistered
jurisdictions may fall back to `GLOBAL`, the two ungranted Kafka ACLs, and how
the integration suite should get past `RATE_LIMIT_AUTH=5`.

---

## Overall

**Active development. Not production-ready.**

The application and CI foundations are substantially implemented, but production deployment still requires AWS/EKS configuration, runtime secrets, operational hardening, load testing, DRM, and production observability work.

## Services

All 15 backend services have Dockerfiles, Helm deployment definitions, health endpoints, and CI test jobs:

- api-gateway
- auth-service
- user-service
- content-service
- streaming-service
- search-service
- recommendation-service
- billing-service
- analytics-service
- notification-service
- media-pipeline
- creators-service
- moderation-service
- uploads-service
- admin-service

## CI status

The current CI/CD workflow is designed to validate:

- Ruff, Black, and mypy.
- Helm lint and rendering for default, staging, and production configuration.
- All 15 backend test matrices.
- SDK tests.
- Frontend lint, type-check, tests, and production build.
- Docker builds for all 15 backend services and the frontend.
- Trivy vulnerability scanning and Semgrep SAST.

Validation failures are intended to block the workflow. Deployment jobs run only after the relevant build and validation jobs succeed.

## Container publishing

Pushes to `develop` and `main` publish immutable commit-SHA-tagged images to GHCR for every backend service and the frontend.

Kubernetes deployment selects the exact SHA tag produced by the same GitHub Actions run. It does not rely on a mutable `latest` tag or the Helm chart's `appVersion`.

## Kubernetes deployment

### Staging

`develop` deploys to the `wildframe-staging` namespace in the `wildframe-staging` EKS cluster.

### Production

`main` deploys to the `wildframe-production` namespace in the `wildframe-production` EKS cluster.

Production should be protected by a GitHub Environment approval rule.

Deployment validation waits for all 15 backend deployments and then performs `/health` checks against every backend service from inside the cluster.

## Required deployment configuration

GitHub Actions **variable** read by the deployment workflow (`vars.AWS_DEPLOY_ROLE_ARN` in `.github/workflows/ci-cd.yml`; the deploy jobs are skipped when it is empty):

| Variable | Purpose |
|---|---|
| `AWS_DEPLOY_ROLE_ARN` | AWS IAM role assumed through GitHub OIDC |

`WILDFRAME_JWT_SECRET` and `WILDFRAME_POSTGRES_PASSWORD` are not read by the workflow. They are only shell variables in the manual `kubectl create secret` rotation command in the "Runtime secrets" section of `docs/DEPLOYMENT_GUIDE.md`.

The EKS clusters and their supporting infrastructure must already exist. This repository does not claim to create production clusters automatically from the application deployment workflow.

## Remaining production work

- [ ] Complete AWS/EKS environment configuration.
- [ ] Configure GitHub Environment protection and approvals.
- [ ] Configure runtime secrets and secret rotation.
- [ ] Validate PostgreSQL, Redis, Kafka, and Elasticsearch production topology.
- [ ] Add load/capacity tests and SLOs.
- [ ] Complete production observability sinks, dashboards, and alert routing.
- [ ] Add backups, disaster recovery, and restore testing.
- [ ] Complete ingress, TLS, DNS, CDN, and media delivery configuration.
- [ ] Implement production DRM.
- [ ] Complete payment-provider production configuration and compliance.

## Documentation rule

Historical completion summaries and audit snapshots live in `docs/archive/`, each with a "historical snapshot" banner. They are project history, not release declarations. The duplicate quick-start and testing guides were merged and removed in December 2026: `docs/QUICKSTART.md` is the one getting-started guide and `HOW_TO_RUN_TESTS.md` the one testing guide.

Use `README.md`, this file, `docs/INDEX.md`, `docs/QUICKSTART.md`, `HOW_TO_RUN_TESTS.md`, `docs/DEPLOYMENT_GUIDE.md`, `docs/OPERATIONS.md`, and `SECURITY.md` as the current operational documentation.

## Security and QA hardening (Aug 2026)

GitHub security-audit issues are being closed oldest-first with code, unit
tests, and live verification against the running HTTPS stack. Closed so far
include #42, #43, #44, #46, #47, #49, #51, #52, #54, #55, #57, #58, #60, #61,
#62, #63, #168, #214, #217, #218, #221, #222, #223, #225, #227, #228, #536, and #41 (open items: #45 DRM held as backlog).

Newest additions:

- **Credential-rotation session invalidation (#77, #79, #80, #81, #97, #98,
  #99, #100, #101)** — users gain an `auth_version` column; access tokens
  carry an `av` claim and are rejected at the auth-service boundary the
  moment a password changes (stale token 401 live-verified, fresh token
  works). Email-verification tokens are consumed exactly once (atomic
  blacklist insert, replay → 400, concurrent use single-success). MFA
  challenge exchange is rate-limited per IP and per user. Admin tokens carry
  an `arv` role-version claim that content/search/moderation/admin services
  compare against their own `ADMIN_ROLE_VERSION` — revoking an admin (remove
  from `ADMIN_EMAILS` + bump the version) is immediate, not at token expiry.

Highlights:

- **Cross-service JWT audience verification** — auth-service tokens carry
  `aud: "wildframe-api"`; every service that verifies them now decodes with
  `audience=settings.JWT_AUDIENCE` (gateway decode is the one exception). This
  fixed a live bug where every authenticated call to streaming, content,
  admin, billing, creators, notification, search, and media-pipeline returned
  401.
- **Media-pipeline auth** — `POST /api/v1/pipeline/jobs/{upload_session_id}/start`
  and `GET /api/v1/pipeline/jobs/{job_id}` previously accepted unauthenticated
  calls; both now require a verified JWT.
- **Analytics authorization** — analytics routes enforce creator/content
  ownership via the admin role or server-side owner resolution against the
  content-service.
- **Creators-service authorization sweep (#43)** — the admin router
  (`/api/v1/admin/creators/{id}/milestones`, `.../tranches`, `.../release`,
  `.../kill`) was defined but never mounted and had no auth dependency; the
  gateway refused to route `/creators` at all (ServiceRegistry was missing
  creators, moderation, and uploads). The router is now mounted behind a
  `current_admin` dependency (401/403 live-verified: no token → 401, regular
  user → 403, admin → 200), and the gateway now routes all three services.
- **Creators-service silent data loss** — `get_db` never committed and the
  repositories only flushed, so every insert/update (onboard, milestones,
  tranches, floors, payouts) rolled back on session close; the service
  returned 200 for writes that never persisted. All mutating repositories now
  commit. Also fixed tz-aware datetimes being written into naive
  `TIMESTAMP WITHOUT TIME ZONE` columns (asyncpg `DataError` → 500 on
  `POST /onboard`).
- **Frontend/backend contract + route drift detection (#44)** — a pure-static
  CI test (`tests/contract/test_route_drift.py`, new `backend-route-contract`
  GitHub Actions job) cross-checks all 48 frontend API URL literals against
  the backend route catalog (gateway ServiceRegistry + per-service mounted
  routers), so a route change that breaks the UI fails CI before merge. The
  live integration suite adds `TestCriticalFrontendContract` (12 cases):
  tokenless 401 failure modes on every protected frontend surface (auth,
  users, streaming, recommendations, billing, admin, creators, media),
  deliberately-public endpoints stay open (catalog, search), analytics events
  stays POST-only. The sweep surfaced a live bug: **user-service JWT decode
  had no audience** — `GET /users/api/v1/profiles/{id}` 401'd with a valid
  token; fixed (plus a `JWT_AUDIENCE` setting).
- **Media processing (#218)** — all five findings verified and pinned with
  16 new tests (media-pipeline 46 → 62): (1) ffmpeg/ffprobe commands are
  fixed argv arrays via create_subprocess_exec, never a shell — mock-level
  tests prove argv stays one element per argument even with shell
  metacharacters in a filename; (2) per-job limits: CPU (`-threads` clamped
  to PIPELINE_MAX_CPU_THREADS), memory (new RLIMIT_AS preexec cap,
  PIPELINE_MAX_MEMORY_BYTES 2 GiB, verified in a real child process), disk
  (PIPELINE_DISK_QUOTA_BYTES check), duration (`-t` now actually wired from
  PIPELINE_MAX_DURATION_SECONDS — it was configured but never passed to the
  encoder), wall-clock (stage timeout kills the process group; a kill
  failure can no longer mask CommandTimeout); (3) work/quarantine dirs are
  removed on success, failure, and now cancellation (new CancelledError
  handler); (4) content.published fires only after every stage completes —
  partial pipelines emit no completion event (tested at stage level);
  (5) retries never re-run a completed stage (stage_versions) and publish
  once. Adapters now receive all caps from settings in `_build_ports`.
- **Admin security (#225)** — the moderation-service was a fully
  unauthenticated admin-equivalent surface (flag, queue, decisions,
  strikes) with caller-supplied actor identity. Now: every moderation
  endpoint requires an auth-service access token with the `wildframe-api`
  audience; flagging is open to any authenticated user but the reporter is
  the token subject, and queue/decisions/strikes require the admin role
  with the moderator taken from the token — body-supplied `reporter_id` /
  `moderator_id` are ignored. Admin-service: refresh tokens now 401 (were
  500 via an unimported `status`); alert acknowledgment audit records the
  real client IP (was hardcoded `0.0.0.0`); every mutation+audit pair
  persists in a single transaction (was two commits — a crash between them
  left an un-audited mutation). No bulk admin operations exist: pinned with
  guard tests (single-item schemas, no bulk routes). Live-verified: queue
  401 no token / 403 user / 200 admin, decisions 403 user, flags 401 no
  token / 201 user, strikes 200 admin, admin alerts + refresh token 401.
- **Search integrity (#227)** — all five findings verified and pinned (55
  tests): (1) deletes/unpublishes propagate to the index via Kafka —
  content-service now publishes `content.deleted` / `content.unpublished`
  after commit (SDK `KafkaEventPublisher`, `EVENT_PUBLISHER=kafka` in the
  dev stack; in-memory publisher in tests), and search-service subscribes
  and removes the document by `_id` (idempotent; malformed payloads
  dropped; SDK dedup + DLQ). Live-verified end-to-end: publish → reindex →
  search finds → DELETE → gone with **no** reindex; same for
  archive/unpublish; startup warm-up backfills the catalog automatically.
  Live verification also surfaced and fixed three pre-existing robustness
  bugs: `ensure_index` 500s on an orphaned `content_v<N>` index (interrupted
  reindex) and on the ES-8 positional `update_aliases` call — both now
  handled (orphans adopted, `body=` kwarg); search-query logging wrote
  tz-aware datetimes into naive `TIMESTAMP` columns (asyncpg DataError →
  500 on every `/query`); warm-up used `async for` on an `async_sessionmaker`
  and silently never backfilled. (2) the app applies the ES-8
  `indices.id_field_data` cluster setting at index creation because the
  cursor tie-break sorts by `_id` (was failing with empty results on a
  fresh cluster); (3) bounds are capped at the route layer (limit ≤ 100,
  trending ≤ 50, query ≤ 200 chars) with cursor-only pagination and
  integrity-protected cursors — pinned with guard tests; (4) no
  user-specific cache keys in search-service — searches are content-keyed
  and public by design, pinned; (5) delete-by-`_id` + SDK event dedup makes
  redelivery harmless — pinned. 13 new tests (content-service 88 → 92,
  search-service 46 → 56).
- **Recommendation isolation (#228)** — all five findings verified and
  pinned (17 new tests, recommendation-service 26 → 43): (1) the stored
  recommendation rows are a per-user cache of generation output, so every
  input that affects personalization must invalidate them — `get_recommendations`
  now regenerates whenever the preferences row (`prefs.updated_at`) is
  newer than the newest stored row, so liked/disliked genres, preferred
  languages, and watch frequency can never be silently ignored by a stale
  cache; (2) disliked-genre content is excluded at generation in both the
  genre-scored and the trending-fallback paths, and the freshness rule
  above guarantees served rows always reflect current dislikes (no blocked-
  or private-content concepts exist anywhere in the platform — verified —
  so those sub-findings are vacuous); (3) deleted/unpublished content can
  no longer survive in stored rows — recommendation-service now consumes
  `content.deleted` / `content.unpublished` (SDK Kafka subscriber,
  `EVENT_PUBLISHER=kafka` in the dev stack) and evicts the rows for that
  title across all users; live-verified end-to-end: content in recs →
  DELETE/unpublish → consumed (`removed=1`) → gone with no regeneration;
  (4) generation is bounded — route layer rejects `limit > 100` (422) and
  preference lists over 50 genres (422), the service clamps internally
  (limit, genre lists) and caps the scored candidate set at 500;
  (5) per-user cache-key isolation — rows are keyed by `user_id` with
  user-scoped queries and `require_self` IDOR protection; pinned with
  two-user isolation tests (no cross-user row mixing, eviction is
  cross-user by content id, not by cache key). Guard tests cover every
  finding.
- **OAuth security (#223)** — all five findings are vacuous: the platform
  ships no OAuth at all (no routes, settings, schemas, DB tables, or
  frontend flows; verified across all services + gateway + frontend). Four
  guard tests now pin the absence and require the audit's five requirements
  (unpredictable/session-bound/single-use state, exact redirect allowlist,
  single-use authorization codes, safe account linking, issuer + client_id
  claim validation) before any OAuth code can land.
- **MFA lifecycle (#222)** — all five findings verified and pinned with 13
  new tests (auth-service 149 → 157; five dead service-layer MFA tests that
  pinned unused code were removed): (1) MFA challenges are single-use and
  atomically consumed — the challenge hash is inserted into the
  `token_blacklist` table (unique PK) before tokens are issued, so replay of
  a consumed challenge 401s even with a still-valid TOTP code, and
  concurrent consumption is race-safe (live: login-verify 200 → replay 401);
  (2) TOTP secrets survive key rotation — `SecretCipher` now uses a keyring
  (`MFA_ENCRYPTION_KEY` current + `MFA_ENCRYPTION_KEY_PREVIOUS` retired
  keys, defaulting to the JWT-secret-derived key for backward compat), so a
  key rotation never strands enrollments and any replica sharing settings
  can decrypt; (3) no recovery codes are issued or stored — the live setup
  flow returns only `secret` + `totp_uri` and never writes `backup_codes`
  (the plaintext-code generator lived in dead service-layer code, now
  deleted); (4) enrollment cannot be replaced — setup refuses with 409 when
  a pending (not-yet-verified) secret exists and all MFA state transitions
  take a `SELECT ... FOR UPDATE` row lock (live: setup → setup = 409);
  (5) disabling MFA requires a valid TOTP code, not just a session (live:
  wrong code 400, valid code 200 and login stops challenging).
- **Authentication lifecycle (#221)** — all five findings verified and pinned
  with 13 new tests (auth-service 136 → 149): (1) logout invalidates refresh
  credentials — revocation is Postgres-backed (refresh rows are hard-deleted),
  so it holds across replicas (logout → refresh 401, refresh is one-time-use);
  (2) password change now revokes every refresh token for the account via
  `revoke_all_for_user` (stolen sessions die with the credential rotation);
  (3) inactive accounts can no longer authenticate — `get_by_email`/`get_by_id`
  filter `is_active`, so login/refresh/`/me` all 401 (a soft-deleted user could
  previously keep logging in; note the live `UserRepository` lives in
  `app/repositories/__init__.py` — the `user_repository.py` file is dead,
  shadowed code); (4) token-type separation — refresh tokens (7-day, same
  audience) were accepted as access tokens by 11 downstream services; every
  decode site now enforces `type == "access"` (401), and auth-service call
  sites catch the `JWTError` the type check raises instead of 500ing; pinned by
  `tests/integration/test_token_type_separation.py` (5 tests, 105 → 110) plus
  live checks: content/streaming/`/me` reject a refresh Bearer token (401)
  while access tokens still pass (200/403-only); (5) clock skew is bounded —
  `JWT_LEEWAY_SECONDS` (60) expires beyond-leeway tokens (tested).
- **Upload lifecycle (#217)** — all five findings verified and pinned with
  13 new tests (uploads-service 13 → 26): (1) sessions are terminal —
  register/complete/abort cross-checks reject after COMPLETE/ABORTED
  (live: 400/409 after abort); (2) pre-signed URL TTLs are clamped to
  PRESIGNED_URL_MAX_TTL_SECONDS (3600s), sessions expire server-side, and
  the reaper aborts + cleans stale sessions; (3) storage keys derive only
  from the unguessable session UUID (client filename never in the path;
  static AST check proves no route accepts a client-chosen storage key);
  (4) cleanup is scoped per session and retried via `storage_cleaned_at`
  when it fails; (5) completion re-reads authoritative storage metadata —
  client size/checksum assertions are ignored. Three real bugs found and
  fixed while verifying: uploads-service decoded JWTs WITHOUT the
  wildframe-api audience (every request 401 — same bug class as #44's
  user-service); the live DB was missing `upload_sessions.storage_cleaned_at`
  (reaper 500'd every 2s — ALTER applied); and the same silent-data-loss
  bug as #43 — `get_db` never commits, repos only flushed, so every
  session/outbox row rolled back (live 404 on freshly created sessions;
  now committed in all 5 mutating repo methods). #536's archive sandbox
  scan now excludes `tests/` (runtime-only invariant; was tripping on a
  `n.target.id` AST string).
- **Redis correctness (#214)** — Redis is used only for ephemeral rate
  limiting (gateway `rate_limit:` keys, auth `rl:` hashed keys) and analytics
  event dedup (`wf:analytics:dedup:`) — no DB state is cached in Redis, and
  token revocation lives in Postgres (`token_blacklist`), so eviction or
  restart cannot produce stale authorization state. All keys carry TTLs and
  are namespaced (separate logical DBs per service in compose). The gateway
  rate limiter previously 500'd every request when Redis was down or held a
  corrupt counter; it now fails open with a logged warning (matching
  auth-service's documented behavior) — live fault-injected: with Redis
  stopped, catalog/login/search all returned 200; after restart the 429
  window resumed (6th login 429). Fault-injection + namespace/TTL tests
  added for all three consumers (gateway 39, auth 136, analytics 67).
- **Tamper-resistant admin audit logs (#168)** — the audit trail
  (`admin_audit_logs`) is append-only at three layers: no HTTP write routes
  (GET-only reads; a route-surface test pins it), repository update/delete
  raise, and SQLAlchemy `before_update`/`before_delete` listeners reject
  direct session writes — live-verified in the running container (update and
  delete both raise `AuditLogAppendOnlyError`). Admins read only their own
  logs (cross-admin 404 live-verified). Also fixed a completeness gap: alert
  creation/acknowledgement were privileged actions that wrote no audit row;
  both now record `alert_created`/`alert_acknowledged` with the acting
  admin id and client IP.
- **No archive extraction anywhere (#536)** — the platform has zero
  archive-unpacking code (no tarfile/zipfile/unpack_archive in any service);
  the audit's symlink-escape surface does not exist. A CI test
  (`tests/contract/test_archive_sandbox.py`) pins that invariant and
  documents the required sandboxed design for any future archive support.
- **Live-stack integration suite** — `tests/integration/` (110 tests, ~16 min):
  gateway auth matrix + 429 flood, token lifecycle, cross-service
  authorization, billing webhook idempotency (Stripe signature verification,
  exactly one PAID invoice row on replay), contract schemas, health/readiness,
  pipeline idempotency. Skips itself when the stack is down; excluded from the
  CI unit matrix by design.
- **search-service `/ready`** — returned a raw tuple and 500'd; now a proper
  JSONResponse (live 200).
- **Billing schema drift** — webhook `invoice.paid` 500'd because the live
  `invoices` table lacked `stripe_invoice_id`, `currency`, and
  `refunded_amount`; repaired by hand (no migration framework) and the webhook
  flow is now idempotent.

Test totals (re-measured 2026-10-14 on `audit/fix-open-github-issues`, since
merged to `main` as PR #938; the
per-suite breakdown and the commands that regenerate it live in
[`HOW_TO_RUN_TESTS.md`](HOW_TO_RUN_TESTS.md)): **6,943** backend unit/route
tests collected across the 15 services + **795** shared SDK tests + **84**
contract/supply-chain contract tests across 12 files (CI) + **4** supply-chain
guard tests + **110** live-stack integration tests across 8 modules + **866**
frontend vitest tests across 46 files + **122** Playwright e2e tests across 10
spec files covering 15 routes. CI enforces an **85% per-service coverage
floor** (`COVERAGE_FLOOR`); mypy reports 0 errors across all 15 services.

The contract suite is green — the previously reported
`test_frontend_paths_resolve_to_backend_routes` failure is fixed: the scan now
excludes `__tests__`, so it no longer reads mock URL literals from the frontend
test files.

**One measurement caveat.** The 877 collected for `auth-service` excludes
`tests/test_telemetry.py` (15 tests), which imports
`opentelemetry-exporter-otlp-proto-grpc`. That is a declared dependency in
`services/auth-service/pyproject.toml` which CI installs; it was absent from
the environment this was measured in. See `HOW_TO_RUN_TESTS.md` for how to
reproduce the number.
 