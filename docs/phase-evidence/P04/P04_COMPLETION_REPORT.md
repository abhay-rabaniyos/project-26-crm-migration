# P04 Completion Report — Deterministic Entity and Field Mapping

Phase: P04 — Deterministic entity and field mapping. Status: **bounded
corrections applied; corrected baseline submitted for review; no owner acceptance
of P04 is claimed.** Prepared 2026-12-27 under the owner P04 authorization and
the independent P04 review disposition (CORRECTIONS REQUIRED — BOUNDED SCOPE).
Correction summary and corrected revision references: `P04_FINAL_SUBMISSION.md`
and section 9 below.

## 1. Authorization and provenance

| Item | Reference |
| --- | --- |
| Governing documentation baseline | Project 26 EDMTIP v1.0.1 — Sets 01–04 supplied locally; P04 feeder and validation workbook checksummed in `source/instructions_sha256.txt` |
| Approved P04 starting revision | `19a937e2b994c489159e12dd30bcdacbdbf42081` |
| Initial P04 tested implementation commit | `fd42abd297ca93fde95bdac9809feef69f447a1d` |
| Corrected P04 tested implementation commit | `a103d5bd8459ad6a776eff0d29c1fb254416452f` |
| Previous P03 tested implementation | `89c4aecbb0934858039fb1c82a218e681d59d458` |
| Application repository | https://github.com/abhay-rabaniyos/project-26-crm-migration |
| P04 discussion URL / instructions repository SHA | **NOT_PROVIDED_PENDING** — not supplied; no value invented |
| Documentation provenance mechanism | Approved alternative: supplied v1.0.1 filenames/version, SHA-256 checksums of local supplied documents (`source/instructions_sha256.txt`), and P04 authorization text |

Details: `P04_DECISION_DISPOSITIONS_AND_PROVENANCE.md`.

## 2. Implementation summary by work item

| Work item | Requirement | Actual delivery |
| --- | --- | --- |
| P04-W01 | R04-01 Candidates and explicit dispositions | Additive migration `0007_p04_mapping.sql` creates `mapping_sets` and immutable `mapping_versions`; legacy P01 `mapping_drafts` untouched. Pure deterministic engine `backend/app/mapping/engine.py` (`ENGINE_VERSION=p04-engine-v1`, `RULES_VERSION=p04-rules-v1`, `SCORE_VERSION=p04-score-v1`) produces per-target-field candidates using exact typed matches, versioned approved aliases (entity and field alias groups for CRM/academic; identifier PK/reference rules; `_code`→`_id` suffix rule), entity evidence and type-compatibility checks. Collision, misleading alias and incompatible type produce `REVIEW_REQUIRED` with blocking reason codes; no silent mapping. Every destination field gets exactly one explicit disposition: `AUTO_DIRECT`, `REVIEW_REQUIRED`, `UNMAPPED`, `IGNORE_WITH_REASON`, `DEFAULT`, `TRANSFORM`, `LOOKUP`. Validation rejects missing dispositions (`422 MAPPING_DISPOSITION_MISSING`), missing reason/parameters and invalid combinations. |
| P04-W02 | R04-02 Evidence and versioned deterministic confidence | Each field stores candidate evidence: rule, alias, type compatibility flag, entity evidence flag, blocking reasons, component scores and `score_rank`, with explicit note that the score is an explainable deterministic rank, not a probability. Weights: `NAME_EXACT` 0.55, `APPROVED_ALIAS` 0.25, `TYPE_COMPATIBLE` 0.12, `ENTITY_EVIDENCE` 0.08. Same schema snapshots and bindings yield the same artifact SHA-256 and fields on rerun; no LLM or provider is called. |
| P04-W03 | R04-03 Independent evaluation metrics | Metric computation lives in a separate evaluation helper and validation script, consuming provisional labels in `backend/fixtures/p04/golden_labels.json` (`status: PROVISIONAL_NOT_INDEPENDENT`) and comparing them to produced dispositions: required fields, auto-accepted, correct/wrong auto-accept, precision, recall, coverage, review-required count, proposed pairs. Provisional CRM: required 7, auto 5, review 2, wrong auto 0, precision 1.0, recall 1.0, coverage 0.7143. Provisional academic: required 6, auto 5, review 1, wrong auto 0, precision 1.0, recall 1.0, coverage 0.8333. **These labels are derived from the supplied Set02 expected seed contract and are NOT independent or frozen; independent golden-label evaluation remains OPEN (DEC-07 / GAP-P03-08 / GAP-P04-04 / CQ-P04-01). No owner-approved coverage threshold exists.** |
| P04-W04 | R04-04 Immutable versioned drafts, binding and no inherited approval | `POST /mapping-sets` creates set + version 1; `POST /mapping-sets/{id}/versions` creates version `N+1` with `parent_version_id`, new artifact hash and `approval_inherited: false`. Versions bind source/target schema snapshot IDs, schema hashes, source/target connection IDs and artifact SHA-256. `mapping_versions` rows are immutable (trigger rejects UPDATE/DELETE); prior versions read back unchanged. Scope, least privilege, archive guards and audit events (`MAPPING_SET_CREATED`, `MAPPING_VERSION_CREATED`) enforced; audit metadata contains no raw source values. No destination write adapter and no P05 approval workflow exist. |
| RF-P03-01..03 | P03 review findings carried into gap ledger | Not fixed in P04 (out of scope): registered as `GAP-P04-01` (RF-P03-01 snapshot row insert boundary), `GAP-P04-02` (RF-P03-02 sensitive classification coverage, cross-referenced from `GAP-P03-06`) and `GAP-P04-03` (RF-P03-03 profiling resource boundaries), all OPEN. P03 review closure disposition applied: `GAP-P03-03` CLOSED. |

API endpoints (all tenant/project scoped through existing project access):

- `POST /api/v1/projects/{project_id}/mapping-sets`
- `GET /api/v1/projects/{project_id}/mapping-sets`
- `GET /api/v1/projects/{project_id}/mapping-sets/{set_id}`
- `POST /api/v1/projects/{project_id}/mapping-sets/{set_id}/versions`
- `GET /api/v1/projects/{project_id}/mapping-versions/{version_id}`
- `GET /api/v1/projects/{project_id}/mapping-versions/{version_id}/coverage`

New/changed source paths:

- `backend/app/db/migrations/0007_p04_mapping.sql`
- `backend/app/mapping/__init__.py`, `engine.py`
- `backend/app/services/mappings.py`, `backend/app/routes/mapping_routes.py`, `backend/app/main.py`
- `frontend/src/MappingWorkspace.tsx`, `ProjectWorkspace.tsx`, `projectApi.ts`
- `backend/tests/test_p04_mapping.py`, `backend/tests/test_w01_migrations.py`
- `backend/fixtures/p04/golden_labels.json` (provisional labels)

Architectural impact: additive. No new runtime dependency, worker, cloud
service, external storage or LLM call was added. P00–P03 behavior and the
legacy P01 mapping drafts remain unchanged.

## 3. Validation results

Commands were run from the repository root unless stated. Original evidence
rows below were recorded at `fd42abd297ca93fde95bdac9809feef69f447a1d`; the
corrected run at `a103d5bd8459ad6a776eff0d29c1fb254416452f` is shown in section 9
and supersedes the counts below.

| Check | Command | Timestamp (UTC) | Exit | Observed result | Log |
| --- | --- | --- | --- | --- | --- |
| Full backend regression (P00–P04) | `set -a; source .env; set +a; cd backend && P01_TEST_DATABASE_URL="$DATABASE_URL" ../.venv/Scripts/python.exe -m pytest -q` | 2026-12-27T07:28:14Z (original); corrected run in section 9 | 0 | Original: 121 passed, 1 warning in 72.71s. Corrected: **126 passed, 1 warning in 76.17s** | `logs/pytest-p04-full.log` |
| P00 regression only | `cd backend && ../.venv/Scripts/python.exe -m pytest -q tests/test_migration_workflow.py tests/test_llm_service.py` | 2026-12-27T07:28:14Z | 0 | **33 passed, 1 warning in 1.72s** | `logs/pytest-p00-regression.log` |
| Frontend production build | `cd frontend && npm run build` | 2026-12-27T07:28:14Z | 0 | `tsc && vite build` passed | `logs/frontend-build-p04.log` |
| Mapping engine, API, DB and restart validation | `set -a; source .env; set +a; .venv/Scripts/python.exe docs/phase-evidence/P04/scripts/p04_mapping_validation.py` | 2026-12-27 | 0 | **18/18 checks passed** on real PostgreSQL 16.16; clean 0001–0007, repeat SKIPPED; 21 tables / 202 constraints / 26 triggers; API process stopped and restarted with state retained | `logs/p04-mapping-validation.log`; `validation/P04_MAPPING_VALIDATION.json` |
| Mapping Studio browser walkthrough | `PLAYWRIGHT_CORE=<temp>/node_modules/playwright-core .venv/Scripts/python.exe docs/phase-evidence/P04/scripts/p04_ui_validation.py` | 2026-12-27 | 0 | **6 steps PASS, 6 screenshots**, 0 JavaScript page errors, API-UI parity assertions passed | `logs/p04-ui-validation-run.log`; `ui/P04_UI_WALKTHROUGH.json` |
| Tested commit recorded | `git rev-parse HEAD > logs/tested-commit.txt` | 2026-12-27 | 0 | `fd42abd297ca93fde95bdac9809feef69f447a1d` | `logs/tested-commit.txt` |

Test coverage by validation ID (all developer-reproduced, not reviewer-reproduced):

- **V04-01 PASS** — typed exact, alias, entity and compatibility rules; collision, misleading alias and incompatible type become `REVIEW_REQUIRED`; explicit dispositions required and validated; negative cases covered by `test_v04_01_exact_alias_review_and_explicit_dispositions`, `test_v04_01_negative_dispositions_roles_tenant_and_archived`, `test_v04_01_collision_misleading_alias_incompatible_type_unit` and validation script; RF-P04-01 and RF-P04-04 corrections covered by `test_rf_p04_01_*` and `test_rf_p04_04_*`.
- **V04-02 PASS** — identical inputs give identical artifact hash and field evidence; deterministic engine versioned; no provider call. `test_v04_02_scoring_versioned_deterministic_and_not_probability`; RF-P04-02 coverage correction covered by `test_rf_p04_02_coverage_consistency_unit`.
- **V04-03 PASS WITH LIMITATION** — independent metric computation over **provisional** labels gives zero wrong auto-accepts and coverage 5/7 (CRM) and 5/6 (academic); independent frozen golden labels and coverage threshold are OPEN. `test_v04_03_provisional_golden_metrics_zero_wrong_auto`. Independent-label authoring protocol prepared (`P04_INDEPENDENT_LABEL_PROTOCOL.md`), not executed.
- **V04-04 PASS** — immutable versioned drafts, binding, no inherited approval, prior version unchanged, scope/least privilege, direct-DB immutability, audit without raw values, restart persistence, no adapter/LLM side effects. `test_v04_04_immutability_audit_and_no_destination_or_ai_use`; RF-P04-03 correction covered by `test_rf_p04_03_stale_conflict_invalid_ids_and_concurrent_edit`.
- **V04-03 independent labels** — NOT_RUN (blocked; `GAP-P04-04`, `CQ-P04-01`).

Detailed result rows: `validation/P04_VALIDATION_RESULTS.csv`.

## 4. Database counts and migration evidence

- Clean isolated database: `APPLIED 0001`–`APPLIED 0007` (exit 0).
- Repeat migration: `SKIPPED` × 7 (exit 0).
- Schema after 0007: **21 tables, 202 constraints, 26 triggers**.
- New tables: `mapping_sets`, `mapping_versions`.
- Immutability trigger rejects UPDATE/DELETE on `mapping_versions`; active-project guard rejects new mapping rows for archived projects.

## 5. Mapping Studio UI and role journey

Screenshots in `docs/phase-evidence/P04/ui/`:

1. `01_mapping_studio_empty.png` — Analyst opens Mapping tab before any draft; empty state and rules visible.
2. `02_analyst_candidates_and_coverage.png` — Analyst generates candidates: 7 destination fields, coverage 5/7 (71.4%), 5 `AUTO_DIRECT`, 2 `REVIEW_REQUIRED`, per-object table, uncovered fields listed.
3. `03_analyst_evidence_drawer.png` — Evidence drawer for a `REVIEW_REQUIRED` field shows rule/alias/type/entity flags, candidate comparison table and score components (`p04-score-v1`).
4. `04_analyst_version_2_saved.png` — Analyst edits dispositions (COPY `TRANSFORM` with `parse_date` for incompatible date fields), saves immutable version 2; notice shows parent and version; coverage 7/7 (100%); version selector lists v1 and v2.
5. `05_mapping_validation_error.png` — `IGNORE_WITH_REASON` without reason shows sanitized backend validation error.
6. `06_reviewer_readonly_mapping.png` — Reviewer sees read-only Mapping Studio: generate/save/edit controls hidden, read-only note visible, v2 readback hash matches API, keyboard-focused evidence drawer works.

Walkthrough: 6 steps PASS, 0 JavaScript page errors, API-UI parity
assertions passed (artifact hash, coverage, read-only flags). UI is a
navigation aid; backend enforces permissions, validation and immutability.

## 6. Repomix and evidence integrity

| Item | Value |
| --- | --- |
| Generation source | Clean `git archive` of corrected tested commit `a103d5bd8459ad6a776eff0d29c1fb254416452f` |
| Repomix version | `repomix@1.19.0`, XML style |
| Included files | 117 |
| Tracked files at tested commit | 330 |
| Size | 1,126,037 bytes |
| SHA-256 | `2ee69eb1e1457b011cbe94c087e3d5a048c3d497a77981a30c17d7a2bfe1d3e8` |
| Coverage manifest | `repomix/P04_REPOMIX_MANIFEST.csv` (per tracked path: blob SHA, bytes, SHA-256, included flag, rationale) |
| Summary | `repomix/P04_REPOMIX_SUMMARY.json` |
| Security-excluded files | `.env.example` (placeholder template, separately reviewable), `backend/fixtures/p02/synthetic_accounts_p02.xlsx` (binary fixture), `frontend/package-lock.json` (default lockfile exclusion), `project_guide/CRM_Migration_Mapping_Intelligence_Guide.pdf` (binary PDF) |
| Paths included but missing from commit | None |
| Evidence manifest | `P04_EVIDENCE_MANIFEST.csv` and `SHA256SUMS` |

No credentials or customer data are present in committed files. Local `.env`
is gitignored and not committed. P04 tests and evidence use synthetic fixtures
and isolated synthetic databases only; no LLM provider is called.

## 7. Gap register and Customer Validation Queue updates

- `docs/gap-analysis/GAP_REGISTER.csv`: `GAP-P03-03` updated to CLOSED per P03 review; `GAP-P03-06` extended with RF-P03-02 cross-reference.
- New P04 rows: `GAP-P04-01` (RF-P03-01 snapshot row insert boundary, OPEN), `GAP-P04-02` (RF-P03-02 sensitive classification coverage, OPEN, extends GAP-P03-06), `GAP-P04-03` (RF-P03-03 profiling resource boundaries, OPEN), `GAP-P04-04` (provisional golden labels not independent/frozen, CUSTOMER_DECISION_PENDING), `GAP-P04-05` (alias catalog is versioned code constants, no admin/approval UI, OPEN), `GAP-P04-06` (no P05 approval workflow on mapping versions, OPEN deferred), `GAP-P04-07` (text→date compatibility requires explicit TRANSFORM, SAFE_TO_DEFER to P07).
- Inherited P00–P03 rows remain intact with historical status and dispositions.
- `docs/Customer_Validation_Queue/P04_Business_Questions.md` adds `CQ-P04-01`..`CQ-P04-07`.

## 8. Limitations and explicit status

| Area | Status | Note |
| --- | --- | --- |
| V04-01 candidate rules and dispositions | PASS | Developer-reproduced; reviewer reproduction outstanding |
| V04-02 deterministic evidence/confidence | PASS | Developer-reproduced |
| V04-03 precision/recall/coverage | PASS on PROVISIONAL labels | Evaluation code independent of engine, but labels derived from Set02 expected seed contract; NOT independent/frozen (`GAP-P04-04`, `CQ-P04-01`); coverage threshold not owner-approved |
| V04-04 immutable versioned drafts | PASS | Developer-reproduced; direct-DB immutability tested |
| Independent frozen golden-label evaluation | NOT_RUN | Blocked until owner supplies independent labels |
| P03 review findings RF-P03-01..03 fixes | NOT_RUN (out of scope) | Registered OPEN; P04 did not modify P03 discovery behavior |
| Customer data / production / destination writes | NOT_AUTHORIZED / NOT_RUN | Local synthetic only; no destination write adapter exists |
| P05 approval workflow | NOT_APPLICABLE | Out of P04 scope; no approval state exists on mapping versions |
| Independent reviewer reproduction, Repomix reconciliation, visual review | NOT_RUN | Outstanding reviewer verification activity |

Evidence classes used in this report: **REPRODUCED** = commands re-executed by
the developer against tested commit; **OBSERVED** = screenshot/log observation
from the developer walkthrough; **REPORTED** = inherited reviewer findings
recorded in the gap register; **NOT_RUN** = not executed and not claimed.

No customer or production deployment is authorized or claimed. P04 remains
submitted for independent owner review. No P05 work was started.

## 9. Bounded correction results (RF-P04-01..05)

Corrected tested commit `a103d5bd8459ad6a776eff0d29c1fb254416452f`; evidence
revision follows as an evidence-only commit. See `P04_FINAL_SUBMISSION.md` for
the requirement-wise correction table.

| Check | Command | Result | Log / evidence |
| --- | --- | --- | --- |
| Focused P04 tests | `cd backend && P01_TEST_DATABASE_URL="$DATABASE_URL" ../.venv/Scripts/python.exe -m pytest -q tests/test_p04_mapping.py` | **11 passed, 1 warning, exit 0** | `backend/tests/test_p04_mapping.py`; all 11 also pass in the full log |
| Full backend regression | `cd backend && P01_TEST_DATABASE_URL="$DATABASE_URL" ../.venv/Scripts/python.exe -m pytest -q` | **126 passed, 1 warning in 76.17s, exit 0** | `logs/pytest-p04-full.log` |
| P00 regression | `cd backend && ../.venv/Scripts/python.exe -m pytest -q tests/test_migration_workflow.py tests/test_llm_service.py` | **33 passed, 1 warning in 1.71s, exit 0** | `logs/pytest-p00-regression.log` |
| Frontend build | `cd frontend && npm run build` | passed, exit 0 | `logs/frontend-build-p04.log` |
| Mapping engine/API/DB/restart validation | `.venv/Scripts/python.exe docs/phase-evidence/P04/scripts/p04_mapping_validation.py` | **21/21 checks passed**; clean 0001–0007 APPLIED, repeat 7 SKIPPED; 21 tables / 202 constraints / 26 triggers; restart retains v2 | `validation/P04_MAPPING_VALIDATION.json`; `logs/p04-mapping-validation.log` |
| Browser walkthrough | `PLAYWRIGHT_CORE=... .venv/Scripts/python.exe docs/phase-evidence/P04/scripts/p04_ui_validation.py` | **6 steps PASS, 6 screenshots, 0 JS page errors** | `ui/P04_UI_WALKTHROUGH.json`; `logs/p04-ui-validation-run.log` |
| Repomix | `repomix@1.19.0` on clean archive of `a103d5b` | 117 included of 330 tracked; 1,126,037 bytes; SHA-256 `2ee69eb1e1457b011cbe94c087e3d5a048c3d497a77981a30c17d7a2bfe1d3e8` | `repomix/`; `logs/repomix.log` |
| Evidence manifest / checksums | `generate_evidence_manifest.py` | regenerated | `P04_EVIDENCE_MANIFEST.csv`; `SHA256SUMS` |

Correction evidence classes: all results above are **REPRODUCED** by the
developer. Reviewer reproduction, independent Repomix reconciliation and
independent visual review remain **NOT_RUN**. Independent golden labels remain
**NOT_RUN / BLOCKED**. Coverage is marked draft only; approval status is
`NOT_APPLICABLE_P04`; migration readiness is `NOT_EVALUATED`.
