# P03 Completion Report — Schema Discovery and Profiling

Phase: P03 — Schema discovery and profiling. Status: **submitted for owner
review; no owner acceptance of P03 is claimed.** Prepared 2026-12-26 under the
approved P03 authorization recorded with the P02 closure review.

## 1. Authorization and provenance

| Item | Reference |
| --- | --- |
| Governing documentation baseline | Project 26 EDMTIP v1.0.1 — Sets 01–04 supplied locally; P03 feeder and validation workbook checksummed in `source/instructions_sha256.txt` |
| Approved P03 starting revision | `65f27c05f6998beaafeeaddf7993f632622d9e7c` |
| Exact P03 tested implementation commit | `89c4aecbb0934858039fb1c82a218e681d59d458` |
| Previous P02 tested implementation | `d6c5e2ef674584df9b7bcd71161ba09e271be9df` |
| Application repository | https://github.com/abhay-rabaniyos/project-26-crm-migration |
| Evidence repository | https://github.com/abhay-rabaniyos/project-26-review-evidence |
| Source comparison (approved start to tested) | https://github.com/abhay-rabaniyos/project-26-crm-migration/compare/65f27c05f6998beaafeeaddf7993f632622d9e7c...89c4aecbb0934858039fb1c82a218e681d59d458 |
| P03 discussion URL / instructions repository SHA | **NOT_PROVIDED_PENDING** — not supplied; no value invented |
| Documentation provenance mechanism | Owner-approved alternative: supplied v1.0.1 filenames/version, SHA-256 checksums of local supplied documents (`source/instructions_sha256.txt`), and P03 authorization text |

Details: `P03_DECISION_DISPOSITIONS_AND_PROVENANCE.md`.

## 2. Implementation summary by work item

| Work item | Requirement | Actual delivery |
| --- | --- | --- |
| P03-W01 | R03-01 Normalized schema registry | Migration `0006_p03_discovery_profiling.sql` adds `schema_snapshots` (immutable, tenant/project scoped, snapshot-linked). `backend/app/discovery/schema.py` normalizes objects and columns, preserving PostgreSQL native types, precision/scale, timezone, collation, case sensitivity, nullability, ordinal position, generated/identity markers and declared PK/unique/FK/check evidence. CSV/XLSX schemas keep constraints explicitly `UNKNOWN` (no invented PK/unique/FK). Unsupported types are flagged (`normalized_type=unsupported`, `unsupported_type=true`, no coercion). Both sample domains covered: CRM (`crm_source_accounts`, `crm_source_contacts`) and academic (`academic_source_students`, `academic_source_enrolments`). APIs: normalize connection schema, normalize snapshot schema, list/get schema snapshots. UI: Discovery tab schema list with unknown/unsupported notes. |
| P03-W02 | R03-02 Typed deterministic profiling | `backend/app/discovery/profiling.py` implements algorithm `p03-profile-v1` over persisted snapshot rows: null/empty counts and rates, distinct/duplicate counts, length stats, min/max range, parseability candidates for text without coercion, and sensitive-column range redaction. Complete profiles use `EXACT` up to `P03_EXACT_ROW_LIMIT` (default 10,000 rows); larger datasets use deterministic systematic sampling (`SAMPLED`, `SAMPLE_ESTIMATE`, `exhaustive=false`, warning text). Candidate keys are `INFERRED` only (`enforced=false`). Replay with identical inputs returns the same persisted record and `result_hash`; `replayed` audit metadata is true only on an idempotent replay. APIs: profile snapshot, list/get profiles. UI: exact/sample badges, result hash, statistics table, inferred-key note. |
| P03-W03 | R03-03 Schema drift and stale markers | `diff_schemas` compares normalized objects/columns/keys and produces deterministic base/target hashes, added/removed/changed categories, material drift label, and persisted `schema_diffs`. Material drift creates immutable `drift_stale_markers` for the base schema snapshot, base profile results and project mapping drafts. APIs: compare schema versions, list/get schema diffs, list stale markers. UI: compare base/target schemas, material-drift label, diff categories and stale-dependent-artifact list. |
| P03-W04 | R03-04 Role-controlled masking and data minimization | `backend/app/discovery/masking.py` classifies sensitive column names and value patterns (email/phone/SSN), masks values by rule (`[MASKED:EMAIL]`, `[MASKED:PHONE]`, `[MASKED]`). Default `masked-preview` is masked and reads persisted immutable snapshot rows with cursor/limit paging. Explicit `unmask=true` is allowed only for an ANALYST on an ACTIVE project, audited; other roles receive `403 MASKED_VALUE_ACCESS_DENIED` and an audit event (`MASKED_PREVIEW_ACCESS_DENIED`). Non-sensitive identifier columns remain visible; aggregate counts stay meaningful. No sensitive values are written to profile results, audit metadata, error messages or logs; no LLM/provider call exists in P03. Scope: cross-tenant returns 404; unassigned roles return 403. Export: no raw export route exists (`404`), verified by test. Archived project denies unmask. P02 preview endpoint left unchanged. |
| RF-P02-03 | R02-01/R02-03 P03 dependency | Snapshot capture now streams every acquired row through the new `RowSink` hook into `snapshot_row_staging`; the publish transaction copies staging into immutable `snapshot_rows` tied to the snapshot version and cleans staging on failure/cancel. Snapshots larger than the bounded manifest preview are fully available to profiling and masked preview without reading changed live source data. Closure evidence in section 5. |

New/changed source paths:

- `backend/app/db/migrations/0006_p03_discovery_profiling.sql`
- `backend/app/discovery/__init__.py`, `masking.py`, `profiling.py`, `schema.py`
- `backend/app/services/discovery.py`, `backend/app/routes/discovery_routes.py`, `backend/app/main.py`
- `backend/app/connectors/base.py`, `csv_adapter.py`, `xlsx_adapter.py`, `postgres_adapter.py`, `backend/app/services/connections.py`
- `frontend/src/DiscoveryWorkspace.tsx`, `ProjectWorkspace.tsx`, `projectApi.ts`, `styles.css`
- `backend/tests/test_p03_discovery.py`, `backend/tests/test_w01_migrations.py`
- `backend/fixtures/p03/crm_source_accounts.csv`, `crm_source_contacts.csv`, `academic_source_students.csv`, `academic_source_enrolments.csv`

Architectural impact: additive. No new runtime dependency, worker, cloud
service, external storage or LLM call was added. P00–P02 behavior is
preserved; P02 preview contract is unchanged.

## 3. Validation results

Commands were run from the repository root unless stated; tested commit
`89c4aecbb0934858039fb1c82a218e681d59d458`.

| Check | Command | Timestamp (UTC) | Exit | Observed result | Log |
| --- | --- | --- | --- | --- | --- |
| Full backend regression (P00–P03) | `set -a; source .env; set +a; cd backend && P01_TEST_DATABASE_URL="$DATABASE_URL" ../.venv/Scripts/python.exe -m pytest -q` | 2026-12-26T09:30:40Z | 0 | **115 passed, 1 warning in 64.09s** (inherited Starlette/AnyIO deprecation warning) | `logs/pytest-p03-full.log` |
| P00 regression only | `cd backend && ../.venv/Scripts/python.exe -m pytest -q tests/test_migration_workflow.py tests/test_llm_service.py` | 2026-12-26T09:30:40Z | 0 | **33 passed, 1 warning in 1.60s** | `logs/pytest-p00-regression.log` |
| Frontend production build | `cd frontend && npm run build` | 2026-12-26T09:30:40Z | 0 | `tsc && vite build` passed (`✓ built in 168ms`) | `logs/frontend-build-p03.log` |
| Discovery, drift, masking and RF-P02-03 closure validation | `set -a; source .env; set +a; .venv/Scripts/python.exe docs/phase-evidence/P03/scripts/p03_discovery_validation.py` | 2026-12-26 | 0 | **19/19 checks passed** on real PostgreSQL 16.16; clean 0001–0006, repeat SKIPPED; 19 tables / 171 constraints / 23 triggers; API process stopped and restarted with state retained | `logs/p03-discovery-validation.log`; `validation/P03_DISCOVERY_VALIDATION.json` |
| Discovery browser walkthrough | `PLAYWRIGHT_CORE=<temp>/node_modules/playwright-core .venv/Scripts/python.exe docs/phase-evidence/P03/scripts/p03_ui_validation.py` | 2026-12-26 | 0 | **5 steps PASS, 5 screenshots**, 0 JavaScript console errors, API-UI parity assertions passed (analyst and reviewer roles, keyboard activation, error state) | `logs/p03-ui-walkthrough.log`; `ui/P03_UI_WALKTHROUGH.json` |
| Tested commit recorded | `git rev-parse HEAD > logs/tested-commit.txt` | 2026-12-26 | 0 | `89c4aecbb0934858039fb1c82a218e681d59d458` | `logs/tested-commit.txt` |

Test coverage by validation ID (all developer-reproduced, not reviewer-reproduced):

- **V03-01 PASS** — schema normalization preserves native PostgreSQL types, precision/scale, timezone, collation, case, nullability, declared PK/unique/FK/check and generated/identity metadata; CSV/XLSX keep explicit `UNKNOWN` constraints; unsupported PostgreSQL type is flagged and not coerced; both sample domains normalized; snapshot linkage; tenant isolation; schema snapshot immutability. Tests: `test_v03_01_*`.
- **V03-02 PASS** — exact bounded counts for nulls/empties/distinct/duplicates/length/range/parseability; sampled profile is labelled `SAMPLED`/`SAMPLE_ESTIMATE` with non-exhaustive warning; replay yields identical result hash and record ID; inferred candidate keys are `INFERRED` and `enforced=false`; sensitive ranges redacted; no raw sensitive values in profile responses or logs. Tests: `test_v03_02_*`, validation script.
- **V03-03 PASS** — field add/remove/change and key change produce different schema hashes, deterministic diffs and material-drift stale markers for base schema snapshot, base profile results and dependent mapping drafts; non-material change creates no stale marker on no-drift path. Tests: `test_v03_03_*`, validation script.
- **V03-04 PASS with recorded limitation** — default masked preview for reviewer/operator; explicit analyst unmask audited; non-analyst and archived-project unmask denied with audit; tenant/project scope and unassigned-role checks; no sensitive values in profile, audit or logs; no raw export route exists (`404`, export capability deferred to later phase/customer policy). Tests: `test_v03_04_*`, validation script.

Detailed result rows: `validation/P03_VALIDATION_RESULTS.csv`.

## 4. Database counts and migration evidence

- Clean isolated database: `APPLIED 0001`–`APPLIED 0006` (exit 0).
- Repeat migration: `SKIPPED` × 6 (exit 0).
- Schema after 0006: **19 tables, 171 constraints, 23 triggers**.
- New tables: `snapshot_row_staging`, `snapshot_rows`, `schema_snapshots`,
  `profile_results`, `schema_diffs`, `drift_stale_markers`.
- Immutability and active-project triggers reject direct update/delete on
  discovery artifacts and reject new discovery rows for archived projects.

## 5. RF-P02-03 closure evidence

Recorded in `validation/P03_DISCOVERY_VALIDATION.json` against actual API
processes and PostgreSQL:

| Required closure item | Observed result |
| --- | --- |
| Acquire synthetic dataset exceeding preview limit | 6-row synthetic CSV acquired with `P02_PREVIEW_ROWS=2`; manifest keeps 2 preview rows and `row_count=6` |
| Access records beyond preview | Masked preview returns all 6 rows (`A01`–`A06`) from persisted `SNAPSHOT_DATASET`; default preview was 2 |
| Change original synthetic source | Source file changed to a 3-row schema with added/removed columns |
| Earlier acquired dataset remains accessible and unchanged | Snapshot v1 stays version 1 with 6 rows and unchanged `content_hash` `f48e963c...`; masked preview after restart returns original rows including `A03`–`A06` |
| New version and content digest reconciliation | Snapshot v2 has 3 rows and different `content_hash` `27d23e68...`; schema diff material drift detected with added/removed columns |
| Tenant/project isolation | Beta analyst request to alpha snapshot returns 404 |
| Persistence across application restart | Uvicorn process stopped and restarted; v1 hash unchanged, rows beyond cursor retained (`A03`–`A06`), `snapshot_rows=6`, `snapshot_row_staging=0`, profiles retained |
| Exact acquired version used for profiling | Exact profile evaluated 6 of 6 rows for v1; replay returned identical `result_hash`; sampled profile labelled non-exhaustive |

Also covered by `backend/tests/test_p03_discovery.py::test_rf_p02_03_complete_dataset_beyond_preview_source_change_and_versioning`.

## 6. Discovery workspace UI and role journey

Screenshots in `docs/phase-evidence/P03/ui/`:

1. `01_discovery_empty_workspace.png` — Analyst opens Discovery tab; empty schema/profile/preview states and read-only rules visible.
2. `02_analyst_schema_profile_masked_preview.png` — Analyst normalizes contacts snapshot schema (`UNKNOWN` constraints), runs exact profile (`EXACT`, 4 of 4 rows), and loads default masked preview (`[MASKED:EMAIL]`; raw email absent).
3. `03_analyst_schema_drift_stale_markers.png` — After source schema change and snapshot v2, schema compare shows `MATERIAL_DRIFT`, `COLUMN_ADDED`/`COLUMN_REMOVED` and stale dependent artifacts.
4. `04_analyst_diff_error_state.png` — Comparing a schema snapshot with itself shows sanitized `SCHEMA_DIFF_INVALID` error banner.
5. `05_reviewer_readonly_masked_discovery.png` — Reviewer sees read-only Discovery: normalize/profile/unmask controls absent; keyboard-focused "Load masked preview" activated with Enter; masked preview loaded without raw email.

Walkthrough: 5 steps PASS, 0 JavaScript console errors, API-UI parity
assertions passed (schema hash, profile hash, masking, drift and read-only
flags). UI is a navigation aid; backend enforces permissions and masking.

## 7. Repomix and evidence integrity

| Item | Value |
| --- | --- |
| Generation source | Clean `git archive` of exact tested commit `89c4aecbb0934858039fb1c82a218e681d59d458` |
| Repomix version | `repomix@1.19.0`, XML style |
| Included files | 109 |
| Tracked files at tested commit | 253 |
| Size | 951,630 bytes |
| SHA-256 | `918643fa1512bc5dfcf2367d24aa4e680c5d132a170d3b123d947b2defe60830` |
| Coverage manifest | `repomix/P03_REPOMIX_MANIFEST.csv` (per tracked path: blob SHA, bytes, SHA-256, included flag, rationale) |
| Summary | `repomix/P03_REPOMIX_SUMMARY.json` |
| Security-excluded files | `.env.example` (placeholder template, separately reviewable), `backend/fixtures/p02/synthetic_accounts_p02.xlsx` (binary fixture), `frontend/package-lock.json` (default lockfile exclusion), `project_guide/CRM_Migration_Mapping_Intelligence_Guide.pdf` (binary PDF) |
| Paths included but missing from commit | None (`path_missing_from_included_repo_entries: []`) |
| Evidence manifest | `P03_EVIDENCE_MANIFEST.csv` and `SHA256SUMS` |

No credentials or customer data are present in either repository. Local
`.env` is gitignored and not committed. P03 tests and evidence use synthetic
fixtures and isolated synthetic databases only; no LLM provider is called.

## 8. Gap register and Customer Validation Queue updates

- `docs/gap-analysis/GAP_REGISTER.csv` gains canonical IDs for reviewer findings:
  `GAP-P03-01` = RF-P02-01 OPEN accepted limitation; `GAP-P03-02` = RF-P02-02
  OPEN accepted limitation; `GAP-P03-03` = RF-P02-03 **CLOSED** with P03
  closure evidence; `GAP-P03-04` = RF-P02-04 OPEN accepted limitation.
- New P03 observations: `GAP-P03-05` (no raw export capability; export rules
  tested as absence, deferred), `GAP-P03-06` (masking/classification policy is
  provisional synthetic rule set pending customer policy), `GAP-P03-07`
  (file-source constraints remain `UNKNOWN`; declared keys only for
  PostgreSQL), `GAP-P03-08` (DEC-07 second-domain/golden-label choice OPEN).
- Inherited P00/P01/P02 rows remain intact with historical status and
  dispositions.
- `docs/Customer_Validation_Queue/P03_Business_Questions.md` adds unresolved
  masking/classification, export, sampling threshold, file key expectation,
  second domain/golden labels (DEC-07), and unsupported-type policy questions,
  each with an authorized synthetic fallback.

## 9. Limitations and explicit status

| Area | Status | Note |
| --- | --- | --- |
| V03-01 normalized schema registry | PASS | Developer-reproduced; reviewer reproduction outstanding |
| V03-02 deterministic profiling | PASS | Developer-reproduced; exact-bounded and labelled sample paths tested |
| V03-03 schema drift and stale markers | PASS | Developer-reproduced |
| V03-04 role-controlled masking | PASS with limitation | Raw export route absent (`404`); customer masking/classification policy pending (`GAP-P03-06`) |
| RF-P02-03 complete dataset availability | CLOSED (developer evidence) | Reviewer confirmation outstanding |
| Full-dataset profiling beyond 10,000 rows | NOT_RUN at scale | Sampled path tested; DEC-08 workload qualification not load-tested |
| Live customer schema / customer data / production connectivity | NOT_AUTHORIZED / NOT_RUN | Blocked until separate approval; CQ-P03-01..06 open |
| Export capability | NOT_APPLICABLE in P03 | No raw export route; masked artifacts serve as evidence |
| Second sample domain business model/golden labels | BLOCKED (DEC-07) | Academic schemas normalized; labels/domain policy open |
| Independent reviewer reproduction, Repomix reconciliation, visual review | NOT_RUN | Outstanding reviewer verification activity |

No customer or production deployment is authorized or claimed. P03 remains
submitted for independent owner review. No P04 work was started.
