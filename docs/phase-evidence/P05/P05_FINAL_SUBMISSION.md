# P05 final submission — controlled semantic assistance and mapping approval

This is a developer submission. It does not claim reviewer acceptance, P05
closure or P06 authorization.

## Revisions

| Item | Reference |
| --- | --- |
| Approved phase | P05 as pasted in the phase discussion; owner authorization `P05 — AUTHORIZED` |
| P05 starting baseline | `74dbee3792b02b9f3a9b72bb2a9fb82fd27eaeac` (P04 final documentation revision) |
| Accepted P04 tested implementation | `a103d5bd8459ad6a776eff0d29c1fb254416452f` |
| P05 original tested commit | `96b1305c7c7370e8423020dcb98cccd11b60084b` |
| P05 bounded correction tested commit | `075e8363e8c8cc4ae5fad97c309a46a4427a857f` |
| P05 original evidence commit | `59a787dce516caebf32b33bb44461b470c1ea3ea` |
| P05 correction evidence commit | recorded after creation |
| Approved instructions repository SHA | NOT_PROVIDED by the owner; no value is invented |
| Phase discussion URL | NOT_PROVIDED by the owner; no value is invented |
| Decision IDs | P04 closure dispositions carried; P05 owner questions recorded under `docs/Customer_Validation_Queue/P05_Business_Questions.md` |

## Bounded correction scope (RF-P05-01 and RF-P05-02)

| Finding | Correction | Tests |
| --- | --- | --- |
| RF-P05-01 approval eligibility and stale schemas | Approval and return creation reject an already-stale or drifted schema snapshot. Eligibility is revalidated inside the approval transaction under the same locks as P04 `create_mapping_version`: mapping set `FOR UPDATE`, then latest version `FOR UPDATE`. A rejected attempt creates no approval row and records `MAPPING_APPROVAL_BLOCKED` audit. | `test_rf_p05_01_rejects_already_stale_schema_at_approval`, `test_rf_p05_01_concurrent_edit_during_approval_conflicts` |
| RF-P05-02 approval decision consistency | One terminal decision per immutable mapping version. A RETURNED decision after APPROVED is rejected. RETURNED is also terminal for its version, so further revisions need a new version. The newest decision row is authoritative in approval state. Migration `0009` enforces one decision per version at database level and keeps rows append-only and historical rows intact. | `test_rf_p05_02_decision_transitions_are_consistent` |

No worker was implemented. No external AI provider was enabled. No broader
revocation or workflow engine was added.

## Requirement and validation evidence

| Requirement | Validation | Developer result | Evidence |
| --- | --- | --- | --- |
| R05-01 | V05-01 | PASS | `backend/tests/test_p05_review.py` V05-01 tests |
| R05-02 | V05-02 | PASS (RF-P05-02 corrected; reviewer adjudication pending) | `test_v05_02_blocked_unresolved_self_approval_and_return`, `test_rf_p05_02_decision_transitions_are_consistent` |
| R05-03 | V05-03 | PARTIAL: server entry PASS, worker entry NOT_RUN | `test_v05_03_approval_binding_supersession_and_gate`, `test_rf_p05_01_*` tests |
| R05-04 | V05-04 | PASS within synthetic provider scope | `test_v05_04_provider_policy_trace_and_no_raw_values` |

## Actual commands and results

```bash
cd backend
set -a; source ../.env; set +a
P01_TEST_DATABASE_URL="$DATABASE_URL" ../.venv/Scripts/python.exe -m pytest -q
# 136 passed, 1 nonblocking Starlette/AnyIO deprecation warning, exit 0

../.venv/Scripts/python.exe -m app.db.migrate
# existing database: 0001-0008 skipped, 0009 applied, exit 0

cd ../frontend && npm run build
# TypeScript tsc and Vite 8.4.1 build succeeded, exit 0
```

Clean-database migration from `0001` to `0009` and repeat migration are covered
by `backend/tests/test_w01_migrations.py`, which passed in the same run.

## Changed files

See `P05_COMPLETION_REPORT.md`. Correction adds `backend/app/db/migrations/0009_p05_approval_decision_consistency.sql`,
edits `backend/app/services/review.py`, adds three tests in
`backend/tests/test_p05_review.py`, and updates `backend/tests/test_w01_migrations.py`.

## Evidence and limitations

| Item | Status |
| --- | --- |
| UI role journey and screenshots | OBSERVED locally in original submission: analyst proposal view and reviewer stale-approval view |
| Keyboard, error-state, API/UI parity and UI reference evidence | NOT_DONE; registered for planned UI/UX qualification activity as GAP-P05-05 |
| Browser JavaScript page errors | 0 observed during original walkthrough |
| Live external AI provider | NOT_RUN — provider not authorized (GAP-P05-01) |
| Worker approval entry at runtime | NOT_RUN — no worker process exists (GAP-P05-02); V05-03 remains PARTIAL |
| Independent golden labels | NOT_RUN — retained owner dependency GAP-P04-04 |
| Database approval identity binding hardening | Registered for security qualification as GAP-P05-04 |
| Repomix checksum and coverage | REPORTED: 123 of 351 tracked files, 1,244,657 bytes, SHA-256 `52ce3d94079d2f8aa8f5e63b78b5ec7e0f61a224af08f10c291a9bd40424aaf6`; independent verification NOT_VERIFIED |
| Evidence repository separation | NOT_RESTORED; current evidence stays in the application repository (nonblocking per owner) |

## Sanitization

Repomix excludes local `.env`, virtual environments, `node_modules`, build
output, caches, binary fixtures, lockfile and PDF guide. No credentials, customer
values or local paths are included. Secrets are not committed.

## Push status

Correction and evidence commits are pushed to `personal-app` `main`. No other
remote is changed.
