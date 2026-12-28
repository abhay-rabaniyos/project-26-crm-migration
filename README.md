# Project 26 — Enterprise Data Migration and Transformation Intelligence Platform

Project 26 is the current application built on the accepted AA008 CRM mapping intelligence baseline. It adds a PostgreSQL foundation with tenant and project scope, explicit membership and project grants, reviewer independence, governed project lifecycle, persistent workflow evidence, append-only project audit history, a role-first project workspace, and P02 read-only connector contracts with immutable snapshot acquisition.

The application is advisory. It recommends and explains CRM schema mappings. It does not write CRM records or execute a migration.

## Repository and evidence linkage

| Item | Reference |
| --- | --- |
| Public application repository | https://github.com/abhay-rabaniyos/project-26-crm-migration |
| Public review and evidence repository | https://github.com/abhay-rabaniyos/project-26-review-evidence |
| Accepted AA008 baseline | `6a70681e9390c8b7a0c9784db7b9ed798716dcb5` |
| P01 starting revision | `309b67f6dfa6f4ff5d802d1cf3a514e60c0602ea` |
| P00 baseline report | `docs/phase-evidence/P00/P00_BASELINE_REPORT.md` |
| P01 completion report | `docs/phase-evidence/P01/P01_COMPLETION_REPORT.md` |
| P02 completion report | `docs/phase-evidence/P02/P02_COMPLETION_REPORT.md` |
| P02 decisions and provenance | `docs/phase-evidence/P02/P02_DECISION_DISPOSITIONS_AND_PROVENANCE.md` |
| Validation results | `docs/phase-evidence/P01/validation/P01_COMPLETION_VALIDATION_RESULTS.csv` |
| Gap register | `docs/gap-analysis/GAP_REGISTER.csv` |
| Owner questions | `docs/Customer_Validation_Queue/P01_Business_Questions.md`; `docs/Customer_Validation_Queue/P02_Business_Questions.md` |
| Database setup | `docs/DATABASE_SETUP.md` |

The organization Project 26 repository remains the place for phase instructions, discussions, authorization, review submissions and acceptance decisions.

## Inherited AA008 provenance

The accepted AA008 five-agent workflow is preserved. The original domain-agent rules, mapping authority, validation and controlled LLM boundaries remain unchanged:

```text
Schema JSON and optional samples/aliases
  -> validate and build run-scoped context
  -> Schema Analyzer
  -> Field Mapping
  -> Transformation Planner
  -> Validator
  -> Migration Decision
  -> deterministic route
  -> controlled LLM presentation
  -> explanation and evidence
```

The inherited deterministic rules and routes remain in force:

- Exact normalized field name plus compatible type -> `DIRECT_MAP`.
- Configured alias plus compatible type -> `DIRECT_MAP`.
- Supported declared-type conversion -> `TRANSFORM`.
- No source match plus target default -> `DEFAULT`.
- Optional target without a source -> `UNMAPPED`.
- Ambiguous or unsafe mapping -> `REVIEW`.
- Unresolved required target or failed required conversion -> `BLOCKED`.
- Decisions route to `READY_CONTINUE`, `HUMAN_REVIEW` or `REQUIRED_FIELD_RESOLUTION`.
- The controlled LLM summarizes deterministic evidence and never changes status, mappings, route or validation.

The legacy AA008 demo UI and anonymous demo endpoints remain available only in local development when `APP_ENV=development` and `APP_MODE=synthetic_demo`. Enterprise project evidence never uses the legacy in-memory `AUDIT_LOG`.

The original AA008 cloud deployment is provenance only. It is not a validated deployment of the current Project 26 application.

## Current architecture

| Area | Implementation |
| --- | --- |
| Database | PostgreSQL 16 with versioned SQL migrations `0001` to `0010` and a SHA-256 checksum ledger. |
| Backend | Python 3.12, FastAPI, Pydantic, psycopg 3 and the accepted LangGraph advisory workflow. |
| Frontend | React, TypeScript and Vite. Includes the P01 project workspace and the separate legacy AA008 demo view. |
| Identity | Development-only synthetic identity header `X-Synthetic-User-Subject`. Production authentication is not implemented. |
| Tenant scope | Every scoped query applies the resolved `tenant_id`. Project resources also apply `project_id`. |
| Authorization | Explicit `project_grants` row required for every project action. ADMIN does not bypass assignment. |
| Review submission | ANALYST authors create a `DRAFT` and submit it to `IN_REVIEW`. REVIEWER with a different user identity then approves or rejects the submitted draft. Decisions before submission, self-approval and duplicate decisions are denied. |
| Lifecycle | ADMIN with ADMIN project grant archives and reopens projects with a required reason. Archived projects block new work and keep evidence readable. |
| Persistent evidence | `workflow_runs`, `mapping_drafts`, `approvals` and `audit_events` are stored in PostgreSQL. |
| Audit | Project-scoped append-only PostgreSQL audit history. Secret values are redacted. Legacy global audit stays separate. |
| P01 workspace | Project list and selection, scoped summary, role-aware navigation, analysis and draft actions, reviewer decisions, lifecycle actions, project creation, audit history and explicit denied states. |
| P05 semantic assistance | Opt-in bounded adapter sends minimized schema metadata only. Suggestions are advisory and stored separately from mapping versions. Provider disabled by default. |
| P05 mapping approval | Immutable maker-checker approval bound to the exact mapping version, artifact digest, schema snapshots and policy versions. New versions, schema drift or policy changes make approval stale. |
| P06 identity registries | Project-scoped typed composite source keys and deterministic target identity keys. Repeated keys map to one identity without merging rows; competing keys and invalid parts are held. |
| P06 dependency plans | Declared target foreign keys only, deterministic parent-before-child order with provenance, row-level resolution through scoped registries, orphan holds, and validated nullable self-reference cycle strategy. |
| P06 Dependencies screen | Read-only project-scoped evidence view for registries, ordered plan, edges, resolved relations and identity exception queue. |

### Database schema summary

Migration `0001_tenant_membership_project_foundation.sql` creates `tenants`, `users`, `memberships`, `projects`, `project_grants` and the migration ledger.

Migration `0002_project_workflow_approval_audit.sql` adds archive fields and constraints, plus `workflow_runs`, `mapping_drafts`, `approvals` and append-only `audit_events`.

Migration `0003_authorization_integrity_guards.sql` adds:

- Identity consistency foreign keys for draft authors, approvers and audit actors.
- Approval binding to the exact draft artifact digest and author.
- Immutable workflow runs, approvals and finalized drafts.
- Terminal draft state guards.
- Database guards that reject new work when the owning project is archived.

Migration `0004_mapping_submission_review_workflow.sql` adds the explicit `IN_REVIEW` state. The database guards allow only `DRAFT -> IN_REVIEW -> APPROVED or REJECTED`, and approvals require a draft in `IN_REVIEW`.

After all four migrations, PostgreSQL has 10 public tables, 77 constraints and 8 application triggers.

## PostgreSQL setup and migrations

1. Copy `.env.example` to `.env` and set a local-only password. `.env` is gitignored and must never be committed.
2. Start PostgreSQL:

   ```bash
   docker compose up -d postgres
   docker compose ps
   ```

3. Apply migrations from `backend/`:

   ```bash
   cd backend
   ../.venv/Scripts/python.exe -m app.db.migrate
   ```

   A clean database applies `0001`, `0002` and `0003`. Repeating the command skips all applied migrations. A changed checksum or a missing applied migration fails closed.

4. Optional local synthetic fixtures:

   ```bash
   docker compose exec -T postgres psql -U p26 -d p26 < backend/fixtures/w01_development_fixtures.sql
   ```

5. Run backend:

   ```bash
   docker compose up -d --build backend
   ```

   Compose applies migrations before starting Uvicorn.

## Development-only identity configuration

Defaults fail closed. Unset `APP_ENV` behaves as `production`; unset `APP_MODE` behaves as `enterprise`.

| Variable | Purpose |
| --- | --- |
| `APP_ENV` | `development` enables local-only capabilities. `production`, `staging` and `test` reject synthetic identity. |
| `APP_MODE` | `enterprise` keeps legacy anonymous AA008 endpoints disabled. `synthetic_demo` enables them only with `APP_ENV=development`. |
| `DEV_SYNTHETIC_IDENTITY_ENABLED` | Must be `true` for the synthetic header in development. |
| `DATABASE_URL` | PostgreSQL connection string. Scoped API returns `503 DATABASE_NOT_CONFIGURED` if missing. |
| `CRM_ALLOWED_ORIGINS` | Browser origins allowed by CORS. |
| `LLM_*` | Optional inherited controlled LLM settings. Without a key, deterministic fallback is used. |

The header `X-Synthetic-User-Subject` selects a seeded synthetic user. It is a development fixture mechanism, not production authentication.

Synthetic fixture identities include:

| Subject | Role and scope |
| --- | --- |
| `dev.analyst.alpha` | ANALYST in Tenant Alpha; ANALYST grant on Alpha project 001. |
| `dev.reviewer.alpha` | REVIEWER in Tenant Alpha; REVIEWER grants on Alpha projects 001 and 002. |
| `dev.admin.alpha` | ADMIN in Tenant Alpha; ADMIN grant on Alpha project 001. |
| `dev.admin.unassigned.alpha` | ADMIN in Tenant Alpha with no project grant. Denied by default. |
| `dev.operator.alpha` | OPERATOR in Tenant Alpha; OPERATOR grant on Alpha project 001. |
| `dev.analyst.beta` | ANALYST in Tenant Beta; own Beta project with the same `crm-migration-001` external ID. |
| `dev.multi.tenant` | Active memberships in two tenants; fails closed with `TENANT_SELECTION_REQUIRED`. |
| `dev.disabled.alpha` | Disabled membership; denied. |

## Roles, grants and lifecycle

Every project action resolves the tenant-scoped project, active membership and explicit `project_grants` row.

| Action | Membership role and project grant |
| --- | --- |
| Read summary, analyses, drafts and audit | Any explicit project grant |
| Create advisory analysis and mapping draft | `ANALYST` membership and `ANALYST` grant on an active project |
| Approve or reject a draft | `REVIEWER` membership and `REVIEWER` grant; user must differ from draft author; artifact SHA-256 must match |
| Archive or reopen project | `ADMIN` membership and `ADMIN` grant with a required reason |
| Project create | Existing approved endpoint allows an active tenant membership; the new project needs an explicit grant before workspace actions |

Additional behavior:

- Missing project grant returns `403 PROJECT_ASSIGNMENT_REQUIRED`. ADMIN does not bypass this rule.
- Archived projects reject new analyses, drafts and reviewer decisions with `409 PROJECT_ARCHIVED`.
- Approved/rejected drafts are final. Workflow evidence and approvals are immutable.
- Cross-tenant project IDs return `404 PROJECT_NOT_FOUND` and do not disclose project data.
- Project list is tenant-scoped. Summary, analyses, drafts and audit require an explicit grant.
- Reviewers can approve another user's draft only with the exact artifact digest. A stale digest returns `409 STALE_MAPPING_ARTIFACT`.

## Running the application locally

### Backend

```bash
cd backend
../.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

For local frontend work, set `APP_ENV=development`, `APP_MODE=synthetic_demo` and `DEV_SYNTHETIC_IDENTITY_ENABLED=true` in `.env`. The project workspace uses `/api/v1` endpoints; the legacy demo uses `/api`, `/api/scenarios`, `/api/audit`.

### Frontend

```bash
cd frontend
npm ci
npm run dev
```

Open `http://127.0.0.1:5173`. The default view is the P01 project workspace. Use the sidebar to switch synthetic development identities, select projects, run analyses, create drafts, review drafts as a different reviewer, archive/reopen as admin, view project audit, create a project, or open the separate legacy AA008 advisory demo.

The frontend does not replace server authorization. Controls reflect the resolved role and grant, and backend checks remain authoritative.

## Validation

Environment used for the P01 completion validation: Windows 11, Git Bash, Python 3.12.10, Node 20.20.0, npm 10.8.2, PostgreSQL 16.16, `postgres:16-alpine`, real local Compose database.

### Backend tests

```bash
set -a
source .env
set +a
cd backend
P01_TEST_DATABASE_URL="$DATABASE_URL" ../.venv/Scripts/python.exe -m pytest -q
```

Recorded result at the P01 completion tested revision (`0cb1818`): **97 passed**, 1 nonblocking Starlette/AnyIO deprecation warning.

P00 regression files:

```bash
cd backend
../.venv/Scripts/python.exe -m pytest -q tests/test_migration_workflow.py tests/test_llm_service.py
```

Recorded result: **33 passed**, 1 warning.

### Frontend build

```bash
cd frontend
npm run build
```

Recorded result: production build succeeded with TypeScript `tsc` and Vite 8.4.1.

### Additional validation scripts

```bash
# Actual API process restart against real PostgreSQL
set -a; source .env; set +a
.venv/Scripts/python.exe docs/phase-evidence/P01/scripts/p01_restart_validation.py

# Role-based browser walkthrough and API-UI parity
# Requires playwright-core and a local Chrome executable.
set -a; source .env; set +a
PLAYWRIGHT_CORE="<path-to-playwright-core>" \
  .venv/Scripts/python.exe docs/phase-evidence/P01/scripts/p01_ui_validation.py
```

Evidence logs, screenshots, validation CSV files, restart JSON, UI walkthrough JSON and Repomix coverage are published in the review evidence repository.

## Validation summary for P01

| Validation | Status | Summary |
| --- | --- | --- |
| V01-01 tenant/project isolation | PARTIAL | Tenant, project, list/read, direct-ID and mutation isolation validated. Worker isolation not run because no worker exists. Export endpoint not implemented; export remains deferred to P08 (IG-06). |
| V01-02 authorization and reviewer independence | PASS | Explicit grants, ADMIN non-bypass, role separation, self-approval denial, stale artifact denial, concurrent approval protection, identity/membership constraints and immutable evidence validated. |
| V01-03 lifecycle, persistence and workspace | PASS | Create/archive/reopen, required reasons, concurrency, archived-work denial, actual API process restart, project summary/audit and role-based workspace validated. |
| V01-04 AA008 intelligence preservation | PASS | All 9 P00 baseline scenarios reconciled (3 seeded scenarios plus 6 sample fixtures), legacy compatibility preserved, scoped persistent evidence validated. |

## P05 semantic assistance and mapping approval

Migration `0008_p05_semantic_approval.sql` adds append-only
`semantic_suggestion_runs`, `semantic_suggestions` and `mapping_approvals`.
The provider is disabled by default and only the controlled synthetic provider is
authorized. A reviewer different from the author approves or returns the exact
mapping version; required unresolved items block approval. Approval grants no
execution or destination write.

| Validation | Status | Summary |
| --- | --- | --- |
| V05-01 bounded semantic proposals | PASS | Malformed, hallucinated ID, disallowed transform and injection metadata rejected; timeout and quota fall back to deterministic unresolved state. |
| V05-02 human mapping approval | PASS | Independent reviewer decision, unresolved blocking, return and duplicate handling, database self-approval guard; one terminal decision per version and stale-schema rejection (RF-P05-01/RF-P05-02 correction). |
| V05-03 approval binding and drift | PARTIAL | Server entry passes: supersession by new version, stale digest, stale schema or drift rejection at creation, policy mismatch, append-only approvals, single gate. Worker entry NOT_RUN because no worker process exists. |
| V05-04 privacy and observability | PASS | Disabled-by-default opt-in provider, metadata allowlist, bounded timeout, trace hashes without prompts or customer values. |

P05 evidence: `docs/phase-evidence/P05/P05_COMPLETION_REPORT.md` and
`docs/phase-evidence/P05/validation/P05_VALIDATION_RESULTS.csv`. Open owner
questions: `docs/Customer_Validation_Queue/P05_Business_Questions.md`.

## P06 identity, relationship and dependency intelligence

Migration `0010_p06_identity_dependencies.sql` adds append-only
`identity_registries`, `identity_entries`, `relationship_plans` and
`identity_exceptions`. Source keys are namespaced by tenant, project, source
connection, snapshot, entity and object. Typed key parts are canonicalized as
text, integer, numeric, date or boolean. Repeated keys resolve to one
deterministic target identity while every row stays separate. Competing
natural keys, missing or invalid parts and target-key collisions hold the
affected rows.

Relationship plans require a mapping version and project-scoped identity
registries. Edges come only from declared target foreign keys with schema
snapshot and constraint provenance. A deterministic topological order places
parents before children. Orphans and unresolved child references hold the plan
as `BLOCKED_UNRESOLVED`; no guessed foreign key, silent null or duplicate
relation exists. Cycles block under default `REJECT`; the only accepted
strategy is `DEFER_NULLABLE_SELF_REFERENCE` for a single-entity self-reference
with a declared nullable target column.

| Validation | Status | Summary |
| --- | --- | --- |
| V06-01 scoped typed identity | PASS | Typed canonicalization, source namespace, repeated key same identity, rows preserved, missing/invalid parts and collisions held, competing keys held without merge. |
| V06-02 relationship order | PASS | Declared foreign keys only, deterministic parent-before-child order with provenance, resolved child references, orphan rejection, replay hash stable. |
| V06-03 orphans, conflicts, cycles | PASS | Orphans and competing natural keys queued with evidence; self and multi-entity cycles blocked; validated nullable self-reference deferral only. |
| V06-04 tenant and project isolation | PASS | Cross-project and cross-tenant IDs denied; cross-project registry reference and cross-source registry denied; roles, immutability triggers and colliding keys tested; UI shows authorized evidence only. |

P06 evidence: `docs/phase-evidence/P06/P06_COMPLETION_REPORT.md`,
`docs/phase-evidence/P06/validation/P06_VALIDATION_RESULTS.csv` and
`docs/phase-evidence/P06/ui/P06_UI_WALKTHROUGH.json`. Open owner questions:
`docs/Customer_Validation_Queue/P06_Business_Questions.md`.

## Known limitations and deferred work

- Production authentication, session management and identity provider are not implemented. `CQ-P01-01` remains open.
- Multi-tenant user selection is not implemented. Users with multiple active tenant memberships fail closed. `CQ-P01-04` remains open.
- A background worker does not exist. Worker isolation remains `GAP-P01-03` for the approved worker phase.
- No export endpoint exists in P01. Export is tracked as inherited gap `IG-06` for P08.
- No live CRM connectors and no migration execution.
- Live controlled LLM provider calls are not required; deterministic fallback is validated. No production provider authorization is claimed.
- P05 external AI providers stay disabled. A live provider needs owner authorization and privacy approval (GAP-P05-01, CQ-P05-01/CQ-P05-02).
- P05 has no worker process. The shared approval gate is tested directly for a future worker entry; runtime worker validation is NOT_RUN (GAP-P05-02).
- An adopted semantic suggestion is not pre-filled into a mapping version; the author re-edits dispositions explicitly (GAP-P05-03).
- Database-level approval identity binding hardening is registered for security qualification (GAP-P05-04).
- Keyboard, error-state, API/UI parity and UI reference evidence are registered for the planned UI/UX qualification activity (GAP-P05-05).
- P06 Dependencies screen reads persisted evidence only; create forms are not implemented and creation uses scoped API calls (GAP-P06-01).
- P06 list endpoints return full artifacts and entries; pagination and lightweight summaries are deferred to performance qualification (GAP-P06-02).
- P06 cycle handling supports `REJECT` and nullable self-reference deferral only; other strategies need owner approval (GAP-P06-03, CQ-P06-02).
- Full independent Repomix content reproduction remains for reviewer verification.
- Dependency ranges inherited from AA008 remain; only `psycopg[binary]==3.3.11` is exactly pinned. Inherited dependency guardrails remain in the gap register.
- The role workspace is a minimum P01 functional shell, not a full application redesign.
- Repository-root historical AA008 snapshots and `P001/` / `md_files/` local input folders are not part of the sanitized latest Repomix. Latest Repomix is published in the review evidence repository and under `docs/phase-evidence/P01/repomix/`.

## Evidence boundaries

- Enterprise project evidence is stored in PostgreSQL with tenant and project scope.
- Audit history is append-only and rejects UPDATE and DELETE.
- Secret-like values in audit metadata and free text are replaced with `[REDACTED]`.
- Workflow runs, approvals and finalized drafts reject direct mutation.
- Legacy `AUDIT_LOG` is process-local, limited and never used as enterprise evidence.
- Local browser localStorage is used only by the legacy AA008 demo, not by the P01 project workspace.
- Do not publish credentials, API keys, customer data, confidential documents or local `.env` files.
