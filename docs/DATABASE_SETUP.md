# Database setup and local development configuration (P01 complete)

Status: P01-W01..W04 backend foundation plus minimum role-first frontend workspace.
This document covers PostgreSQL, versioned migrations 0001-0004,
development-only synthetic identity, local Compose settings, project grants and
reviewer independence (W02), durable project lifecycle and audit history (W03),
the project-scoped advisory workflow entry point (W04), and the workspace UI.
Production authentication is **not** implemented.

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

## P01 backend workspace (W02–W04)

Migration `0002_project_workflow_approval_audit.sql` adds archive fields,
`workflow_runs`, `mapping_drafts`, `approvals` and append-only `audit_events`.

| Work item | Backend behavior |
| --- | --- |
| W02 grants and reviewer independence | Every workspace action resolves the tenant and an explicit `project_grants` row for the membership. Missing assignment returns `403 PROJECT_ASSIGNMENT_REQUIRED`; ADMIN does not bypass it. ANALYST (`ANALYST` membership and grant roles) creates advisory runs and mapping drafts, then submits the authored draft to `IN_REVIEW`. REVIEWER (`REVIEWER` role and grant) decides only submitted drafts and cannot decide their own draft (`403 SELF_APPROVAL_FORBIDDEN`). OPERATOR and ADMIN cannot approve. |
| W03 lifecycle and durable audit | `POST /api/v1/projects/{project_id}/archive` and `.../reopen` require ADMIN membership and ADMIN project grant. Archive blocks new analysis, draft and approval actions with `409 PROJECT_ARCHIVED`; approved evidence and audit history stay readable. `GET /api/v1/projects/{project_id}/summary` returns scoped state counts. Audit events are written in PostgreSQL and cannot be updated or deleted. |
| W04 advisory compatibility | `POST /api/v1/projects/{project_id}/analyses` runs the accepted five-agent workflow behind `app/services/advisory.py`, persists scoped evidence and returns the unchanged `MigrationResult` shape. The legacy development demo entry point uses the same service. Project-scoped runs never enter the legacy in-memory `AUDIT_LOG`. |
| P01 workspace UI | `frontend/src/ProjectWorkspace.tsx` is the default React/TypeScript view. It lists and selects projects, displays identity/state/summary, role-aware actions, create/archive/reopen with required reasons, reviewer decisions bound to artifact digests, project audit history and explicit denied/loading/empty/error states. The legacy AA008 demo is preserved separately in `LegacyApp.tsx`. |

Migration `0003_authorization_integrity_guards.sql` adds composite identity
foreign keys for draft author, approver and audit actor; approval binding to
the exact draft artifact digest and author; immutable workflow, approval and
finalized-draft guards; terminal draft transition guards; and active-project
insert guards. Migration `0004_mapping_submission_review_workflow.sql` adds
the explicit `IN_REVIEW` submission state and database guards for the
`DRAFT -> IN_REVIEW -> APPROVED or REJECTED` lifecycle. After 0004 the schema
has 10 tables, 77 constraints and 8 triggers.

Workspace endpoints (all require the development identity header in local mode):

| Method and path | Role / rule |
| --- | --- |
| `GET /api/v1/me` | Resolved development identity, active membership and tenant-scoped project grants |
| `GET /api/v1/scenarios` | Authenticated scoped access to the three accepted P00 seed scenarios for the workspace |
| `POST /api/v1/projects/{project_id}/analyses` | ANALYST; writes `workflow_runs` evidence and an audit event |
| `GET /api/v1/projects/{project_id}/analyses` | Any explicit project grant |
| `GET /api/v1/projects/{project_id}/analyses/{workflow_id}` | Any explicit project grant; scoped lookup |
| `POST /api/v1/projects/{project_id}/mapping-drafts` | ANALYST; creates draft from stored `workflow_id` |
| `GET /api/v1/projects/{project_id}/mapping-drafts` | Any explicit project grant |
| `GET /api/v1/projects/{project_id}/mapping-drafts/{draft_id}` | Any explicit project grant |
| `POST /api/v1/projects/{project_id}/mapping-drafts/{draft_id}/submit` | ANALYST who authored the draft; moves `DRAFT` to `IN_REVIEW` (repeat -> `409 MAPPING_ALREADY_SUBMITTED`) |
| `POST /api/v1/projects/{project_id}/mapping-drafts/{draft_id}/approvals` | REVIEWER, different user from draft author, draft must be `IN_REVIEW` (`409 MAPPING_NOT_IN_REVIEW` otherwise); request must include current `artifact_sha256` (stale digest -> `409 STALE_MAPPING_ARTIFACT`) |
| `GET /api/v1/projects/{project_id}/audit` | Any explicit project grant |
| `GET /api/v1/projects/{project_id}/summary` | Any explicit project grant |
| `POST /api/v1/projects/{project_id}/archive` | ADMIN with ADMIN project grant; active project only; non-blank `reason` required (`422` otherwise) |
| `POST /api/v1/projects/{project_id}/reopen` | ADMIN with ADMIN project grant; archived project only; non-blank `reason` required (`422` otherwise) |

Audit metadata stores references, counts, statuses and redacted reasons only.
Secret-key values and secret-looking text are replaced with `[REDACTED]`.

## Frontend workspace setup

From `frontend/`:

```bash
npm ci
npm run dev
```

Open `http://127.0.0.1:5173`. The default view is the P01 project workspace.
The API base uses `/api/v1` through the Vite proxy. In local development use
`APP_ENV=development`, `APP_MODE=synthetic_demo` and
`DEV_SYNTHETIC_IDENTITY_ENABLED=true` in `.env` so the legacy AA008 demo stays
available separately. The workspace's role controls are navigation aids only;
the backend denies unauthorized actions.

## Limits

- No production authentication, session or OIDC flow (CQ-P01-01 remains open).
- No multi-tenant user selection flow; multiple active memberships fail closed
  (CQ-P01-04 remains open).
- No worker process or worker-isolation test; scoped API/service and database
  paths are covered, not a background worker (GAP-P01-03).
- No export endpoint exists in P01; export isolation is deferred to P08 per
  inherited gap IG-06.
- Legacy database rows created by W01 remain readable; the archive consistency
  constraint applies to all rows.
- The P01 workspace is a minimum functional shell, not a full application
  redesign.

## P02 connector and snapshot storage (migration 0005)

Migration `0005_connector_snapshots.sql` adds three tables: `connector_connections`
(non-secret config, environment secret reference, immutable endpoint identity),
`connector_snapshots` (immutable versioned manifests with schema/content/manifest
hashes) and `acquisition_jobs` (bounded ingestion status, progress, cancellation
and sanitized error). After 0005 the schema has 13 tables, 113 constraints and
13 triggers. Snapshot rows are immutable through a database trigger; new
connections/snapshots/jobs are rejected for archived projects.

Connection workspace endpoints (development identity header required):

| Method and path | Role / rule |
| --- | --- |
| `GET /api/v1/connectors/capabilities` | Capability registry, deny list and limits |
| `POST /api/v1/projects/{project_id}/connections` | ANALYST; validates connector type/direction, non-secret config, secret reference, endpoint allowlist and TLS policy |
| `GET /api/v1/projects/{project_id}/connections` | Any explicit project grant |
| `GET /api/v1/projects/{project_id}/connections/{connection_id}` | Any explicit project grant |
| `POST /api/v1/projects/{project_id}/connections/{connection_id}/test` | ANALYST; sanitized read-only health |
| `POST /api/v1/projects/{project_id}/connections/{connection_id}/discover` | ANALYST; CSV/XLSX/PostgreSQL catalog metadata; XLSX requires worksheet option |
| `POST /api/v1/projects/{project_id}/connections/{connection_id}/acquisitions` | ANALYST; creates a bounded acquisition job (`202`); unsupported capabilities fail closed |
| `POST /api/v1/projects/{project_id}/acquisitions/{job_id}/run` | ANALYST; runs chunked ingestion, records progress, completes, cancels or fails safely |
| `POST /api/v1/projects/{project_id}/acquisitions/{job_id}/cancel` | ANALYST; requests chunk-boundary cancellation |
| `GET /api/v1/projects/{project_id}/acquisitions/{job_id}` | Any explicit project grant; job progress/status |
| `GET /api/v1/projects/{project_id}/snapshots` | Any explicit project grant; immutable snapshot history |
| `GET /api/v1/projects/{project_id}/snapshots/{snapshot_id}` | Any explicit project grant; manifest and hashes |
| `GET /api/v1/projects/{project_id}/snapshots/{snapshot_id}/preview` | Any explicit project grant; bounded sanitized preview page |

P02 configuration (optional local/test values; defaults fail closed):

| Variable | Default | Purpose |
| --- | --- | --- |
| `P02_FIXTURE_DIR` | `backend/fixtures/p02` | Approved synthetic file fixture directory |
| `P02_APPROVED_ENDPOINTS` | empty (deny all) | Comma-separated `host:port` allowlist for PostgreSQL connections |
| `P02_ALLOW_PRIVATE_ENDPOINTS` | `false` | Allows private/loopback addresses only for explicit local synthetic development; metadata/link-local always blocked |
| `P02_REQUIRE_TLS` | `false` | When true, rejects `sslmode` `disable`/`prefer` |
| `P02_SECRET_SOURCE`, `P02_SECRET_DESTINATION` | unset | Example environment variables referenced as `env:P02_SECRET_SOURCE` / `env:P02_SECRET_DESTINATION`; never stored in the database |
| `P02_MAX_FILE_BYTES` / `P02_MAX_ROWS` / `P02_MAX_COLUMNS` / `P02_CHUNK_ROWS` | 50 MB / 100,000 / 200 / 500 | Bounded file ingestion limits |
| `P02_MAX_ZIP_ENTRIES` / `P02_MAX_UNCOMPRESSED_BYTES` / `P02_MAX_COMPRESSION_RATIO` | 200 / 200 MB / 100 | XLSX archive-bomb limits |
| `P02_MAX_TABLES` / `P02_PREVIEW_ROWS` / `P02_MAX_PAGE_SIZE` | 10 / 10 / 50 | PostgreSQL snapshot selection and sanitized preview bounds |

No production credentials, customer data or production endpoints are configured
or authorized. Read-only PostgreSQL roles need only `CONNECT`, schema `USAGE`
and `SELECT` on approved tables.
