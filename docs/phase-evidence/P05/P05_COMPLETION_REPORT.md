# P05 completion report — controlled semantic assistance and mapping approval

Status: implementation and developer validation complete. This report does not
claim reviewer acceptance and does not authorize P06.

| Item | Reference |
| --- | --- |
| Accepted P05 starting baseline | `74dbee3` (P04 final documentation revision) |
| Accepted P04 tested implementation revision | `a103d5bd8459ad6a776eff0d29c1fb254416452f` |
| P05 original tested commit | `96b1305c7c7370e8423020dcb98cccd11b60084b` |
| P05 bounded correction tested commit | `075e8363e8c8cc4ae5fad97c309a46a4427a857f` |
| Source repository | https://github.com/abhay-rabaniyos/project-26-crm-migration |
| Evidence repository | https://github.com/abhay-rabaniyos/project-26-review-evidence (restoration pending, nonblocking) |
| P05 discussion | not supplied by the owner; no URL is invented |

## Scope implemented

- Bounded semantic adapter that receives minimized schema metadata only.
- Allowlisted field IDs and approved transformation identifiers are enforced.
- Suggestions are stored separately from authoritative mapping versions.
- Independent (maker-checker) reviewer decisions for suggestions and approvals.
- Immutable approval snapshot bound to project, mapping set, mapping version,
  artifact SHA-256, source/target schema snapshot IDs and hashes, rules, engine,
  score and policy versions.
- Approval invalidation by a newer version, schema or policy mismatch, or schema
  drift. One shared gate function serves the server entry and any future worker.
- RF-P05-01 correction: approval or return creation rejects an already-stale
  or drifted schema snapshot. Eligibility is revalidated inside the approval
  transaction under the P04 mapping-set and latest-version locks.
- RF-P05-02 correction: one terminal decision per immutable mapping version.
  A RETURNED decision after APPROVED is rejected, further revisions need a new
  version, and migration `0009` enforces one decision per version.
- Provider trace records provider, model, status, validation result, fallback,
  duration and prompt/response hashes. No prompt text, secrets or row values are
  stored.
- Mapping review workspace with provider trace, proposal review, approval
  history and stale-state display.

## Files changed

| Area | Path |
| --- | --- |
| Semantic adapter | `backend/app/ai/semantic.py`, `backend/app/ai/__init__.py` |
| Approval and review service | `backend/app/services/review.py` |
| API routes | `backend/app/routes/review_routes.py`, `backend/app/main.py` |
| Migrations | `backend/app/db/migrations/0008_p05_semantic_approval.sql`, `backend/app/db/migrations/0009_p05_approval_decision_consistency.sql` |
| Tests | `backend/tests/test_p05_review.py`, `backend/tests/test_w01_migrations.py` |
| Frontend | `frontend/src/MappingReviewPanel.tsx`, `frontend/src/MappingWorkspace.tsx`, `frontend/src/ProjectWorkspace.tsx`, `frontend/src/projectApi.ts` |
| Evidence | `docs/phase-evidence/P05/`, `docs/Customer_Validation_Queue/P05_Business_Questions.md`, `docs/gap-analysis/GAP_REGISTER.csv`, `README.md` |

## Requirement and validation disposition (developer-reported)

| Requirement | Validation | Result | Evidence |
| --- | --- | --- | --- |
| R05-01 bounded semantic proposals | V05-01 | PASS | `test_v05_01_*` in `backend/tests/test_p05_review.py` |
| R05-02 human mapping approval | V05-02 | PASS (RF-P05-02 corrected; review pending) | `test_v05_02_blocked_unresolved_self_approval_and_return`, `test_rf_p05_02_decision_transitions_are_consistent` |
| R05-03 approval binding and drift | V05-03 | PARTIAL: server entry PASS, worker entry NOT_RUN | `test_v05_03_approval_binding_supersession_and_gate`, `test_rf_p05_01_rejects_already_stale_schema_at_approval`, `test_rf_p05_01_concurrent_edit_during_approval_conflicts` |
| R05-04 privacy and provider observability | V05-04 | PASS | `test_v05_04_provider_policy_trace_and_no_raw_values` |

## Commands and recorded results

Environment: Windows 11, Git Bash, Python 3.12.10, Node 20.20.0, real local
PostgreSQL 16 from Compose, `APP_ENV=development`.

```bash
cd backend
set -a; source ../.env; set +a
P01_TEST_DATABASE_URL="$DATABASE_URL" ../.venv/Scripts/python.exe -m pytest -q tests/test_p05_review.py tests/test_p04_mapping.py
```

Result: 18 passed, 1 nonblocking Starlette/AnyIO deprecation warning. Exit 0.

```bash
P01_TEST_DATABASE_URL="$DATABASE_URL" ../.venv/Scripts/python.exe -m pytest -q
```

Result: 136 passed, 1 nonblocking Starlette/AnyIO deprecation warning. Exit 0.
The migration inventory test was updated for migrations `0008` and `0009`.

```bash
../.venv/Scripts/python.exe -m app.db.migrate
```

Result on the existing local PostgreSQL database: `0001` to `0008` skipped,
`0009_p05_approval_decision_consistency` applied. Exit 0. Clean-database
migration and repeat migration are covered by `tests/test_w01_migrations.py`.

```bash
cd frontend && npm run build
```

Result: TypeScript `tsc` and Vite 8.4.1 production build succeeded. Exit 0.

## Negative, bypass and failure paths exercised

- Malformed provider JSON, extra action field, hallucinated target or source ID,
  disallowed transform, instruction-like output text → rejected, deterministic
  unresolved fallback, no mapping change.
- Provider timeout and quota responses → deterministic fallback with trace
  status `timeout` or `quota`.
- Provider disabled (default) and unauthorized provider name → no call, no
  suggestion.
- Metadata containing control characters or instruction-like text → rejected
  before any provider call; audit records the rejection.
- Non-latest mapping version cannot request suggestions (409).
- ANALYST cannot approve or decide proposals; reviewer cannot decide their own
  suggestion; author cannot approve their own mapping version (`SELF_APPROVAL`
  denied at service and database trigger).
- Wrong artifact digest → 409 `STALE_MAPPING_ARTIFACT`; unresolved required
  fields → 422 `APPROVAL_BLOCKED_UNRESOLVED`.
- New version supersedes prior approval; wrong policy version invalidates
  approval; direct UPDATE/DELETE of approvals rejected by database trigger.
- Already-stale or drifted schema snapshot rejects approval and return creation
  with 409 `APPROVAL_SCHEMA_DRIFT`; no approval row is created; audit records
  `MAPPING_APPROVAL_BLOCKED`.
- A concurrent edit holding the mapping-set lock supersedes the approval
  attempt with 409 `APPROVAL_VERSION_SUPERSEDED`; no approval row is created.
- RETURNED after APPROVED returns 409 `APPROVAL_ALREADY_DECIDED`; repeated
  APPROVED returns 409 `APPROVAL_EXISTS`; a second decision row for the same
  version is rejected by the database unique index.
- Cross-tenant direct-ID reads and writes denied.
- Semantic suggestions and approvals leave the mapping version, coverage and
  schema snapshots unchanged; no connector or destination write exists.

## UI evidence

Local seeded scenario (`docs/phase-evidence/P05/scripts/p05_ui_seed.py`): v1 has
unresolved required fields, v2 is resolved and approved by the reviewer, and v3
is a later edit that supersedes the v2 approval.

| Screenshot | What it shows |
| --- | --- |
| `docs/phase-evidence/P05/ui/01_analyst_v3_proposal.png` | Analyst view: provider trace with `disabled` and fallback, metadata-only open proposal, no approval yet. |
| `docs/phase-evidence/P05/ui/02_reviewer_v2_stale_approval.png` | Reviewer view: `APPROVED_STALE`, reason `APPROVAL_SUPERSEDED_BY_NEW_VERSION`, approval history and disabled approve control. |

Browser console check after the walkthrough: no JavaScript errors; only Vite
development messages.

## Known limitations

- No external AI provider is authorized. Only the controlled synthetic provider
  and test doubles are used. Live provider evidence is NOT_RUN.
- No worker process exists, so approval invalidation at a worker entry is
  implemented through the shared gate function but is NOT_RUN at runtime.
- Approval is not migration readiness and grants no execution, destination write
  or production authorization.
- Independent golden labels remain out of scope (GAP-P04-04 retained).
- Provider trace retention is internal; no customer retention policy exists
  (see P05 customer questions).
- Sanitized Repomix for corrected tested commit `075e8363e8c8cc4ae5fad97c309a46a4427a857f`:
  123 of 351 tracked files, 1,244,657 bytes, SHA-256
  `52ce3d94079d2f8aa8f5e63b78b5ec7e0f61a224af08f10c291a9bd40424aaf6`.
  Independent reviewer verification remains NOT_VERIFIED.
- Keyboard, error-state, API/UI parity and UI reference evidence are NOT_DONE
  and registered for the planned UI/UX qualification activity as GAP-P05-05.
- Database-level approval identity binding hardening is registered for security
  qualification as GAP-P05-04.
