# Project 26 — P01-W01 (R01-01) Tenant, membership and scoped project foundation

Report status: **W01 IMPLEMENTATION AND VALIDATION COMPLETE — COMMITTED AND
PUSHED FOR OWNER REVIEW.** Validation ran on the working tree based on
`309b67f6dfa6f4ff5d802d1cf3a514e60c0602ea`. After validation, by owner
instruction dated 2026-12-25, the tested files were committed unchanged as
`2ba9cbb4f8363f8ad383df2405bcb662642904dd` and pushed to the FDE Project 26
repository `main`; see section 10. W02, W03 and W04 were not started. The
accepted deterministic five-agent workflow and its P00 outcomes are preserved.

## 1. Authorization and inputs

| Field | Value |
| --- | --- |
| Phase / work item | P01-W01 · R01-01 · validation V01-01 (W01 portion only) |
| Prepared | 2026-12-25 (local workstation) |
| Authorization discussion reference | Owner instruction message for Project 26, P01-W01 implementation, dated 2026-12-25 (local thread; no GitHub discussion URL supplied): P01 Initial Assessment **ACCEPTED**; P01 Implementation **AUTHORIZED WITH BOUNDED CONDITIONS**; W01–W04 authorized in published sequence; W01 only requested. |
| Repository | `https://github.com/abhay-coder-infocreon/AA008-CRM-Data-Migration-Mapping-Intelligence` |
| Target repository (post-validation push) | `https://github.com/FDE-Projects-Infocreon/Project-26---Enterprise-Data-Migration-Transformation-Intelligence-Platform` (`fde` remote, branch `main`) |
| Authorized application baseline | `6a70681e9390c8b7a0c9784db7b9ed798716dcb5` |
| P01 starting revision | `309b67f6dfa6f4ff5d802d1cf3a514e60c0602ea` (`main`, verified before edits) |
| Starting branch | `main` |
| Starting working tree | Clean tracked tree; untracked `P001/` and `md_files/` instruction/input folders present and preserved untouched |
| P00 evidence snapshot used | Accepted phase-specific `docs/phase-evidence/P00/repomix/repomix-output.xml` (SHA-256 `324916d0657f519343c91ca9314dfce1bea5e2caba5e36cd878598be04ae2b17`), not the repository-root Repomix |
| Local instruction hashes | `docs/phase-evidence/P01/source/instructions_sha256.txt` (no approved instructions repository URL/SHA was supplied) |
| Instructions read | Product Bible; Set 01 baseline/decisions/operating decisions; Set 02 architecture, domain/data, connector, AI and UI contracts; `P01_Feeder.md`; Set 03 invariants, repository, security and gap/UI guardrails; Set 04 execution protocol, evidence templates and `P01_Validation.md`; P00 evidence and API contract |
| Final tested revision | Validated as working tree based on `309b67f6dfa6f4ff5d802d1cf3a514e60c0602ea`; committed unchanged as `2ba9cbb4f8363f8ad383df2405bcb662642904dd` |

No destructive reset was performed. Existing user work and untracked input
folders are unchanged.

## 2. Implementation summary

Implemented only the W01 foundation:

1. **Configuration and dependencies** — `backend/app/config.py` reads
   `APP_ENV`, `APP_MODE`, `DEV_SYNTHETIC_IDENTITY_ENABLED` and `DATABASE_URL`
   from the environment. Defaults fail closed (`production`, `enterprise`,
   synthetic identity off). New dependency `psycopg[binary]==3.3.11` is pinned
   exactly in `backend/requirements.txt`; inherited AA008 ranges are unchanged
   and tracked in GAP-P01-01 / GAP-P00-02.
2. **Database driver and connection** — `backend/app/db/connection.py` opens
   PostgreSQL connections with timeouts and `dict_row`; missing `DATABASE_URL`
   raises a configuration error handled in the API dependency.
3. **Versioned migration mechanism** — `backend/app/db/migrate.py` and
   `backend/app/db/migrations/0001_tenant_membership_project_foundation.sql`.
   The runner uses a transaction-scoped advisory lock, records version and
   SHA-256 checksum in `schema_migrations`, applies each pending migration in
   its own transaction, skips already applied files, rejects changed checksums
   for applied migrations and rejects applied migrations missing from disk.
   CLI: `python -m app.db.migrate`.
4. **Local Compose PostgreSQL** — `docker-compose.yml` adds
   `postgres:16-alpine` with `pg_isready` health check, loopback port binding
   (`127.0.0.1`) and a named volume. `POSTGRES_PASSWORD` is required from a
   gitignored local `.env`; no password default is committed. Backend receives
   `DATABASE_URL`, `APP_ENV`, `APP_MODE` and `DEV_SYNTHETIC_IDENTITY_ENABLED`
   and runs migrations before Uvicorn.
5. **Schema and constraints** — `tenants`, `users`, `memberships`, `projects`,
   `project_grants` with tenant scope on all scoped tables, project scope on
   `project_grants`, unique `(tenant_id, external_id)`, and composite foreign
   keys for tenant/project/membership integrity (details in section 3).
6. **Development-only synthetic identity** — `backend/app/identity/development.py`.
   The caller-supplied `X-Synthetic-User-Subject` header is accepted only when
   `APP_ENV=development` **and** `DEV_SYNTHETIC_IDENTITY_ENABLED=true`. It is
   never production authentication. Outside that environment it fails closed:
   header supplied -> `403 SYNTHETIC_IDENTITY_DISABLED`; no header ->
   `401 AUTHENTICATION_REQUIRED`. Enabled development resolves a stored user
   and active membership against PostgreSQL. Missing header -> `401
   AUTHENTICATION_REQUIRED`; unknown subject -> `401 IDENTITY_NOT_FOUND`;
   disabled membership -> `403 MEMBERSHIP_DISABLED`; no membership -> `403
   MEMBERSHIP_REQUIRED`; multiple active tenant memberships ->
   `403 TENANT_SELECTION_REQUIRED` (fail closed).
7. **Scope context** — `backend/app/scope/context.py` provides immutable
   `ScopeContext(tenant_id, membership_id, user_id, role, project_id)` built
   from the resolved membership, never from a caller-supplied tenant header.
8. **Scoped repositories** — `backend/app/repositories/projects.py`:
   `ProjectRepository.list_for_scope` (`WHERE tenant_id = %s` for both count
   and select), `get_for_scope` (`WHERE tenant_id = %s AND id = %s`),
   `create` (tenant and creator membership from scope only), and
   `ProjectGrantRepository.list_for_project` (`WHERE tenant_id = %s AND
   project_id = %s`). Parameterized SQL only.
9. **Minimal scoped project API** — `backend/app/routes/project_routes.py`:
   `GET /api/v1/projects` (bounded pagination `limit` 1..100, `offset >= 0`),
   `POST /api/v1/projects` (201; duplicate external ID in tenant -> `409
   PROJECT_EXTERNAL_ID_CONFLICT`), `GET /api/v1/projects/{project_id}`
   (cross-tenant or missing -> `404 PROJECT_NOT_FOUND`). Stable error body
   `{"error":{"code","message","correlation_id"}}` with `X-Correlation-ID`
   response header (`backend/app/main.py`, `backend/app/errors.py`). Missing
   `DATABASE_URL` on scoped endpoints -> `503 DATABASE_NOT_CONFIGURED`.
10. **Legacy D3 boundary** — `backend/app/routes/migration_routes.py` gates
    `/api/scenarios`, `/api/migrations/analyze` and `/api/audit` behind
    `APP_ENV=development` + `APP_MODE=synthetic_demo`; otherwise `403
    LEGACY_SYNTHETIC_DEMO_DISABLED`. `run_migration` in
    `backend/app/services/orchestrators/migration_orchestrator.py` accepts
    `record_legacy_audit: bool = True`. The legacy demo route keeps P00
    behavior. Enterprise callers pass `False`, so enterprise workflow records
    never enter global `AUDIT_LOG`; the deterministic graph and result fields
    are unchanged (compared in tests). W04 integration was not implemented.
11. **Two disjoint fixtures** —
    `backend/fixtures/w01_development_fixtures.sql` creates Tenant Alpha and
    Tenant Beta, both with project external ID `crm-migration-001`, plus
    active, disabled, multi-tenant and no-membership synthetic subjects and
    project grants.
12. **Tests and documentation** — 30 new tests in
    `backend/tests/test_w01_*.py` using real PostgreSQL (temporary databases
    created/dropped from the configured server); `backend/tests/conftest.py`
    keeps accepted P00 tests deterministic; `docs/DATABASE_SETUP.md` documents
    setup and safe local configuration. GAP register, Customer Validation
    Queue and `docs/REPO_LINKAGE.md` updated.

## 3. Database schema and migration summary

Migration file:
`backend/app/db/migrations/0001_tenant_membership_project_foundation.sql`
(SHA-256 `5728b4af7d109c11a45a23f2290967fcd6dbb8e9da217eaaecdc02dbc5e96818`).

| Table | Scope columns | Main constraints |
| --- | --- | --- |
| `schema_migrations` (runner-owned) | migration ledger | `version` PK, `checksum` NOT NULL, `applied_at` |
| `tenants` | root | `tenants_slug_key UNIQUE (slug)`, non-blank checks, `status IN ('ACTIVE','DISABLED')` |
| `users` | global identity subject | `users_subject_key UNIQUE (subject)`, non-blank checks |
| `memberships` | `tenant_id` | `memberships_tenant_user_key UNIQUE (tenant_id, user_id)`, `memberships_tenant_id_id_key UNIQUE (tenant_id, id)`, `role IN ('ADMIN','ANALYST','REVIEWER','OPERATOR')`, `status IN ('ACTIVE','DISABLED')`, FK `tenant_id -> tenants(id)`, FK `user_id -> users(id)` |
| `projects` | `tenant_id` | `projects_tenant_external_id_key UNIQUE (tenant_id, external_id)`, `projects_tenant_id_id_key UNIQUE (tenant_id, id)`, `status IN ('ACTIVE','ARCHIVED')`, `version >= 1`, composite FK `(tenant_id, created_by_membership_id) -> memberships(tenant_id, id)` |
| `project_grants` | `tenant_id`, `project_id` | `project_grants_tenant_project_membership_key UNIQUE (tenant_id, project_id, membership_id)`, `grant_role` check, composite FK `(tenant_id, project_id) -> projects(tenant_id, id)`, composite FK `(tenant_id, membership_id) -> memberships(tenant_id, id)` |

UUID primary keys use `gen_random_uuid()`. Duplicate external project IDs are
blocked within one tenant and allowed across tenants. Composite foreign keys
prevent mismatched tenant/project/membership inserts; they do not replace
authorization or explicit repository predicates. RLS was not introduced
(optional and not required by the approved instructions).

## 4. Actual commands, environment and results

Environment: Windows 11, Git Bash (`git` on `main`), Python 3.12.10 in local
`.venv`, FastAPI 0.115.14, LangGraph 1.3.6, psycopg / psycopg-binary 3.3.11,
pytest 8.4.2, Docker 29.10.1, Docker Compose v5.8.1, PostgreSQL 16.16 on
`x86_64-pc-linux-musl` from `postgres:16-alpine` (digest
`sha256:e7642ac3e515e24afb33f63eb6a21f3326e4c0ae6110129f5ef206ee48502c93`).
Full resolved Python versions: `logs/pip-freeze.txt`. A gitignored local
`.env` with a synthetic local-only database password was used; it is not part
of the repository or evidence.

| Step | Actual command (from repository root unless noted) | Exit | Evidence |
| --- | --- | --- | --- |
| Dependency install | `python -m venv .venv`; `.venv/Scripts/python.exe -m pip install -r backend/requirements.txt`; `-m pip install "psycopg[binary]==3.3.11"` | 0 | `logs/pip-freeze.txt` |
| Compose config | `docker compose config -q` | 0 | `logs/compose-postgres.log` |
| PostgreSQL startup | `docker compose up -d postgres`; `docker compose ps`; `docker compose exec -T postgres pg_isready -U p26 -d p26` | 0 | `logs/compose-postgres.log` — `Up ... (healthy)`, `accepting connections` |
| PostgreSQL version | `docker compose exec -T postgres psql -U p26 -d p26 -tAc "SELECT version();"` | 0 | `logs/compose-postgres.log` — PostgreSQL 16.16 |
| Clean migration CLI | New database `p26_w01_evidence`; `cd backend && DATABASE_URL=... ../.venv/Scripts/python.exe -m app.db.migrate` | 0 | `logs/migration-cli.log` — `APPLIED 0001_tenant_membership_project_foundation ...`; 6 tables, 32 constraints |
| Repeat migration CLI | Same command on the same database | 0 | `logs/migration-cli.log` — `SKIPPED 0001_tenant_membership_project_foundation ...` |
| P00 regression | `cd backend && ../.venv/Scripts/python.exe -m pytest -q tests/test_migration_workflow.py tests/test_llm_service.py` | 0 | `logs/pytest-p00-regression.log` — 33 passed, 1 warning |
| Full W01 + PostgreSQL suite | `cd backend && P01_TEST_DATABASE_URL='postgresql://p26:<local-only-password>@127.0.0.1:5432/p26' ../.venv/Scripts/python.exe -m pytest -q` | 0 | `logs/pytest-p01-full.log` — 63 passed, 1 warning, 0 skipped |
| Compose backend smoke | `docker compose up -d --build backend`; `docker compose ps`; `docker compose logs backend`; `curl http://127.0.0.1:8000/health` | 0 | `logs/compose-live-smoke.log` — backend and postgres healthy; migration `SKIPPED`; health HTTP 200 |
| Live isolation smoke | Seeded local p26 fixture via Compose psql; curl `/api/scenarios`, `/api/v1/projects` for alpha/beta, cross-tenant direct ID, disabled membership, missing header | 0 | `logs/compose-live-smoke.log` — scenarios 200; alpha list 2 records (200); beta list 1 record (200); cross-tenant ID 404 `PROJECT_NOT_FOUND`; disabled membership 403 `MEMBERSHIP_DISABLED`; missing header 401 `AUTHENTICATION_REQUIRED` |

Local `.env` password was supplied only via environment/gitignored file and is
not recorded in evidence. No real customer data, secrets or raw sensitive
payloads were used.

## 5. Positive and negative tenant isolation results

- **Positive:** Tenant Alpha and Tenant Beta each have a project with external
  ID `crm-migration-001`; both exist. Alpha lists 2 projects and sees only its
  tenant ID; Beta lists 1 project and sees only its tenant ID. Alpha creates
  and retrieves its own project; Beta creates the same new external ID in its
  own tenant.
- **Negative:** Duplicate external ID in one tenant fails
  `projects_tenant_external_id_key` / HTTP 409. Alpha requesting Beta's project
  UUID receives 404 `PROJECT_NOT_FOUND` without Beta data. Mismatched tenant
  project/membership inserts fail composite foreign keys
  (`project_grants_project_fk`, `project_grants_membership_fk`,
  `projects_created_by_membership_fk`). Disabled membership denied 403.
  Missing/unknown/multi-tenant identity denied. Non-development environments
  reject the synthetic header 403 even when the flag is true.

## 6. Failed, skipped, NOT_RUN and PARTIAL checks

- **Failed:** none in the executed W01 and P00 test runs.
- **Skipped:** none in the full run (`63 passed`, 0 skipped). When
  `P01_TEST_DATABASE_URL` is absent, PostgreSQL integration tests skip with a
  reason; SQLite or mocks are not accepted substitutes.
- **PARTIAL — V01-01:** W01 validates create/read/list scope and PostgreSQL
  constraints. Export, mutate, enqueue, role-grant enforcement and worker
  bypass are not implemented in W01; record as PARTIAL until later authorized
  work (GAP-P01-03). Worker isolation is explicitly not claimed.
- **NOT_RUN — V01-02/V01-03/V01-04:** W02 role/approval, W03 lifecycle/durable
  audit and W04 AA008 enterprise integration are not authorized in W01.
  P00 deterministic regression is preserved and tested.
- **SKIP — UI/UI-UX reference check:** no frontend or UI changes in W01; no
  role journey or screenshot claim is made. Role workspace UI belongs to later
  authorized work.
- **NOT_RUN — production authentication:** no production authentication or
  OIDC exists; local synthetic identity is development-only. CQ-P01-01 asks for
  the production identity decision.

## 7. Security and isolation limitations

- Development-only `X-Synthetic-User-Subject` is not production
  authentication and fails closed outside explicit development. No session,
  OIDC or production authentication is implemented.
- No production deployment, TLS, secret manager, backup/restore drill or
  customer data handling was performed; W01 is local synthetic only.
- Tenant/project isolation relies on explicit repository predicates plus
  authenticated membership scope and composite FK constraints. RLS is not
  enabled. All new queries are parameterized.
- Project grant rows are stored and constrained, but grant authorization and
  role/approval separation are W02 scope and not enforced yet.
- Multiple active tenant memberships fail closed with
  `TENANT_SELECTION_REQUIRED`; no tenant selection flow exists (CQ-P01-04).
- No durable audit or lifecycle transition exists (W03). The legacy in-memory
  `AUDIT_LOG` remains for the synthetic demo only; enterprise analysis is kept
  out of it by the `record_legacy_audit=False` boundary.
- No worker process exists; worker bypass is not tested and no worker isolation
  claim is made.
- External project ID uniqueness is exact and case-sensitive per tenant; policy
  confirmation is CQ-P01-03.
- Inherited AA008 dependencies remain version ranges; only the new driver is
  pinned exactly (GAP-P01-01, inherited GAP-P00-02).

## 8. Outgoing changes and evidence

Changed files (implementation/docs):

- Modified: `.env.example`, `backend/app/main.py`,
  `backend/app/routes/migration_routes.py`,
  `backend/app/services/orchestrators/migration_orchestrator.py`,
  `backend/requirements.txt`, `docker-compose.yml`, `docs/REPO_LINKAGE.md`,
  `docs/gap-analysis/GAP_REGISTER.csv`.
- New runtime/database files: `backend/app/config.py`,
  `backend/app/db/__init__.py`, `backend/app/db/connection.py`,
  `backend/app/db/migrate.py`,
  `backend/app/db/migrations/0001_tenant_membership_project_foundation.sql`,
  `backend/app/dependencies.py`, `backend/app/errors.py`,
  `backend/app/identity/__init__.py`,
  `backend/app/identity/development.py`,
  `backend/app/repositories/__init__.py`,
  `backend/app/repositories/projects.py`,
  `backend/app/routes/project_routes.py`, `backend/app/scope/__init__.py`,
  `backend/app/scope/context.py`.
- New fixtures/tests: `backend/fixtures/w01_development_fixtures.sql`,
  `backend/tests/conftest.py`,
  `backend/tests/test_w01_legacy_boundary.py`,
  `backend/tests/test_w01_migrations.py`,
  `backend/tests/test_w01_projects_api.py`.
- New docs/evidence: `docs/DATABASE_SETUP.md`,
  `docs/Customer_Validation_Queue/P01_Business_Questions.md`,
  `docs/phase-evidence/P01/**`.

No frontend source was changed. No W02/W03/W04 files or workflows were added.

Evidence: `P01_W01_VALIDATION_RESULTS.csv`, `P01_W01_GITHUB_COMMENT.md`,
`logs/`, `source/instructions_sha256.txt`, `P01_EVIDENCE_MANIFEST.csv`,
`SHA256SUMS`. Gap records: GAP-P01-01..04. Customer questions: CQ-P01-01..04.

## 9. Handoff

- **Current revision:** `2ba9cbb4f8363f8ad383df2405bcb662642904dd` on `main`
  (the validated working tree committed unchanged). Pushed to the FDE Project 26
  repository on 2026-12-25; see section 10.
- **Commit message used:** `feat(p01-w01): add tenant, membership and
  scoped project foundation`
- **Stop condition:** W01 only. Waiting for owner review and required owner
  approval before any W02 work.

## 10. Post-validation commit and push record

- **Owner instruction:** push to `https://github.com/FDE-Projects-Infocreon/Project-26---Enterprise-Data-Migration-Transformation-Intelligence-Platform.git` and provide the GitHub comment text, 2026-12-25.
- **Commit:** `2ba9cbb4f8363f8ad383df2405bcb662642904dd` — `feat(p01-w01): add tenant, membership and scoped project foundation` (45 W01 implementation, test, documentation and evidence files).
- **Excluded from commit:** preserved untracked `P001/` and `md_files/`, and gitignored local `.env`.
- **Push result:** `309b67f..2ba9cbb  main -> main` to `fde`; remote `main` verified at `2ba9cbb4f8363f8ad383df2405bcb662642904dd` via GitHub API. Log: `logs/git-push.txt`.
- **Tested revision equivalence:** no runtime or test file changed after the recorded validation runs; only this handoff/evidence record was added in a follow-up docs commit.
- **Evidence hashes:** `P01_EVIDENCE_MANIFEST.csv` and `SHA256SUMS` were regenerated after this record was added.

## 11. Review evidence reconciliation (2026-12-25)

Prepared in response to owner review comments. This section adds evidence only;
no runtime or test file changed. W02–W04 code was not added in this update.

| Item | Result |
| --- | --- |
| Exact tested commit | `2ba9cbb4f8363f8ad383df2405bcb662642904dd` (clean `git archive` extracted to a temporary directory outside the workspace) |
| Test re-execution at tested commit | `python -m pytest -q` (full backend suite, real PostgreSQL 16.16): **63 passed**, 0 skipped, exit 0; log `logs/pytest-p01-full-at-tested-commit.log` |
| Tested-source relationship | P01 start `309b67f` -> implementation commit `2ba9cbb` (45 files, all W01 work) -> evidence-only commit `1a78058` (docs/evidence only; runtime/test diff empty); log `logs/source-reconciliation.log` |
| Fresh Repomix for tested source | `repomix/repomix-output.xml`, generated from the clean archive of `2ba9cbb` with `repomix@1.19.0`; SHA-256 `1a5584ac4bc0e800491700d54a868b265e53b4c70bb5ed3271a9954367c053ff`; 263,478 bytes; 64 files included of 135 tracked; coverage manifest `repomix/P01_REPOMIX_MANIFEST.csv` |
| Repomix security exclusion | `.env.example` matched the include pattern but Repomix's security check flagged and excluded it; it contains placeholders only and was verified separately (SHA-256 `1343e443be690c1d30140a161a7a1ca4ef99a75903c8bd82fce5eb5204422da2`) |
| Gap register | GAP-P01-01..04 updated with tested commit `2ba9cbb`, Repomix hash `1a5584ac...` and new evidence references |
| Repository accessibility | FDE Project 26 repository is private; the connected account has write permission only and cannot change visibility or add collaborators. Owner action pending: publish the repository or add the reviewer. No public URL exists yet. |
| Review response document | `docs/phase-evidence/P01/P01_REVIEW_RESPONSE.md` |
