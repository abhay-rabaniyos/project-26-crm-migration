# P02 Completion Report — Connector Contracts and Safe Snapshot Acquisition

Phase: P02 — Connector contracts and safe snapshot acquisition. Status:
**submitted for owner review; no owner acceptance of P02 is claimed.**

Prepared 2026-12-26 under the owner authorization recorded in the current P02
discussion (Project 26 — P01 Final Review, Closure and P02 Execution
Authorization).

## 1. Authorization and provenance

| Item | Reference |
| --- | --- |
| Governing documentation baseline | Project 26 EDMTIP v1.0.1 — Sets 01–04 supplied locally plus the published P02 phase post and owner authorization in the P02 discussion |
| Approved P02 starting revision | `baed47914d3949c967bd693f8dd0393105b83cc9` |
| Exact P02 tested implementation commit | `d6c5e2ef674584df9b7bcd71161ba09e271be9df` |
| Previous accepted P01 tested implementation | `0cb1818f4f9776ee24d38a1d30ff340d926ab9e4` |
| Previous P01 evidence repository revision | `a55d5d0686e90d8376d347d61b1859ce67f66ee4` |
| Application repository | https://github.com/abhay-rabaniyos/project-26-crm-migration |
| Evidence repository | https://github.com/abhay-rabaniyos/project-26-review-evidence |
| Source comparison (approved start to tested) | https://github.com/abhay-rabaniyos/project-26-crm-migration/compare/baed47914d3949c967bd693f8dd0393105b83cc9...d6c5e2ef674584df9b7bcd71161ba09e271be9df |
| Local supplied document checksums | `docs/phase-evidence/P02/source/instructions_sha256.txt` |
| Documentation provenance mechanism | Owner-approved alternative: exact supplied version and filenames, SHA-256 checksums of governing document archives (set `SHA256SUMS` files), P02 discussion reference. No instructions repository SHA is invented. |

P02 worked from the approved starting revision (confirmed identical to the local
`main` HEAD before P02 edits). The P01 evidence description housekeeping
requested in the owner authorization is recorded in section 9.

## 2. Owner decision dispositions recorded

| Decision | Disposition recorded for P02 |
| --- | --- |
| DEC-02 | Existing Python/FastAPI, React/TypeScript and PostgreSQL stack retained. No worker process was added. |
| DEC-03 | CSV, XLSX and PostgreSQL read-only connectors implemented for V1 scope. |
| DEC-04 | Source and destination inspection remain read-only. No migration execution or external destination writes exist in P02. |
| DEC-06 | Customer-specific residency, retention, backup and recovery decisions remain open. Local synthetic development only; see `docs/Customer_Validation_Queue/P02_Business_Questions.md`. |
| DEC-08 | Workload targets of 100,000 records, 10 tables and five concurrent projects recorded as provisional engineering qualification targets, not production commitments. P02 default limits are 100,000 rows per object, 10 selected tables per PostgreSQL snapshot and 50 MB per file. |
| DEC-12 | Separate production activation approval remains mandatory. No customer or production deployment is claimed or authorized. |

## 3. Implementation summary by requirement

| Work item | Requirement | Actual delivery |
| --- | --- | --- |
| P02-W01 | R02-01 Read-only adapter contract | `backend/app/connectors/registry.py` capability registry and adapter factory; shared read-adapter contract (`test_connection`, `discover`, `snapshot`, `read_page`, `close`) in `base.py`; bounded CSV adapter (`csv_adapter.py`); bounded OOXML XLSX adapter using only the Python standard library (`xlsx_adapter.py`); read-only PostgreSQL catalog/read adapter (`postgres_adapter.py`). Unsupported capabilities fail closed with `409 CAPABILITY_NOT_SUPPORTED` (for example destination file connectors and destination snapshots). |
| P02-W02 | R02-02 Secret and egress controls | Connection config accepts only non-secret keys; secret-like keys are rejected with `422 PLAINTEXT_SECRET_NOT_ALLOWED`; credentials are environment references `env:NAME` only (`SECRET_REF_INVALID`, `SECRET_REF_REQUIRED`, `SECRET_REF_UNRESOLVED`). Deny-by-default endpoint allowlist `P02_APPROVED_ENDPOINTS`, DNS resolution checks, metadata/link-local blocking, private/loopback only with explicit `P02_ALLOW_PRIVATE_ENDPOINTS=true`, TLS policy via `sslmode` and `P02_REQUIRE_TLS`. Sanitized health, audit metadata and previews; `redact_text` and secret-value scrubbing applied. |
| P02-W03 | R02-03 Snapshot provenance | Migration `0005_connector_snapshots.sql` adds `connector_connections`, `connector_snapshots` and `acquisition_jobs`. Immutable snapshots persist tenant, project, connection, version, selected objects, capture time, manifest, schema hash, content hash and manifest SHA-256. Database triggers reject snapshot update/delete and reject new connector/snapshot/job rows for archived projects. Re-reading unchanged input creates a new version with the same content hash; changed input creates a new version with a new content hash; earlier versions are never replaced. |
| P02-W04 | R02-04 Bounded ingestion | Chunked streaming read with progress persistence; cancellation at chunk boundaries leaves no snapshot; limits for file bytes, rows, columns, cell length, zip entries, uncompressed size and compression ratio. CSV rejects duplicate headers, blank headers, ragged rows, NUL bytes, invalid UTF-8 and oversize inputs; formula-like CSV text stays inert text and is counted. XLSX requires exactly one selected visible worksheet; rejects formulas (`FORMULA_NOT_ALLOWED`), macros (`MACRO_NOT_ALLOWED`), encrypted workbooks (`ENCRYPTED_FILE`), corrupt archives/XML (`CORRUPT_FILE`), archive bombs (`ARCHIVE_BOMB`), hidden/missing worksheets. No formula is evaluated. |
| P02-W05 | R02-05 Zero external writes | Dedicated PostgreSQL read-only account with `SELECT` only. The adapter forces a read-only session and runs snapshots in one `REPEATABLE READ READ ONLY` transaction with a recorded consistency token. Direct database tests prove `INSERT`, `UPDATE`, `DELETE`, `CREATE TABLE` and `DROP TABLE` raise `InsufficientPrivilege` for both source and destination roles. Source and destination row contents are verified unchanged after discovery and snapshot acquisition. Revoked password produces `502 CONNECTOR_AUTH_FAILED`; revoked `SELECT` produces `403 CONNECTOR_PERMISSION_DENIED`; both messages are sanitized. |

New/changed source paths:

- `backend/app/connectors/__init__.py`, `base.py`, `csv_adapter.py`, `xlsx_adapter.py`, `postgres_adapter.py`, `registry.py`, `safety.py`
- `backend/app/db/migrations/0005_connector_snapshots.sql`
- `backend/app/services/connections.py`, `backend/app/routes/connection_routes.py`, `backend/app/main.py`
- `frontend/src/ConnectionWorkspace.tsx`, `frontend/src/ProjectWorkspace.tsx`, `frontend/src/projectApi.ts`, `frontend/src/styles.css`
- `backend/tests/p02_helpers.py`, `backend/tests/test_p02_connectors.py`, `backend/tests/test_w01_migrations.py`
- `backend/fixtures/p02/synthetic_accounts_p02.csv`, `backend/fixtures/p02/synthetic_accounts_p02.xlsx`

Architectural impact: additive. No new runtime dependency was added. CSV/XLSX
parsing uses the Python standard library. No arbitrary SQL endpoint, network
scan, external write, continuous sync, Oracle/Tally/SaaS connector, migration
execution, production authentication or cloud deployment was added. P00 and P01
regression behaviour is preserved.

## 4. Validation results

Commands were run from the repository root unless stated.

| Check | Command | Timestamp (UTC) | Exit | Observed result | Log |
| --- | --- | --- | --- | --- | --- |
| Full backend regression (P00+P01+P02) | `set -a; source .env; set +a; cd backend && P01_TEST_DATABASE_URL="$DATABASE_URL" ../.venv/Scripts/python.exe -m pytest -q` | 2026-12-26T06:47:55Z | 0 | **108 passed, 1 warning in 44.95s** (warning is the inherited Starlette/AnyIO deprecation warning) | `logs/pytest-p02-full.log` |
| P00 regression only | `cd backend && ../.venv/Scripts/python.exe -m pytest -q tests/test_migration_workflow.py tests/test_llm_service.py` | 2026-12-26T06:47:55Z | 0 | **33 passed, 1 warning in 1.58s** | `logs/pytest-p00-regression.log` |
| Frontend production build | `cd frontend && npm run build` | 2026-12-26T06:47:55Z | 0 | `tsc && vite build` passed | `logs/frontend-build-p02.log` |
| Connector, restart and DB permission validation | `set -a; source .env; set +a; .venv/Scripts/python.exe docs/phase-evidence/P02/scripts/p02_connector_validation.py` | 2026-12-26 | 0 | 27/27 checks passed on real PostgreSQL 16.16; clean 0001–0005, repeat SKIPPED; 13 tables / 113 constraints / 13 triggers; API process restarted and retained state | `logs/p02-connector-validation.log`; `validation/P02_CONNECTOR_VALIDATION.json` |
| Connection workspace browser walkthrough | `PLAYWRIGHT_CORE=... .venv/Scripts/python.exe docs/phase-evidence/P02/scripts/p02_ui_validation.py` | 2026-12-26 | 0 | 6 steps PASS, 6 screenshots, 0 JavaScript console errors, API-UI parity assertions passed | `logs/p02-ui-walkthrough.log`; `ui/P02_UI_WALKTHROUGH.json` |
| Fixture builder | `.venv/Scripts/python.exe docs/phase-evidence/P02/scripts/build_p02_fixtures.py` | 2026-12-26 | 0 | Synthetic CSV and XLSX fixtures written | `backend/fixtures/p02/` |

Test coverage by validation ID (all developer-reproduced, not reviewer-reproduced):

- **V02-01 PASS** — capability registry; CSV/XLSX/PostgreSQL health, discovery, snapshot and bounded read page; unsupported destination capabilities and missing/hidden worksheets fail closed. Tests: `test_v02_01_*`, validation script capability/CSV/XLSX sections.
- **V02-02 PASS with recorded limitation** — plaintext secret rejection, secret reference validation, endpoint allowlist deny-by-default, metadata/link-local blocking, private/loopback authorization gate, TLS policy rejection/allowance, sanitized error/audit/snapshot output, no credentials in API/audit/Repomix. Limitation: a live TLS handshake was not exercised against a TLS-enabled test server (local synthetic PostgreSQL runs with `sslmode=disable`); policy and configuration controls are tested. Recorded as `GAP-P02-01`.
- **V02-03 PASS** — tenant/project/connection provenance, capture time, selected objects, manifest/schema/content hashes, manifest SHA recomputation, re-read versioning, changed-input new version, direct DB update/delete rejection, cross-tenant and role isolation, archived project guards.
- **V02-04 PASS** — oversized file, row limit, duplicate/blank headers, ragged/NUL/invalid UTF-8 CSV, XLSX formula/macro/encrypted/corrupt/archive-bomb/hidden/missing worksheet rejection, inert formula-like CSV text, chunk-boundary cancellation with no snapshot and an audit event, failed-job sanitized error persisted.
- **V02-05 PASS** — real PostgreSQL role with only `SELECT`; source and destination DML/DDL denied by actual database permissions; adapter session read-only and `REPEATABLE READ` consistency token; destination metadata-only inspection; unchanged source/destination rows after discovery and snapshot; revoked credentials yield sanitized `CONNECTOR_AUTH_FAILED` and `CONNECTOR_PERMISSION_DENIED`.

Detailed result rows: `validation/P02_VALIDATION_RESULTS.csv`.

## 5. Database permission and unchanged-record evidence

`validation/P02_CONNECTOR_VALIDATION.json` records:

- Source role `SELECT` count 2; `insert`, `update`, `delete`, `create_table`,
  `drop_table` all `DENIED: InsufficientPrivilege`.
- Destination role `SELECT` count 1; `insert`, `update`, `delete` all
  `DENIED: InsufficientPrivilege`.
- Source rows before/after: `[('A01', 'Northwind Demo'), ('A02', 'Bluewater Demo')]`;
  source tables remain `['accounts', 'contacts']`.
- Destination rows before/after: `[('T01', 'Destination Row')]`.

## 6. Snapshot immutability and hash evidence

- CSV snapshot v1: schema hash `fa8868af...`, content hash
  `402775f6c87f0f7f7c58379418cb9be34da2133400b45abd07967cff743a717c`,
  manifest SHA-256 recorded and recomputed in tests.
- Re-read after API restart created version 2 with the same content hash and a
  new snapshot ID; version 1 record remained byte-for-byte unchanged.
- PostgreSQL snapshot content hash
  `0cfd9d1543760d830d81dbdfabefefef28fcd0d1d34e64665a2552b81bd762e7` with
  consistency token `6231:6231:` and isolation `REPEATABLE READ`.
- Database triggers reject `UPDATE` and `DELETE` on `connector_snapshots`.

## 7. Connection workspace UI and role journey

Screenshots in `docs/phase-evidence/P02/ui/`:

1. `01_connections_empty_registry.png` — Analyst opens the Connections tab; capability registry and deny list visible.
2. `02_analyst_csv_health_and_schema.png` — Analyst registers synthetic CSV source, tests health (read-only) and discovers schema.
3. `03_analyst_snapshot_v1_preview.png` — Analyst acquires snapshot v1 and views the sanitized preview.
4. `04_analyst_snapshot_v2_history.png` — Analyst re-reads same input; version 2 created and version 1 history retained.
5. `05_analyst_redacted_failure.png` — Analyst submits an invalid XLSX worksheet; redacted `WORKSHEET_NOT_FOUND` failure shown; failed job recorded.
6. `06_reviewer_readonly_connections.png` — Reviewer sees read-only connector workspace and snapshot history; create/acquire actions absent.

Walkthrough: 6 steps PASS, 0 JavaScript console errors, API-UI parity assertions
passed. The UI is a navigation aid; the backend enforces every connector
action.

## 8. Repomix and evidence integrity

| Item | Value |
| --- | --- |
| Generation source | Clean `git archive` of exact tested commit `d6c5e2ef674584df9b7bcd71161ba09e271be9df` |
| Repomix command version | `repomix@1.19.0`, XML style |
| Included files | 96 |
| Tracked files at tested commit | 225 |
| Size | 734,913 bytes |
| SHA-256 | `85844499d3886de27713892a185a84db63481afe4d69ff5427717d8b2843df40` |
| Coverage manifest | `repomix/P02_REPOMIX_MANIFEST.csv` (per tracked path: blob SHA, bytes, SHA-256, included flag, rationale) |
| Summary | `repomix/P02_REPOMIX_SUMMARY.json` |
| Security-excluded files | `.env.example` (placeholder template, separately reviewable), `backend/fixtures/p02/synthetic_accounts_p02.xlsx` (binary fixture), `frontend/package-lock.json` (default lockfile exclusion), `project_guide/CRM_Migration_Mapping_Intelligence_Guide.pdf` (binary guide PDF) |
| Evidence manifest | `P02_EVIDENCE_MANIFEST.csv` and `SHA256SUMS` |

No credentials or customer data are present in either repository. The local
`.env` file is gitignored and not committed. P02 tests use synthetic fixtures
and isolated synthetic databases only.

## 9. Evidence housekeeping and inherited gaps

The stale P01 evidence description lines in
`docs/phase-evidence/P01/P01_COMPLETION_REPORT.md` (summary paragraph
referring to schema 10/77/7 and 95 tests) were reconciled against the latest
P01 logs (10 tables / 77 constraints / 8 triggers, 97 tests). No P01 runtime
code was changed.

Gap register updates: `docs/gap-analysis/GAP_REGISTER.csv` gains P02 rows
`GAP-P02-01` (live TLS handshake not exercised), `GAP-P02-02` (in-request
cancellation; durable worker deferred, linked to GAP-P01-03), `GAP-P02-03`
(XLSX typed/date serial cells represented as inert text) and `GAP-P02-04`
(P01 evidence housekeeping reconciled, closed). All inherited P00/P01 records
remain present with their historical status.

Customer Validation Queue: `docs/Customer_Validation_Queue/P02_Business_Questions.md`
adds unresolved customer connectivity, data-handling, residency, retention,
recovery, TLS/trust, formula policy, limit confirmation and destination
inspection questions, each with the authorized local synthetic fallback.

## 10. Limitations and explicit status

| Area | Status | Note |
| --- | --- | --- |
| V02-01 capability registry and adapters | PASS | Developer-reproduced; reviewer reproduction outstanding |
| V02-02 secret/egress controls | PASS with limitation | Live TLS handshake NOT_RUN (`GAP-P02-01`); policy/configuration tested |
| V02-03 snapshot provenance | PASS | Developer-reproduced |
| V02-04 bounded ingestion | PASS | Developer-reproduced, including cancellation |
| V02-05 zero external writes | PASS | Real PostgreSQL role permission evidence; developer-reproduced |
| XLSX typed/date cell conversion | NOT_APPLICABLE in P02 | Values kept as inert text (`GAP-P02-03`); typed mapping belongs to later authorized phases |
| Durable background worker/cancel across process restart | NOT_RUN | In-request cancellation at chunk boundaries only; worker deferred (`GAP-P02-02`, `GAP-P01-03`) |
| Production identity/session, customer data, production connectivity, cloud deployment | NOT_AUTHORIZED / NOT_RUN | Blocked until separate approval (DEC-12, CQ-P01-01, CQ-P02-01..05) |
| Independent reviewer reproduction of tests, Repomix reconciliation and visual review | NOT_RUN | Outstanding reviewer verification activity |

No customer or production deployment is authorized or claimed. P02 remains
submitted for independent owner review.
