## Project 26 — P01-W01 (R01-01) W01 evidence summary

**Scope:** tenant, membership and scoped project foundation only. W02–W04 not started.
**Repository:** `https://github.com/FDE-Projects-Infocreon/Project-26---Enterprise-Data-Migration-Transformation-Intelligence-Platform` (branch `main`).
**Authorization reference:** owner instruction message dated 2026-12-25 (P00 ACCEPTED; P01 implementation AUTHORIZED WITH BOUNDED CONDITIONS; W01–W04 in sequence; W01 requested). No discussion URL supplied.
**Baseline / P01 start SHA:** `6a70681e9390c8b7a0c9784db7b9ed798716dcb5` / `309b67f6dfa6f4ff5d802d1cf3a514e60c0602ea`.
**Tested and committed revision:** validated as working tree on `309b67f6dfa6f4ff5d802d1cf3a514e60c0602ea`; committed without runtime changes as `2ba9cbb4f8363f8ad383df2405bcb662642904dd` and pushed to `main` on 2026-12-25.

### Implemented

- PostgreSQL 16 Compose service (`postgres:16-alpine`) with health check and `DATABASE_URL`; password required from gitignored local `.env`.
- New pinned dependency `psycopg[binary]==3.3.11`; inherited AA008 ranges tracked in GAP-P01-01/GAP-P00-02.
- Versioned SQL migration runner: `backend/app/db/migrate.py` plus `0001_tenant_membership_project_foundation.sql`; SHA-256 checksums, advisory lock, transactional apply, repeat is `SKIPPED`, changed/missing applied migration rejected.
- Schema: `tenants`, `users`, `memberships`, `projects`, `project_grants` with tenant scope, `UNIQUE (tenant_id, external_id)`, composite FKs for tenant/project/membership integrity.
- Explicit development-only synthetic identity (`X-Synthetic-User-Subject`) that fails closed outside `APP_ENV=development` + `DEV_SYNTHETIC_IDENTITY_ENABLED=true`; no production authentication claim. Missing/unknown identity, disabled membership, no membership and multi-tenant ambiguity are denied.
- Scoped project repository with explicit `tenant_id`/`id` predicates and minimal API: `GET/POST /api/v1/projects`, `GET /api/v1/projects/{project_id}`.
- D3 boundary: legacy anonymous AA008 endpoints work only with `APP_ENV=development` + `APP_MODE=synthetic_demo`; disabled otherwise with `403 LEGACY_SYNTHETIC_DEMO_DISABLED`. `run_migration(..., record_legacy_audit=False)` keeps enterprise analysis out of global `AUDIT_LOG` and preserves deterministic outputs.
- Stable error body `{error:{code,message,correlation_id}}`; missing `DATABASE_URL` returns `503 DATABASE_NOT_CONFIGURED`.
- Two-tenant fixture with identical external ID `crm-migration-001` in `backend/fixtures/w01_development_fixtures.sql`.
- Docs: `docs/DATABASE_SETUP.md`; gap rows GAP-P01-01..04; customer questions CQ-P01-01..04.

### Commands and results (actual)

Environment: Windows 11 Git Bash, Python 3.12.10, Docker 29.10.1, Compose v5.8.1, PostgreSQL 16.16 (`postgres:16-alpine`, digest `sha256:e7642ac3e515e24afb33f63eb6a21f3326e4c0ae6110129f5ef206ee48502c93`), date 2026-12-25.

| Command | Exit | Result |
| --- | --- | --- |
| `docker compose config -q` | 0 | valid |
| `docker compose up -d postgres` / `ps` / `pg_isready` | 0 | postgres healthy |
| `python -m app.db.migrate` on clean DB (twice) | 0 / 0 | APPLIED then SKIPPED; 6 tables, 32 constraints |
| `python -m pytest -q tests/test_migration_workflow.py tests/test_llm_service.py` | 0 | 33 passed (P00 regression) |
| `P01_TEST_DATABASE_URL=... python -m pytest -q` | 0 | 63 passed (33 P00 + 30 W01, real PostgreSQL, 0 skipped) |
| `docker compose up -d --build backend` + live curl smoke | 0 | backend healthy; tenant isolation 200/404/403/401 observed |

### Validation status

- W01 checks **PASS**: clean/repeat/reject migration, Compose health, project create/retrieve, same external ID across tenants, per-tenant list, cross-tenant direct ID 404, composite FK mismatch rejection, identity fail-closed, disabled membership denied, missing `DATABASE_URL` 503, legacy/enterprise boundary.
- **V01-01 PARTIAL:** W01 create/read/list and database scope validated; export/mutate/enqueue, role grants and worker bypass are not implemented in W01.
- **V01-02/V01-03/V01-04 NOT_RUN:** W02–W04 not authorized in W01.
- **UI SKIP:** no frontend/UI changes in W01.
- **Known limits:** no production authentication/OIDC; no worker process or worker isolation test; grant authorization deferred to W02; multi-tenant user fails closed (`TENANT_SELECTION_REQUIRED`).

**Commit / push:** `2ba9cbb4f8363f8ad383df2405bcb662642904dd` (`feat(p01-w01): add tenant, membership and scoped project foundation`) pushed to `fde` `main` as `309b67f..2ba9cbb`; remote `main` verified at the same SHA. A follow-up docs commit records this push and adds no runtime changes.

Evidence index: `docs/phase-evidence/P01/P01_W01_REPORT.md`, `validation/P01_W01_VALIDATION_RESULTS.csv`, `logs/`, `source/instructions_sha256.txt`.
