# Database setup and local development configuration (P01-W01)

Status: P01-W01 foundation only. This document covers PostgreSQL, versioned
migrations, development-only synthetic identity and local Compose settings.
Production authentication, durable audit, role/approval workflows and project
lifecycle are **not** implemented in W01.

## Components

| Component | Version / choice |
| --- | --- |
| Python | 3.12 (existing backend baseline) |
| API | FastAPI (existing) |
| Database | PostgreSQL 16 (`postgres:16-alpine` in local Compose) |
| Driver | `psycopg[binary]==3.3.11` (pinned in `backend/requirements.txt`) |
| Migrations | Versioned SQL files in `backend/app/db/migrations/`, tracked in `schema_migrations` with SHA-256 checksums |
| Local runtime | Docker Compose (`docker-compose.yml`) |

Inherited AA008 Python requirements remain version ranges (tracked as
GAP-P00-02 / GAP-P01-01). The new driver dependency is pinned exactly.

## Safe local setup

1. Copy the template and choose a local-only password:

   ```bash
   cp .env.example .env
   ```

2. Edit `.env` (gitignored, never commit it):
   - Set `POSTGRES_PASSWORD` to a local-only value.
   - Update the password in `DATABASE_URL` to the same value.
   - Keep `APP_ENV=development`, `APP_MODE=synthetic_demo` and
     `DEV_SYNTHETIC_IDENTITY_ENABLED=true` only for local synthetic work.
   - Leave `LLM_API_KEY` empty for deterministic fallback.

3. Start PostgreSQL and check health:

   ```bash
   docker compose up -d postgres
   docker compose ps
   docker compose exec -T postgres pg_isready -U p26 -d p26
   ```

   `postgres` must report `healthy`.

4. Apply migrations from the host:

   ```bash
   cd backend
   ../.venv/Scripts/python.exe -m app.db.migrate   # Windows
   # or: ../.venv/bin/python -m app.db.migrate    # POSIX
   ```

   Reapplying is a no-op (`SKIPPED`). A changed checksum or an applied
   migration missing from the files is rejected with a non-zero exit code.

5. Optional: load the synthetic two-tenant fixture into the local database:

   ```bash
   docker compose exec -T postgres psql -U p26 -d p26 < backend/fixtures/w01_development_fixtures.sql
   ```

6. Run the backend. The Compose backend command applies migrations before
   starting Uvicorn:

   ```bash
   docker compose up -d --build backend
   ```

## Configuration

Defaults fail closed: unset `APP_ENV` behaves as `production`, and unset
`APP_MODE` behaves as `enterprise`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `APP_ENV` | `production` | `development`, `test`, `staging` or `production`. Only explicit `development` enables development-only features. |
| `APP_MODE` | `enterprise` | `enterprise` disables legacy anonymous AA008 endpoints. `synthetic_demo` enables them only with `APP_ENV=development`. |
| `DEV_SYNTHETIC_IDENTITY_ENABLED` | `false` | Enables the dev-only `X-Synthetic-User-Subject` header only with `APP_ENV=development`. Never production authentication. |
| `DATABASE_URL` | unset | PostgreSQL connection string. Missing value returns `503 DATABASE_NOT_CONFIGURED` on scoped project endpoints. |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` / `POSTGRES_PORT` | `p26` / required / `p26` / `5432` | Local Compose PostgreSQL settings. No password default is supplied. |
| `CRM_ALLOWED_ORIGINS`, `LLM_*` | inherited | Unchanged AA008 settings. |

Inside Compose the backend builds `DATABASE_URL` from the `POSTGRES_*` values;
the host-side `DATABASE_URL` is used for migrations and tests.

## Fail-closed behavior

- Legacy anonymous endpoints (`/api/scenarios`, `/api/migrations/analyze`,
  `/api/audit`) return `403 LEGACY_SYNTHETIC_DEMO_DISABLED` unless both
  `APP_ENV=development` and `APP_MODE=synthetic_demo` are set.
- The `X-Synthetic-User-Subject` header is rejected with
  `403 SYNTHETIC_IDENTITY_DISABLED` outside explicit development, even when
  `DEV_SYNTHETIC_IDENTITY_ENABLED=true`.
- Missing header in enabled development returns `401 AUTHENTICATION_REQUIRED`.
- Unknown subject returns `401 IDENTITY_NOT_FOUND`.
- Disabled membership returns `403 MEMBERSHIP_DISABLED`.
- User without membership returns `403 MEMBERSHIP_REQUIRED`.
- Multiple active memberships fail closed with `403 TENANT_SELECTION_REQUIRED`.
- No production authentication exists. Do not treat the synthetic header as
  authentication.

## Schema and constraints (migration 0001)

| Table | Scope | Key constraints |
| --- | --- | --- |
| `schema_migrations` | migration ledger | `version` PK, `checksum` |
| `tenants` | root tenant | unique `slug`, non-blank checks, `status` check |
| `users` | global identity subject | unique `subject`, non-blank checks |
| `memberships` | `tenant_id` | unique `(tenant_id, user_id)`, unique `(tenant_id, id)`, role check (`ADMIN/ANALYST/REVIEWER/OPERATOR`), status check (`ACTIVE/DISABLED`) |
| `projects` | `tenant_id` | unique `(tenant_id, external_id)`, unique `(tenant_id, id)`, composite FK `(tenant_id, created_by_membership_id)` -> `memberships(tenant_id, id)`, status check (`ACTIVE/ARCHIVED`), version check |
| `project_grants` | `tenant_id` + `project_id` | unique `(tenant_id, project_id, membership_id)`, composite FKs `(tenant_id, project_id)` -> `projects(tenant_id, id)` and `(tenant_id, membership_id)` -> `memberships(tenant_id, id)` |

Duplicate external project IDs are prevented within one tenant by
`projects_tenant_external_id_key` and allowed across tenants. W01 queries use
explicit `tenant_id` predicates in repositories plus the authenticated
membership scope. Composite foreign keys do not replace authorization or
scoped read predicates. Row level security (RLS) is not enabled.

## Migrations

- Files live in `backend/app/db/migrations/` and use `NNNN_snake_case.sql`.
- `schema_migrations` records version, checksum and apply time.
- The runner takes a transaction-scoped advisory lock, validates checksums,
  rejects applied migrations that are missing from disk, and applies each new
  migration in its own transaction.
- Add a new numbered SQL file for later work; never edit an applied file.

## Development-only identity and fixtures

`backend/fixtures/w01_development_fixtures.sql` creates two disjoint tenants
(`tenant-alpha`, `tenant-beta`), each with a project using external ID
`crm-migration-001`, plus active/disabled memberships and project grants.
All values are synthetic. Development subjects:

| Subject | Tenant | Membership |
| --- | --- | --- |
| `dev.analyst.alpha` | Tenant Alpha | active ANALYST |
| `dev.reviewer.alpha` | Tenant Alpha | active REVIEWER |
| `dev.analyst.beta` | Tenant Beta | active ANALYST |
| `dev.disabled.alpha` | Tenant Alpha | DISABLED |
| `dev.multi.tenant` | Alpha + Beta | active in both (fails closed) |
| `dev.no.membership` | none | no membership |

Send the header on local scoped API calls:

```bash
curl -H "X-Synthetic-User-Subject: dev.analyst.alpha" \
  http://127.0.0.1:8000/api/v1/projects
```

## Tests

From `backend/` with the local PostgreSQL service healthy:

```bash
# Accepted P00 regression tests only
../.venv/Scripts/python.exe -m pytest -q tests/test_migration_workflow.py tests/test_llm_service.py

# Full suite including real PostgreSQL integration tests
P01_TEST_DATABASE_URL='postgresql://p26:<local-password>@127.0.0.1:5432/p26' \
  ../.venv/Scripts/python.exe -m pytest -q
```

Database integration tests create and drop temporary databases from the base
URL, so that role needs `CREATEDB` (the Compose default user is a superuser).
SQLite and mocked databases are not used for persistence tests. If
`P01_TEST_DATABASE_URL` is unset, integration tests are skipped with a reason.

## W01 limits

- No production authentication, session or OIDC flow.
- No worker process or worker-isolation test; W01 covers API/service and
  database scoped paths only.
- No role/approval enforcement (W02), lifecycle/archive/durable audit (W03) or
  enterprise analysis integration (W04).
- Project grant rows are persisted with constraints; grant authorization
  enforcement belongs to W02.
