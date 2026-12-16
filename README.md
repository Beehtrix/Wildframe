<div align="center">

<img src="docs/assets/wildframe-banner.svg" alt="Wild Frame: streaming platform, built from small services" width="100%">

<br>

**Wildframe is an OTT streaming platform: 15 FastAPI services, a Next.js frontend, Kafka events, and a full local stack behind Caddy.**

<br>

[![CI](https://github.com/shobhit727/Wildframe/actions/workflows/ci-cd.yml/badge.svg)](https://github.com/shobhit727/Wildframe/actions/workflows/ci-cd.yml)
![Python](https://img.shields.io/badge/python-3.11%E2%80%933.15-3776AB?logo=python&logoColor=white)
![Next.js](https://img.shields.io/badge/next.js-16-000000?logo=nextdotjs&logoColor=white)
![React](https://img.shields.io/badge/react-19-149ECA?logo=react&logoColor=white)
![TypeScript](https://img.shields.io/badge/typescript-6-3178C6?logo=typescript&logoColor=white)

[**Quickstart**](#quickstart) ·
[**Architecture**](#architecture) ·
[**Services**](#services) ·
[**Development**](#development-and-testing) ·
[**Testing**](#development-and-testing) ·
[**Docs**](#documentation-map)

</div>

---

## What's inside

<table>
  <tr>
    <td width="33%" valign="top">
      <h4>Identity</h4>
      RS256 tokens verified through JWKS, with MFA challenges at login. Downstream services verify; they never hold the private key.
      <br><sub><code>services/auth-service</code>, <code>packages/sdk/wildframe_auth</code></sub>
    </td>
    <td width="33%" valign="top">
      <h4>Streaming</h4>
      Playback sessions and HMAC-signed playback URLs with an expiry.
      <br><sub><code>services/streaming-service</code></sub>
    </td>
    <td width="33%" valign="top">
      <h4>Billing</h4>
      Subscriptions and commerce on Stripe, with a webhook endpoint for provider events.
      <br><sub><code>services/billing-service</code></sub>
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h4>Event-driven</h4>
      Kafka publisher and subscriber library shared by the services, with per-service ACLs created by a one-shot <code>kafka-init</code>.
      <br><sub><code>packages/sdk/wildframe_events</code>, <code>scripts/kafka_init.py</code></sub>
    </td>
    <td valign="top">
      <h4>Moderation and DMCA</h4>
      Moderation queues and DMCA workflows in their own service.
      <br><sub><code>services/moderation-service</code></sub>
    </td>
    <td valign="top">
      <h4>Privacy</h4>
      Data-subject access requests (DSAR) in the user and analytics services, plus a shared compliance library.
      <br><sub><code>services/user-service</code>, <code>packages/sdk/wildframe_compliance</code></sub>
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h4>Search</h4>
      Elasticsearch-backed search, indexed from events.
      <br><sub><code>services/search-service</code></sub>
    </td>
    <td valign="top">
      <h4>Media pipeline</h4>
      A transcoding workflow driven by ffmpeg, with uploads handled by a separate service (S3-compatible storage; the dev default is a stub).
      <br><sub><code>services/media-pipeline</code>, <code>services/uploads-service</code></sub>
    </td>
    <td valign="top">
      <h4>Observability</h4>
      OpenTelemetry, Prometheus, Grafana, Loki and Jaeger in the local stack.
      <br><sub><code>packages/sdk/wildframe_observability</code>, <code>infrastructure/</code></sub>
    </td>
  </tr>
</table>

## Architecture

```mermaid
flowchart LR
    B([Browser]) -->|HTTPS| C[Caddy<br/>dev TLS]
    C --> W[Next.js web]
    C --> G[api-gateway]
    W --> G

    subgraph identity [Identity]
        AUTH[auth-service]
        USER[user-service]
    end
    subgraph catalog [Catalog and playback]
        CONTENT[content-service]
        STREAM[streaming-service]
        SEARCH[search-service]
        REC[recommendation-service]
    end
    subgraph commerce [Commerce]
        BILL[billing-service]
        CREATORS[creators-service]
    end
    subgraph pipeline [Creator pipeline]
        UPLOADS[uploads-service]
        MEDIA[media-pipeline]
        MOD[moderation-service]
    end
    subgraph platform [Platform]
        ADMIN[admin-service]
        ANALYTICS[analytics-service]
        NOTIFY[notification-service]
    end

    G --> identity
    G --> catalog
    G --> commerce
    G --> pipeline
    G --> platform

    identity & catalog & commerce & pipeline & platform --> PG[(Postgres<br/>one DB per service)]
    identity & catalog & commerce & pipeline & platform <--> K{{Kafka}}
    G --> R[(Redis)]
    SEARCH --> ES[(Elasticsearch)]
    UPLOADS -.-> S3[(S3-compatible storage)]

    identity & catalog & commerce & pipeline & platform -.-> OBS[OpenTelemetry<br/>Prometheus · Grafana · Loki · Jaeger]
```

Every service owns its database and talks to others only over HTTP or Kafka. Caddy is the only
container that publishes the app ports in the dev stack. Group-level arrows summarise the picture;
the per-service boundaries are in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Services

Host ports are published by the `caddy` container in `deployments/docker-compose.dev.yml` and serve **HTTPS only**.
Port `8000` is the gateway catch-all; `8001`-`8014` reach one service each.

| Port | Service | Responsibility |
|---:|---|---|
| 8000 | `api-gateway` | routing, proxying, rate limiting, privacy/age/ads/billing gateway concerns |
| 8001 | `auth-service` | authentication, JWT/JWKS, refresh lifecycle, privacy and age flows |
| 8002 | `user-service` | users, child accounts, privacy/DSAR and security state |
| 8003 | `content-service` | content metadata, ads, reviews, rights and jurisdiction policy |
| 8004 | `streaming-service` | playback, streaming, DRM, maturity and accessibility |
| 8005 | `search-service` | Elasticsearch search and event-driven indexing |
| 8006 | `admin-service` | admin actions, documents, processors, compliance and transfers |
| 8007 | `recommendation-service` | recommendations, catalog access, caching and events |
| 8008 | `billing-service` | subscriptions, commerce, Stripe, tiers, payouts and refunds |
| 8009 | `analytics-service` | tracking, analytics and DSAR |
| 8010 | `notification-service` | notification channels, templates and persistence |
| 8011 | `media-pipeline` | transcoding/media workflow and state machine |
| 8012 | `creators-service` | creator profiles, onboarding and payouts |
| 8013 | `moderation-service` | moderation queues and DMCA workflows |
| 8014 | `uploads-service` | upload lifecycle, storage and processing events |

Also published: web frontend `3000`, Prometheus `9090`, Loki `3100`, pgAdmin `5050` and Jaeger UI `16686` (all through Caddy);
Grafana `3001` (on `127.0.0.1`); Postgres `5432`.

## Quickstart

You need Docker with Compose v2, plus about 8 GB of free RAM. Full prerequisites are in
[`docs/QUICKSTART.md`](docs/QUICKSTART.md).

```bash
git clone https://github.com/shobhit727/Wildframe.git && cd Wildframe

# 1. Dev TLS certificates (never committed; also writes the Kafka TLS bundles)
bash scripts/generate-dev-certs.sh

# 2. Start the stack. kafka-init runs by itself and creates topics and ACLs.
docker compose -f deployments/docker-compose.dev.yml up --build -d
docker compose -f deployments/docker-compose.dev.yml ps

# 3. Create tables, then seed demo content (run on the host, against the published Postgres and gateway ports)
python scripts/init_schemas.py
WILDFRAME_DEMO_EMAIL=demo@wildframe.com WILDFRAME_DEMO_PASSWORD='<choose-a-strong-password>' python scripts/seed_demo.py

# 4. Check a real endpoint, not just /health
curl -sk https://localhost:8003/api/v1/content
```

Then open **<https://localhost:3000>** and accept the self-signed certificate warning.
First boot takes a few minutes while images build and pull.

<details>
<summary><b>Troubleshooting</b></summary>

<br>

- **Always use `curl -k` and `https://`.** The stack is TLS behind Caddy; plain `http://` answers `400`, and a `404` usually means the wrong host port.
- **`/health` proves little.** Services have returned 200 there while every real route returned 500. Probe a real route.
- **Run `generate-dev-certs.sh` before the first `up`.** If the certs did not exist when containers first mounted them, Kafka, Prometheus, Grafana or Caddy fail; generate them and recreate the containers.
- **Building 16 images at once can wedge a small machine.** Use `COMPOSE_PARALLEL_LIMIT=3 docker compose -f deployments/docker-compose.dev.yml up --build -d` and expect it to take a while.
- **Rebuilt but still seeing old code?** The layer cache and container reuse can both hide your change:

  ```bash
  docker compose -f deployments/docker-compose.dev.yml build --no-cache <service>
  docker compose -f deployments/docker-compose.dev.yml up -d --no-deps --force-recreate <service>

  ```
- **Kafka calls fail with `TOPIC_AUTHORIZATION_FAILED`?** Check `kafka-init` finished: `docker compose -f deployments/docker-compose.dev.yml logs kafka-init`.
- **Port 3000 is busy** while the stack runs because Caddy holds it for the `web` container.

More symptoms and first commands: AGENTS.md section 26.

</details>

## Repository layout

```text
services/        15 FastAPI services, each with its own Dockerfile, poetry.lock and tests
apps/web/        Next.js (App Router) frontend, Vitest unit tests, Playwright e2e
packages/sdk/    wildframe_auth, wildframe_events, wildframe_observability, wildframe_compliance
deployments/     docker-compose.dev.yml, the local stack
infrastructure/  Caddy, Helm charts, Terraform, database bootstrap SQL, Prometheus, Grafana, Loki
tests/           cross-service contract and integration tests
scripts/         certs, schema init, demo seed, Kafka init, verification helpers
docs/            architecture, development, deployment, operations, ADRs
PROJECT_MEMORY/  backlog, bugs, risks and technical debt
```

## Development and testing

Run a service's tests from **its own directory**; a repo-root `pytest services/` sweep shadows `app.*` imports.

```bash
# One backend service
cd services/auth-service && poetry install --with dev && pytest tests --asyncio-mode=auto

# Shared SDKs, contract tests (repo root)
pytest tests/contract -q

# Frontend: unit (Vitest) and end-to-end (Playwright)
cd apps/web && npx vitest run
cd apps/web && npx playwright test

# Integration tests need the compose stack running
scripts/test-integration.sh

# Lint (ruff 0.11.10, black 26.5.1). As CI runs it once #1227 lands; today CI checks services/ only
ruff check . && black --check .
```

Playwright specs mock the API, and a green CI run has coexisted with a broken app, so also drive the running stack
(see [`ONBOARDING.md`](ONBOARDING.md)). Commands and dated test counts live in
[`HOW_TO_RUN_TESTS.md`](HOW_TO_RUN_TESTS.md); they are not repeated here so they cannot go stale.

> [!NOTE]
> **Project status:** active development, not production-ready. Current state is in [`STATUS.md`](STATUS.md);
> what a human still owes is in [`oner-task.md`](oner-task.md).

## Documentation map

| Read this | For |
|---|---|
| [`AGENTS.md`](AGENTS.md) | engineering rules, conventions, testing and troubleshooting |
| [`ONBOARDING.md`](ONBOARDING.md) | the path through the repo and the traps that waste time |
| [`docs/QUICKSTART.md`](docs/QUICKSTART.md) | the full getting-started guide: ports, demo data, teardown |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | how the platform is structured |
| [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) | service-level development workflow |
| [`docs/TEST_GUIDE.md`](docs/TEST_GUIDE.md) · [`HOW_TO_RUN_TESTS.md`](HOW_TO_RUN_TESTS.md) | writing tests and running them |
| [`docs/DEPLOYMENT_GUIDE.md`](docs/DEPLOYMENT_GUIDE.md) · [`docs/OPERATIONS.md`](docs/OPERATIONS.md) | deployment architecture and operations |
| [`docs/INCIDENT_RESPONSE.md`](docs/INCIDENT_RESPONSE.md) · [`docs/templates/postmortem.md`](docs/templates/postmortem.md) | severity levels, escalation, incident commander, postmortem template |
| [`DOCS_INDEX.md`](DOCS_INDEX.md) · [`docs/INDEX.md`](docs/INDEX.md) | index of every document |
| [`STATUS.md`](STATUS.md) · [`oner-task.md`](oner-task.md) | current status and open human decisions |
| [`PROJECT_MEMORY/`](PROJECT_MEMORY/) | backlog, bugs, risks, technical debt |
| [`SECURITY.md`](SECURITY.md) | vulnerability reporting |

CI is defined in [`.github/workflows/ci-cd.yml`](.github/workflows/ci-cd.yml); that file, not prose, is the authority on what is checked.
Pushes to `main` and `develop` publish images to GHCR, and the workflow is wired to deploy to EKS when the AWS deploy role is configured; see
[`docs/DEPLOYMENT_GUIDE.md`](docs/DEPLOYMENT_GUIDE.md).

---

<div align="center">

**Security:** do not report vulnerabilities in public issues or pull requests; follow [`SECURITY.md`](SECURITY.md).
<br>
**Contributing:** read [`AGENTS.md`](AGENTS.md), branch as `fix/...`, `test/...` or `docs/...`, and open a PR with the evidence (AGENTS.md section 25).
<br>
**License:** proprietary, Wildframe Platform.

</div>
