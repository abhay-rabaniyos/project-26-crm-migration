# Project 26 — P01-W02..W04 backend implementation report

Status: **W02, W03 and W04 backend implementation complete and validated on
real PostgreSQL.** The accepted P00 five-agent workflow is preserved.

## Scope

- W02 (R01-02): explicit project grants and reviewer independence in server
  actions.
- W03 (R01-03): durable project create/archive/reopen lifecycle, scoped state
  summary and append-only PostgreSQL audit history.
- W04 (R01-04): project-scoped advisory entry point behind a domain service;
  P00 request/response compatibility and persistence of scoped evidence.

No frontend change was made. No production authentication, worker or P02
work was added.

## Implementation

| Area | Files |
| --- | --- |
| Migration 0002 | `backend/app/db/migrations/0002_project_workflow_approval_audit.sql` adds archive columns and constraints on `projects`, plus `workflow_runs`, `mapping_drafts`, `approvals` and `audit_events`. `audit_events` has a trigger that rejects UPDATE and DELETE. |
| Authorization | `backend/app/services/project_access.py` resolves the tenant-scoped project and requires an explicit `project_grants` row. It denies missing assignment, wrong role and archived project, and records denied actions. |
| Audit | `backend/app/repositories/audit.py` inserts append-only events and redacts secret keys and secret-looking text. |
| Workspace data and actions | `backend/app/repositories/workflows.py` and `backend/app/services/workspace.py` implement analysis evidence, mapping drafts, independent decisions, lifecycle transitions, summary and audit listing. |
| Advisory service | `backend/app/services/advisory.py` wraps the accepted `run_migration` graph. Both the legacy demo route and the project-scoped route call it. |
| Routes | `backend/app/routes/workspace_routes.py` adds scoped endpoints; `backend/app/routes/project_routes.py` records project creation audit; `backend/app/db/connection.py` uses autocommit so explicit transactions commit or roll back independently. |
| Fixtures | `backend/fixtures/w01_development_fixtures.sql` adds synthetic assigned/unassigned ADMIN and OPERATOR users and grants. |

## Role and lifecycle policy used

| Action | Membership role and project grant | Notes |
| --- | --- | --- |
| Read analyses, drafts, summary, audit | Any explicit project grant | Cross-tenant ID returns 404; missing grant returns 403 |
| Run advisory analysis, create mapping draft | ANALYST + project grant ANALYST | Archive blocks with 409 |
| Approve or reject mapping draft | REVIEWER + project grant REVIEWER | Author user cannot decide own draft; decision is final |
| Archive active project | ADMIN + project grant ADMIN | ADMIN without grant is denied |
| Reopen archived project | ADMIN + project grant ADMIN | Archived project blocks new work but keeps evidence readable |

## Validation

- Full backend suite on real PostgreSQL 16.16: **81 passed**, exit 0
  (`logs/pytest-p01-w02-w04-full.log`).
- W02 tests: analyst draft and approval denial; reviewer approval of another
  user's draft; self-approval denial; operator denial; admin assignment
  bypass denial; cross-tenant and unassigned project denial; rejection;
  database independent-reviewer check constraint.
- W03 tests: project creation audit; archive/reopen policy and audit; archive
  blocks new work while approved evidence remains; audit immutability;
  persistence with a fresh client and connection; secret redaction and
  cross-tenant audit isolation.
- W04 tests: all six P00 fixture requests replay with the same decisions,
  routes, agents, rules, mappings and explanation as the accepted workflow;
  legacy response shape and audit behavior preserved; scoped evidence
  survives a fresh client; scoped runs never enter legacy `AUDIT_LOG`;
  cross-project workflow lookup denied.
- Migration CLI: clean database applies both migrations; repeat run skips both
  (`logs/migration-cli-0002.log`).

## Known limits

- Production authentication and tenant selection remain open (CQ-P01-01,
  CQ-P01-04).
- No background worker exists; worker isolation remains GAP-P01-03.
- Archived projects allow read access to evidence and audit through explicit
  project grants.
- The role policy above is the local synthetic P01 policy pending owner review.
