# 🚀 Wildframe Quick Start

Get the Wildframe platform running on your local machine in under 10 minutes.

This is the single getting-started guide. The old root-level variants
(`QUICKSTART.md`, `QUICK_START.md`, `STARTUP_GUIDE.md`, `START_HERE.md`) were
merged into it and removed in December 2026. For test commands and counts, use
[`HOW_TO_RUN_TESTS.md`](../HOW_TO_RUN_TESTS.md).

> **Status: active development. Not production-ready** (see
> [`README.md`](../README.md) and [`STATUS.md`](../STATUS.md)).

**Last reviewed**: 6 December 2026 (commands checked against
`deployments/docker-compose.dev.yml`, `infrastructure/caddy/Caddyfile`,
`Makefile`, `apps/web/package.json` and `.github/workflows/ci-cd.yml`)

---

## Prerequisites

| Tool | Minimum Version | Check |
|---|---|---|
| Docker | 24.0+ | `docker --version` |
| Docker Compose | v2.20+ | `docker compose version` |
| Python | 3.11+ (CI uses 3.13) | `python3 --version` |
| Poetry | 2.4.1 (the version CI installs) | `poetry --version` |
| Node.js | 20.9+ (Next.js 16 requires it; CI uses 24) | `node --version` |
| curl | any | `curl --version` |

You should also have at least **8 GB of free RAM** and **20 GB of free disk** for images and volumes.

---

## 1. Clone the Repository

```bash
git clone https://github.com/shobhit727/Wildframe.git
cd Wildframe
```

If you already have the project locally, just `cd` into it.

---

## 2. Configure Environment

Service settings are loaded from env vars with sensible dev defaults
(`services/<svc>/app/core/settings.py`). For the dockerized stack, database
users/passwords are defined in `infrastructure/database/init-databases.sql`
and the compose file — no `.env` file is required for local development.

---

## 3. Generate Dev TLS Certificates

Development TLS certificates are **never committed**. Generate them locally:

```bash
bash scripts/generate-dev-certs.sh     # or: make certs
# verifies: apps/web/certificates/localhost.pem and localhost-key.pem exist, SANs DNS:localhost,IP:127.0.0.1,IP:::1 + this host's own addresses, perms 644
```

The script also produces the Kafka TLS bundles and the two broker password
files, so a single command prepares the whole dev stack:

- `kafka-keystore.pem` — Kafka PEM keystore (private key + certificate
  concatenated in one file, as Kafka's PEM keystore format requires)
- `kafka-truststore.pem` — Kafka PEM truststore (certificate alone)
- `kafka_keystore_password`, `kafka_key_password` — the keystore and key
  passwords, read by `cp-kafka` from **files** rather than environment
  variables

The generator is idempotent and repairs a partially-generated state: if the
web certs already exist it still ensures the Kafka PEM bundle and the password
files are present, so re-running after an older checkout converges. Re-run
after deleting the files to rotate.

## 3b. Start the Platform

```bash
docker compose -f deployments/docker-compose.dev.yml up --build -d
```

This launches **15 microservices + infrastructure containers**:

- **15 microservices** (host ports 8000–8014, see table below)
- **Caddy** (the only container that publishes the app ports; terminates HTTPS)
- **web** (the Next.js frontend, built from `apps/web/Dockerfile`, served at https://localhost:3000)
- **PostgreSQL** (16 databases from `infrastructure/database/init-databases.sql`, host port 5432)
- **Redis** (cache + sessions)
- **Kafka** + Zookeeper (event streaming), plus a one-shot **kafka-init** that creates topics and ACLs
- **Elasticsearch** (search index)
- **Prometheus** + Grafana (metrics)
- **Jaeger** (tracing)
- **Loki** (logs)
- **postgres-exporter** + **redis-exporter** (metrics)
- **pgAdmin** (database UI)

> ⏱️ First boot takes 3–5 minutes while Docker pulls images and runs database init scripts.

Wait for everything to become healthy:

```bash
docker compose -f deployments/docker-compose.dev.yml ps
```

All services should show `Up` / `healthy`. If Kafka, Prometheus, Grafana or
Caddy fail on the very first start, see "If the dev stack fails on first
start" in [`README.md`](../README.md) — it is almost always certificates that
did not exist when the containers first mounted them.

---

## 4. Verify the Platform

```bash
# API gateway health
curl -sk https://localhost:8000/health

# Auth service health
curl -sk https://localhost:8001/health

# Content service health
curl -sk https://localhost:8003/health
```

A healthy response looks like this (auth-service; `timestamp` and `checks`
vary by service):

```json
{ "status": "healthy", "service": "auth-service", "version": "...", "timestamp": "...", "checks": { "database": { "status": "healthy" } } }
```

`/health` returning 200 proves little: services have answered `/health`
while every real route returned 500. Also hit a real endpoint:

```bash
curl -sk https://localhost:8003/api/v1/content    # content list (empty until you seed, step 5b)
curl -sk -o /dev/null -w '%{http_code}\n' https://localhost:3000/   # frontend, expect 200
```

---

## 5. Run the Frontend (Optional)

The repo is an npm-workspaces monorepo — install once from the repo root:

```bash
# From the repo root
npm install --legacy-peer-deps

cd apps/web
npm run dev
```

Open https://localhost:3000.

> **Port 3000 is already taken while the compose stack runs**: Caddy publishes
> it for the `web` container, so the stack already serves the built frontend
> there and `npm run dev` cannot bind it. Running the dev server on another
> port does not help on its own: the services' `CORS_ALLOWED_ORIGINS` in the
> dev compose file only allow origin `:3000`. Use `npm run dev` when the
> compose stack's Caddy is not holding port 3000.
>
> The dev server uses a locally-generated self-signed certificate
> (`apps/web/certificates/localhost.pem`, SANs: localhost, loopback, and this
> host's own addresses — never committed, see step 3). Generate with
> `bash scripts/generate-dev-certs.sh` if missing. Accept the browser warning,
> or trust the cert. The API base URL defaults to `https://localhost:8000`
> (Caddy → gateway); override with `NEXT_PUBLIC_API_URL` when testing from
> another device.

Frontend scripts (`apps/web/package.json`, run from `apps/web`):

| Script | What it runs |
|---|---|
| `npm run dev` | `next dev` over HTTPS with the dev certs |
| `npm run build` / `npm run start` | production build / serve it |
| `npm run lint` / `npm run lint:fix` | `eslint .` |
| `npm run type-check` | `tsc --noEmit` |
| `npm run format` | Prettier over `src/` |
| `npm test` | Vitest (watch mode; CI uses `npm test -- --run`) |
| `npm run test:e2e` | `playwright test` |

---

## 5b. Demo Data

There is no migration framework — create tables and seed demo content with:

```bash
python scripts/init_schemas.py     # create_all per service, then add missing columns
WILDFRAME_DEMO_EMAIL=demo@wildframe.com WILDFRAME_DEMO_PASSWORD='<choose-a-strong-password>' python scripts/seed_demo.py
# WILDFRAME_DEMO_PASSWORD also accepts DEMO_PASSWORD / DEMO_PASS; if unset a random password is generated and printed once
```

Log in at `https://localhost:3000/login` with the email/password from your environment
(default email `demo@wildframe.com` when `WILDFRAME_DEMO_EMAIL` is not set; password is the
value of `WILDFRAME_DEMO_PASSWORD` or the generated value printed by the seed script).

The demo user receives the `admin` role only via `ADMIN_EMAILS` in the dev compose
(explicit local development). Seeding refuses to run when `ENVIRONMENT=production` or
when `DATABASE_URL` points outside disposable hosts (`localhost`, `127.0.0.1`, `postgres`)
unless `DEV_SEED_ALLOWED=true` is explicitly set.

---

## 5c. Try It in the Browser

With the stack up and demo data seeded, these routes exist in `apps/web/src/app/`
and are the quickest manual smoke path:

1. https://localhost:3000/signup — create an account (or `/login` with the demo user)
2. `/browse` — catalogue (anonymous requests are redirected to `/login`; that is correct)
3. `/watch/<id>` — open a title from the catalogue
4. `/my-list`, `/account`, `/billing` — list, profile and subscription pages
5. `/creator`, `/admin` — creator and admin consoles (admin needs the `admin` role)

---

## 6. Run the Test Suite

[`HOW_TO_RUN_TESTS.md`](../HOW_TO_RUN_TESTS.md) is the single source for test
commands and dated test counts; [`TEST_GUIDE.md`](TEST_GUIDE.md) covers how to
write and debug tests. The short version:

```bash
# Backend: per service, from the service's own directory (a repo-root
# `pytest services/` sweep breaks on shadowed `app.*` imports)
for svc in services/*/; do
  (cd "$svc" && PYTHONPATH="$PWD" pytest tests --asyncio-mode=auto) || exit 1
done

# Contract tests (repo root)
pytest tests/contract -q

# Live-stack integration suite (stack must be up)
scripts/test-integration.sh

# Frontend
cd apps/web && npx vitest run && npx playwright test
```

---

## 7. Tear Down

```bash
# Stop containers (keep data)
docker compose -f deployments/docker-compose.dev.yml stop

# Stop and remove containers (keep volumes)
docker compose -f deployments/docker-compose.dev.yml down

# Full reset (drop volumes too)
docker compose -f deployments/docker-compose.dev.yml down -v
```

---

## Quick Port Reference

Host ports 8000–8014 are served by Caddy over **HTTPS only** (self-signed dev
certs). Use `https://` and `curl -k` when probing a service directly:

```bash
curl -k https://localhost:8001/health
```

| Port | Service |
|---|---|
| 8000 | API Gateway (HTTPS catch-all) |
| 8080 | API Gateway, plain-HTTP mirror for tooling that cannot trust the dev cert (dev only) |
| 8001 | Auth |
| 8002 | User |
| 8003 | Content |
| 8004 | Streaming |
| 8005 | Search |
| 8006 | Admin |
| 8007 | Recommendation |
| 8008 | Billing |
| 8009 | Analytics |
| 8010 | Notification |
| 8011 | Media Pipeline |
| 8012 | Creators |
| 8013 | Moderation |
| 8014 | Uploads |
| 3000 | Frontend (Next.js `web` container, via Caddy) |
| 9090 | Prometheus (via Caddy) |
| 3001 | Grafana (published by the `grafana` container on `127.0.0.1` only, HTTPS) |
| 3100 | Loki (via Caddy) |
| 5050 | pgAdmin (via Caddy) |
| 16686 | Jaeger UI (via Caddy) |
| 5432 | PostgreSQL (direct) |

---

## Troubleshooting

**Services won't start?**
```bash
docker compose -f deployments/docker-compose.dev.yml logs -f auth-service
```

**Port already in use?**
The app services publish **no host ports** — only the `caddy` service does. To
remap a port you must change **both**:

1. the `ports:` entry under `caddy:` in `deployments/docker-compose.dev.yml`
   (e.g. `- 8001:8001`), and
2. the matching `https://localhost:<port>` block in
   `infrastructure/caddy/Caddyfile`.

Editing only one leaves the two disagreeing and the route unreachable.

**Docker build or startup problem?**
```bash
docker info
docker system df
docker compose -f deployments/docker-compose.dev.yml ps --all
docker compose -f deployments/docker-compose.dev.yml logs --tail=100
```

These commands inspect Docker state without deleting application data. Avoid
`docker system prune -a --volumes`: it can remove unused volumes and images
belonging to unrelated projects. Treat volume deletion as a separate,
data-destructive operation and verify the volume owner and retention needs first.

**Start or update the dev stack?**
```bash
docker compose -f deployments/docker-compose.dev.yml up -d --build
```

**Rebuilt a service but still see old code?** The layer cache can ship stale
code and `up -d` can reuse the old container. Force both:
```bash
docker compose -f deployments/docker-compose.dev.yml build --no-cache auth-service
docker compose -f deployments/docker-compose.dev.yml up -d --no-deps --force-recreate auth-service
```

`./start_services.sh` and `./backend-quickstart.sh` are **not** supported
alternatives: both hardcode `/home/phoenix/Desktop/wildframe` and cannot run
from another clone. Use the `docker compose` commands above.

---

## Next Steps

- [TEST_GUIDE.md](TEST_GUIDE.md) — How to write and run tests
- [ARCHITECTURE.md](ARCHITECTURE.md) — How the platform is structured
- [SERVICE_ARCHITECTURE_PATTERN.md](SERVICE_ARCHITECTURE_PATTERN.md) — Patterns every service follows
- [FRONTEND_ARCHITECTURE.md](FRONTEND_ARCHITECTURE.md) — Frontend structure and conventions
- [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) — Promote to staging/production