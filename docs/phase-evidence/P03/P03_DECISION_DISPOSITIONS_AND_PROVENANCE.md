# P03 Decision Dispositions and Documentation Provenance

Prepared 2026-12-26 under the approved P03 authorization posted with the P02
closure review. P03 was executed in the published work-item order P03-W01 to
P03-W04. This file records the baseline, provenance mechanism, inherited
decision dispositions and reference-to-code dispositions.

## 1. Accepted baseline references

| Item | Accepted reference |
| --- | --- |
| Application repository | https://github.com/abhay-rabaniyos/project-26-crm-migration |
| Evidence repository | https://github.com/abhay-rabaniyos/project-26-review-evidence |
| Approved P03 starting revision (local main HEAD before edits) | `65f27c05f6998beaafeeaddf7993f632622d9e7c` |
| Exact P03 tested implementation commit | `89c4aecbb0934858039fb1c82a218e681d59d458` |
| Previous P02 tested implementation | `d6c5e2ef674584df9b7bcd71161ba09e271be9df` |
| Governing documentation baseline | Project 26 EDMTIP v1.0.1 — Sets 01–04 supplied locally |
| P03 phase post / discussion URL | **NOT_PROVIDED_PENDING** — no P03 discussion URL or independent instructions-repository SHA was supplied. No value is invented. |
| Owner authorization evidence | P02 closure review authorization text for P03 execution in this thread (P03 requirements, work items and conditions); retained in the task record and summarized in this file |

## 2. Governing instructions provenance

| Provenance item | P03 record |
| --- | --- |
| Exact supplied document version | Project 26 EDMTIP v1.0.1 (Revision Manifest v1.0.1; Requirement Coverage Report v1.0.1) |
| P03-specific documents read | `Phase_Feeders/P03_Feeder.md` (`9ae8a97f...`); `Set04/Phase_Validation/P03_Validation.md` (`f461ce92...`); `Set03/01_Invariants_and_Safety.md` (`7f3b105d...`); `Set03/03_Security_Data_and_Operations.md` (`969fd7da...`); Set02 UI reference register and screen contracts (`06_UI_Reference_Register.md`, `05_UI_Reference_and_Screen_Contracts.md`) |
| SHA-256 of governing documentation archives | `source/instructions_sha256.txt`: Set01 `45fd2b51...`, Set02 `92ccede3...`, Set03 `78a57ba4...`, Set04 `713417a9...`; revision manifest `9b212590...`; coverage report `83f3c59b...`; simulation HTML `6bab280e...` |
| Mechanism | Same bounded alternative mechanism approved for P02: exact supplied version and filenames, SHA-256 of local supplied files, and the approval text. No instructions-repository revision is invented. |
| P03 tested commit reference | `89c4aecbb0934858039fb1c82a218e681d59d458`; fresh Repomix SHA-256 `918643fa1512bc5dfcf2367d24aa4e680c5d132a170d3b123d947b2defe60830` |

## 3. Approved decision dispositions relevant to P03

| Decision | Disposition | P03 implementation record |
| --- | --- | --- |
| DEC-02 | Retain Python/FastAPI, React/TypeScript and PostgreSQL stack; no worker implementation. | Stack unchanged. Additive migration `0006_p03_discovery_profiling.sql`; no new dependency; no worker, cloud or external storage introduced. |
| DEC-03 | CSV, XLSX and PostgreSQL read-only connectors for V1. | P03 consumes existing approved connectors and snapshot contract; no new connector type added. |
| DEC-04 | Source and destination inspection remain read-only; no external destination writes. | Profiling and discovery operate only on persisted application snapshot rows and metadata. No external write path was added. |
| DEC-06 | Customer residency, retention, backup and recovery decisions remain open; local synthetic development authorized. | Only local synthetic fixtures and isolated synthetic PostgreSQL databases used. Customer masking/classification/export policies recorded as OPEN in `docs/Customer_Validation_Queue/P03_Business_Questions.md`. |
| DEC-07 | Golden labels independent; second domain academic or retail; owner / P04. | Academic sample-domain schemas (`academic_source_students`, `academic_source_enrolments`) were normalized as part of V03-01. Golden-label and second-domain business selection remains OPEN (CQ-P03-05 / GAP-P03-08); no golden labels were invented. |
| DEC-08 | Workload targets 100,000 records, 10 tables and five concurrent projects are provisional engineering qualification targets. | Profiling defaults `P03_EXACT_ROW_LIMIT=10000` and `P03_SAMPLE_ROWS=1000`; bounded golden datasets and existing P02 row limits used. Five-project concurrency not load-qualified. |
| DEC-12 | Separate production activation approval remains mandatory. | No customer data, production connectivity, production identity or deployment was added or claimed. |

## 4. Authorized P03 conditions and how they were met

| Condition | Implementation / evidence |
| --- | --- |
| Preserve accepted connector architecture and P00–P02 behavior | Additive row-sink hook in approved adapters; full P00–P03 suite passes (115 passed); P00 regression 33 passed; P02 preview endpoint unchanged. |
| Resolve RF-P02-03 before dependent full-dataset profiling | Complete rows stream to `snapshot_row_staging` during capture and are copied into immutable `snapshot_rows` in the publish transaction. Profiling and masked preview read exactly the snapshot version rows. Closure evidence: `validation/P03_DISCOVERY_VALIDATION.json` and test `test_rf_p02_03_complete_dataset_beyond_preview_source_change_and_versioning`. |
| No mapping approval, inferred FK enforcement or external writes | Inferred candidate keys carry `status=INFERRED`, `enforced=false`; no mapping approval route added; no external write path added. |
| No production connectivity, no AI authority / provider exposure | No LLM provider call is made by discovery or profiling; sensitive values are excluded from profiles, audit metadata, logs, exports (none implemented) and any provider request surface. |
| Preserve tenant/project scope, immutability, least privilege, audit | Tenant/project checks on every discovery route; cross-tenant returns 404/403; immutable triggers on schema snapshots, profiles, diffs, stale markers and rows; archive guards; audit events for profile/diff/masked preview access without raw sensitive values. |

## 5. Reference dispositions (Set 02 visual register / screen contracts)

| Reference | Register guidance | P03 disposition | Code evidence / drift check |
| --- | --- | --- | --- |
| REF-01 (Microsoft Learn copy-activity monitoring screenshot, P02/P03 analyst/operator) | ADAPT overview stats with stage timings and error drill-down; show snapshots; reject generic write commands and unscoped diagnostics. | **ADAPT** — Discovery shows snapshot-linked schema/profile/diff evidence, bounded aggregate statistics, sanitized error banner and role read-only state. Generic write/command surfaces and unscoped diagnostics are absent. | `frontend/src/DiscoveryWorkspace.tsx`; `ui/02_analyst_schema_profile_masked_preview.png`, `ui/03_analyst_schema_drift_stale_markers.png`, `ui/04_analyst_diff_error_state.png`. No write action exists; compare/profile/normalize are ANALYST-only on active project. |
| Astera quick-profile documentation (field statistics preview) | ADOPT aggregate-first concept. | **ADOPT** — profile statistics table leads with null/duplicate/length/range/parseability aggregates, default masked sample preview placed before profiles, raw values not required for quality facts. Adapted to local contract labels (`EXACT` / `SAMPLED · SAMPLE ESTIMATE`, `INFERRED`, `UNKNOWN`, `MASKED`). | `frontend/src/DiscoveryWorkspace.tsx`; `backend/app/discovery/profiling.py`; `ui/02_analyst_schema_profile_masked_preview.png`. No vendor UI clone or external link dependency introduced. |
| Set 02 screen contract: Discovery P03 analyst profile | Entity counts, schema diffs, masked preview; sample vs full label; unknown constraints. | **ADAPT** — implemented all listed elements in the Discovery tab; reviewer sees read-only masked view with normalize/profile/unmask controls absent. | `ui/P03_UI_WALKTHROUGH.json` parity assertions; `ui/05_reviewer_readonly_masked_discovery.png`. |

Reference-to-code drift check found no out-of-scope reference-driven behavior:
no command console, no write interaction, no unmasked default, no inferred
constraint shown as declared.

## 6. Scope exclusions preserved

No mapping approval, no inferred FK enforcement, no external writes, no LLM
provider authority, no P04 work, no production authentication, no cloud
infrastructure. Frozen P02 behavior is preserved by additive changes only;
the P02 preview endpoint remains masked-preview-bounded as before.
