# Development Guide

Complete guide to developing for Wildframe: setup, conventions, implementation roadmap, and technical glossary.

## Table of Contents
1. [Development Setup](#development-setup)
2. [Development Workflow](#development-workflow)
3. [Code Conventions](#code-conventions)
4. [Testing](#testing)
5. [Implementation Roadmap](#implementation-roadmap)
6. [Technical Glossary](#technical-glossary)

---

## Development Setup

### Prerequisites
- Python 3.11+
- Node.js 18+
- PostgreSQL 14+
- Redis 7+
- Docker & Docker Compose

### Environment Setup

```bash
# Clone repository
git clone https://github.com/shobhit727/Wildframe.git
cd platform

# Install backend dependencies (pyproject.toml / Poetry)
pip install poetry && poetry install
# optional: pre-commit install   # (no .pre-commit-config.yaml provided yet)

# Install frontend dependencies
npm install

# Generate dev TLS certificates (never committed). Also emits the Kafka
# keystore/truststore PEM bundles and the two broker password files.
bash scripts/generate-dev-certs.sh

# Start development environment
docker compose -f deployments/docker-compose.dev.yml up -d

# Schemas are created by Alembic migrations (see "Database migrations" below);
# compose-smoke and scripts/init_schemas.py build them from the models for dev.

# Start frontend
npm run dev --workspace=apps/web

# Start backend services (in separate terminals)
cd services/auth-service && python -m uvicorn app.main:app --reload --port 8001
```

## Database migrations

Each database-backed service has its own Alembic history in
`services/<svc>/migrations/versions/` (`0001_baseline.py` is the schema the
models produced when Alembic was adopted). Run alembic from the service
directory with `DATABASE_URL` set; `migrations/env.py` takes the URL from the
service's settings and collects every declarative `Base` under `app.models`.

Change a model:

```bash
cd services/<svc>
export DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/<scratch_db>
alembic upgrade head                                   # bring the scratch DB to current
# edit app/models...
alembic revision --autogenerate -m "add content.rating" --rev-id 0002
# REVIEW the file: autogenerate misses renames, enum changes and data steps
alembic upgrade head && alembic check                  # applies, and no drift remains
alembic downgrade -1 && alembic upgrade head           # round trip
```

Rules: one revision per change; write a real `downgrade()`; use sequential ids
(`0002`, `0003`, ...); never edit a revision that has been merged. Additive
changes first (expand/contract), see the runbook.

Tests: `tests/test_migrations.py` (identical in every service) needs a
PostgreSQL via `TEST_DATABASE_URL` (CI provides one) and checks that
`upgrade head` equals `create_all`, that `alembic check` is clean, that
`stamp head` adopts a create_all database, that `downgrade base` and
`upgrade head` both work, and that drift detection can fail. CI also runs
`alembic check` per service in the Backend Test job.

An existing database built by `create_all`/`init_schemas.py` must be stamped
once: `alembic stamp 0001`. See `docs/runbooks/database-migrations.md`.

### Code of Conduct

We are committed to providing a welcoming and inclusive environment for all contributors.

---

## Development Workflow

### 1. Create Feature Branch
```bash
git checkout -b feature/description
```

### 2. Make Changes
Follow the code conventions below.

### 3. Test Your Changes
```bash
# Run tests
pytest services/auth-service/tests -v

# Run linting
black services/auth-service/app
isort services/auth-service/app
pylint services/auth-service/app
mypy services/auth-service/app

# Frontend tests
npm run test --workspace=apps/web
npm run lint --workspace=apps/web
```

### 4. Commit Your Changes
```bash
git add .
git commit -m "feat(auth-service): add user registration endpoint"
```

### 5. Push and Create Pull Request
```bash
git push origin feature/description
```

---

## Code Conventions

### Python (Backend)

#### Style
- Use Black for formatting (line length: 100)
- Use isort for imports
- Use type hints for all functions

#### Example
```python
"""Module docstring."""
from typing import Optional
from uuid import UUID
import logging

logger = logging.getLogger(__name__)


async def get_user(user_id: UUID) -> Optional[User]:
    """Get user by ID.
    
    Args:
        user_id: The user ID
    
    Returns:
        User if found, None otherwise
    """
    return await repository.get(user_id)
```

#### Naming Conventions
- Classes: `PascalCase` (e.g., `UserService`)
- Functions: `snake_case` (e.g., `get_user`)
- Constants: `UPPER_CASE` (e.g., `MAX_RETRY_ATTEMPTS`)
- Private: `_leading_underscore`

#### Structure
```python
# 1. Module docstring
# 2. Imports (stdlib, third-party, local)
# 3. Constants
# 4. Functions/Classes
# 5. Main block
```

### TypeScript (Frontend)

#### Style
- Use ESLint and Prettier
- Use strict TypeScript settings
- Use type hints for all functions

#### Example
```typescript
/**
 * Get user by ID
 * @param userId - The user ID
 * @returns User promise
 */
export async function getUser(userId: string): Promise<User | null> {
  return await api.get(`/users/${userId}`);
}
```

#### Naming Conventions
- Interfaces: `PascalCase`
- Functions: `camelCase`
- Constants: `UPPER_CASE`
- Components: `PascalCase`

### Database

#### Naming Conventions
- Tables: `snake_case` (e.g., `user_profiles`)
- Columns: `snake_case` (e.g., `created_at`)
- Indexes: `idx_table_columns` (e.g., `idx_users_email`)

#### Standards
- Use UUID for primary keys
- Include `created_at` and `updated_at` timestamps
- Use `is_active` for soft deletes
- Add indexes for foreign keys and frequently queried columns

### Git Commits

#### Message Format
```
<type>(<scope>): <subject>

<body>

<footer>
```

#### Example
```
feat(auth): implement JWT token refresh

- Add refresh token endpoint
- Implement token rotation
- Add rate limiting

Fixes #123
```

#### Commit Types
- `feat:` New feature
- `fix:` Bug fix
- `docs:` Documentation
- `style:` Code style
- `refactor:` Code refactoring
- `perf:` Performance improvement
- `test:` Test addition
- `ci:` CI/CD changes

---

## Testing

### Backend Testing
```bash
# Unit tests (per service)
pytest services/auth-service/tests -v

# Coverage
pytest services/auth-service/tests --cov=app --cov-report=html

# Specific test
pytest services/auth-service/tests -v -k "test_register_success"

# All 15 services + SDK
for svc in services/*/; do
  (cd "$svc" && pytest tests --asyncio-mode=auto) || exit 1
done
```

### Integration Tests
```bash
# Live-stack integration suite (needs compose stack up; ~12 min, 110 tests)
poetry run pytest tests/integration -q
```

### Contract Tests
```bash
# Route drift detection (frontend-to-backend)
pytest tests/contract -q
```

### Frontend Testing
```bash
cd apps/web

# Unit tests (Vitest)
npm run test

# Watch mode
npm run test:watch

# Coverage
npm run test:coverage

# E2E tests (Playwright) - needs dev server running
npm run dev              # Terminal 1
npx playwright test      # Terminal 2

# CI E2E command
npx playwright test --reporter=github
```

### Test Structure

| Layer | Tool | Where |
|---|---|---|
| Backend unit | pytest + pytest-asyncio | `services/*/tests/` |
| HTTP client | httpx (ASGITransport) | In-process app testing |
| Mocking | unittest.mock, pytest-mock | Stub external dependencies |
| Coverage | pytest-cov | Line + branch coverage, 85% CI floor (`COVERAGE_FLOOR`) |
| Frontend unit | Vitest | `apps/web/src/**/__tests__/` (colocated) |
| Frontend component | Vitest + Testing Library | `apps/web/src/components/**/__tests__/` |
| Frontend E2E | Playwright | `apps/web/e2e/` |

### Playwright E2E Tests

**Test Suites:** 10 spec files (`apps/web/e2e/`)
- `auth.spec.ts` — login, signup, protected-route redirects
- `home.spec.ts`, `browse.spec.ts` — landing and catalogue
- `watch.spec.ts` — playback: movie, series, seasons/episodes
- `account.spec.ts`, `my-list.spec.ts` — account and My List
- `billing.spec.ts` — subscription page
- `creator.spec.ts` — creator pages
- `admin.spec.ts` — admin console and its sub-routes

**Run locally:**
```bash
# Terminal 1: Start the frontend dev server
npm run dev

# Terminal 2: Run Playwright tests
npx playwright install --with-deps chromium   # first run only
npx playwright test
```

**Run in CI:**
```bash
npx playwright test --reporter=github
```

**Configuration:** `playwright.config.ts`
- Base URL: `https://localhost:3000` (HTTPS with self-signed certs)
- Single browser: Chromium (CI), multi-browser locally
- Web server: Starts `npm run dev` automatically
- Dev TLS material is produced by `scripts/generate-dev-certs.sh`, which the
  config invokes automatically
- HTTPS errors ignored (self-signed certs)
- Timeout: 300s for web server startup

**Test count:** **122 tests across 10 spec files**, covering **15 routes**.
The `frontend-e2e` CI job is **blocking**.

### Vitest Unit/Component Tests

```bash
npm run test            # vitest — 866 tests across 46 files
npm run test:coverage   # vitest --coverage
```

Coverage target: 70%+ on `src/components/` and `src/hooks/`.

### Test Naming Convention
```python
def test_function_with_condition_returns_expected_result():
    """Test naming convention for clarity."""
    # Arrange
    expected = ...
    
    # Act
    result = function_under_test()
    
    # Assert
    assert result == expected
```

### Pull Request Description
```markdown
## Description
Brief description of changes

## Changes
- Change 1
- Change 2

## Testing
- [ ] Unit tests added
- [ ] Integration tests added
- [ ] E2E tests added (if UI changes)
- [ ] Manual testing done

## Related Issues
Fixes #123

## Checklist
- [ ] Code follows conventions
- [ ] Tests pass
- [ ] No console errors
- [ ] Documentation updated
```

---

## Performance Guidelines

### Backend
- API endpoints: < 100ms (p95)
- Database queries: < 50ms
- Cache hit rate: > 80%
- Error rate: < 0.1%

### Frontend
- Page load: < 3s
- First Contentful Paint: < 1.5s
- Time to Interactive: < 3s
- Cumulative Layout Shift: < 0.1

---

## Security Guidelines

### Code Review
- All code must be reviewed before merging
- Security review for any auth/payment code
- Dependency scanning for vulnerabilities

### Secrets
- Never commit secrets or API keys
- Use environment variables
- Use `.env.example` for documentation
- Rotate secrets regularly

### Dependencies
```bash
# Check for vulnerabilities
npm audit
safety check  # Python

# Update dependencies
npm update
pip list --outdated
```

---

## Implementation Roadmap

### Phase 1: Foundation (Weeks 1-2) ✅
- [x] Terraform infrastructure
- [x] Docker Compose setup
- [x] GitHub Actions CI/CD
- [x] Kubernetes manifests
- [x] Monitoring stack (Prometheus, Grafana, Loki, Jaeger)

### Phase 2: Core Services (Weeks 3-6)
- [x] Auth Service (core complete)
- [ ] Auth Service (routes remaining)
- [ ] User Service
- [ ] Content Service
- [ ] Streaming Service
- [ ] Search Service
- [ ] API Gateway

### Phase 3: Business Logic (Weeks 7-10)
- [ ] Billing Service
- [ ] Recommendation Engine
- [ ] Analytics Service
- [ ] Notification Service
- [ ] Admin Service

### Phase 4: Media Pipeline (Weeks 11-12)
- [ ] Video transcoding
- [ ] HLS packaging
- [ ] DASH packaging
- [ ] CDN integration

### Phase 4: Frontend (Weeks 13-14)
- [ ] Next.js project
- [ ] Component library
- [ ] Video player
- [ ] Content browsing
- [ ] Admin dashboard

### Phase 6: Deployment & Operations (Weeks 15-16)
- [ ] Kubernetes manifests
- [ ] Helm charts
- [ ] Deployment procedures
- [ ] Operational runbooks

### Phase 7: Testing & Quality (Ongoing)
- [x] Unit tests
- [x] Integration tests
- [x] E2E tests
- [ ] Load testing
- [ ] Code quality

### Phase 8: Security (Ongoing)
- [ ] OAuth2 integration
- [ ] MFA support
- [ ] Data encryption
- [ ] Security audit

### Phase 9: Optimization & Scaling (Ongoing)
- [ ] Performance tuning
- [ ] Database optimization
- [ ] Caching strategy
- [ ] Cost optimization

---

## Troubleshooting

### Database Connection Failed
```bash
# Check PostgreSQL
docker compose -f deployments/docker-compose.dev.yml ps postgres
docker compose -f deployments/docker-compose.dev.yml logs postgres

# Check connection
PGPASSWORD=wildframe_dev_password psql -h localhost -p 5432 -U wildframe -d auth_db
```

## Quick Local Setup Checklist

Add this checklist for quick reference of immediate local actions.

- [ ] Read core docs and README

```bash
sed -n '1,200p' README.md
sed -n '1,200p' docs/DOCUMENTATION_GUIDE.md
```

- [ ] Start local infra with Docker Compose

```bash
docker compose -f deployments/docker-compose.dev.yml up --build
```

- [ ] Resolve Docker layer/blob error (if encountered)

```bash
docker info
docker system df
docker compose -f deployments/docker-compose.dev.yml ps --all
docker compose -f deployments/docker-compose.dev.yml logs --tail=100
```

Do not use `docker system prune -a --volumes` as a generic fix: it can remove
unused images and volumes across unrelated Compose projects, including local
database data. If diagnostics point specifically to stale build cache, review
the impact before running the interactive `docker builder prune`. Remove a
project volume only after confirming its owner and that its data can be lost.

The dev Kafka listener at `kafka:29092` requires SASL_SSL. Use the shared event
publisher/subscriber or pass the configured `KAFKA_SECURITY_PROTOCOL`, SASL
credentials, and TLS context to direct Kafka clients. Backend `/health` checks
do not prove background consumers connected; confirm the consumer-started log.
The auth, search, and user services have direct consumers; their current
implementations read those environment settings. The isolated first-run stack
verified these consumers joined their groups. `recommendation-service` still
logs authorization errors for billing subscription topics it subscribes to;
the missing grants are tracked in issue #893. A healthy
`/health` response does not prove that every service schema or background
consumer is ready.

- [ ] Bring up `admin-service` and verify health

```bash
docker compose -f deployments/docker-compose.dev.yml up --build admin-service
curl -sk https://localhost:8006/health   # -k: the dev cert is self-signed
```

- [ ] Run unit tests (project-wide)

```bash
# The supported way — works from any clone, any machine:
for svc in services/*/; do
  (cd "$svc" && PYTHONPATH="$PWD" pytest tests --asyncio-mode=auto) || exit 1
done
```

> ⚠️ **These four root helper scripts are broken and are being kept only
> until their owner fixes them.** They are shell files, not documentation, so
> this audit did not edit them (see the report). Verified 2026-10-14:
>
> | Script | Defect |
> |---|---|
> | `run_tests.sh` | hardcodes `PROJECT_ROOT="/home/phoenix/Desktop/wildframe"`; covers only 4 services |
> | `run_all_tests.sh` | same hardcoded path; names 5 service directories that do not exist (`services/search`, `services/recommendation`, `services/billing`, `services/analytics`, `services/notification` — the real names are `search-service`, `recommendation-service`, `billing-service`, `analytics-service`, `notification-service`); runs `app/tests` where the tests live in `tests/` |
> | `start_services.sh` | hardcoded path |
> | `backend-quickstart.sh` | hardcoded path; claims "14 containers" |
>
> **Use the documented commands instead — they work on any machine.** The
> scripts would need `$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)`, the
> pattern `scripts/generate-dev-certs.sh` already uses.

```bash
./run_tests.sh    # broken — see above
```

- [ ] Open and inspect service code you want to work on

```bash
ls -la services
code .
rg "uvicorn|FastAPI|if __name__ == \"__main__\"" -S --hidden || true
```

_Saved from session: May 27, 2026_

### Port Already in Use
```bash
# Find and kill process
lsof -i :8000
kill -9 <PID>
```

### Redis Connection Failed
```bash
# Check Redis
redis-cli ping

# Clear Redis
redis-cli FLUSHDB
```

### Docker Issues
```bash
# Clean up
docker compose -f deployments/docker-compose.dev.yml down -v
docker system prune

# Rebuild
docker compose -f deployments/docker-compose.dev.yml up --build
```

> **Use `docker compose` (v2), never `docker-compose` (v1).** Only the v2
> plugin is installed. There is also **no root `docker-compose.yml`** — the
> `-f deployments/docker-compose.dev.yml` is required, not optional.

---

## Technical Glossary

### Architectural Concepts

**Microservices**: Independent, loosely coupled services that own their data and communicate via APIs or events.

**Clean Architecture**: Layered architecture (API → Services → Domain → Infrastructure) with clear separation of concerns.

**Event-Driven Architecture**: Services communicate asynchronously through events rather than direct API calls.

**Database per Service**: Each microservice owns an independent PostgreSQL database instead of sharing one.

### Technology Terms

**FastAPI**: Modern Python web framework with automatic API documentation, type hints, async/await, and dependency injection.

**SQLAlchemy 2.0**: Python ORM with async support for database access.

**PostgreSQL**: Enterprise-grade relational database with ACID compliance, JSON types, and full-text search.

**Redis**: In-memory cache and session store for rate limiting, caching, and pub/sub messaging.

**Kafka**: Event streaming platform with topics, partitions, and consumer groups.

**Elasticsearch**: Full-text search engine with tokenization, stemming, faceted search, and aggregations.

**Kubernetes (K8s)**: Container orchestration managing pods, deployments, services, and auto-scaling.

### Security Terms

**JWT (JSON Web Token)**: Stateless token containing claims (user ID, email, roles), signed by server.
- **Access Token**: Short-lived (15 min)
- **Refresh Token**: Long-lived (7 days)

**Bcrypt**: Password hashing algorithm with configurable cost factor and salt.

**Rate Limiting**: Restricting request count to prevent abuse using sliding window algorithm.

**Correlation ID**: Unique identifier tracking a request through all services and logs.

### DevOps Terms

**Docker**: Container technology creating consistent environments from development to production.

**Kubernetes**: Manages containerized applications with deployments, auto-scaling, and rolling updates.

**Helm**: Package manager for Kubernetes using charts, releases, and values.

**Terraform**: Infrastructure as Code for AWS managing resources, variables, and state.

**GitHub Actions**: CI/CD platform for automated testing, building, and deploying.

### Database Terms

**Transaction**: Group of queries executed atomically with ACID guarantees.

**Index**: Data structure accelerating query lookups (B-tree, GiST, Partial).

**Connection Pool**: Reused database connections reducing overhead.

**Migration**: Schema change applied incrementally (planned via Alembic; not yet implemented in this repo — see docs/OPERATIONS.md).

### Monitoring & Observability Terms

**Metrics**: Numerical measurements over time (latency, throughput, error rate, p95/p99).

**Logging**: Recording application events with structured JSON format and centralized collection.

**Tracing**: Tracking request flow across services (spans, traces, instrumentation).

**Alerting**: Automated notifications when metrics exceed thresholds.

### Application Terms

**Session**: User state for request duration stored in Redis or database.

**Token Refresh**: Obtaining new access token using refresh token for enhanced security.

**Rate Limiter**: Sliding window algorithm preventing abuse per-user, per-IP, per-endpoint.

**Watchlist**: User's saved content list for later viewing stored in PostgreSQL.

### Video Streaming Terms

**Adaptive Bitrate Streaming**: Dynamically adjusting video quality based on connection (HLS, DASH).

**Bitrate**: Data rate of video (240p: 500 kbps, 4K: 15000 kbps).

**Transcode**: Converting video to multiple resolutions/codecs (H.264, VP9, AV1).

---

**Last Updated**: September 7, 2026