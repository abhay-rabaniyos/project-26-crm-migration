# P04 Decision Dispositions and Documentation Provenance

Prepared 2026-12-27 under the owner P04 authorization posted in this thread.
P04 was executed in the published work-item order P04-W01 to P04-W04. This
file records the baseline, provenance mechanism, inherited decision
dispositions and reference-to-code dispositions.

## 1. Accepted baseline references

| Item | Accepted reference |
| --- | --- |
| Application repository | https://github.com/abhay-rabaniyos/project-26-crm-migration |
| Approved P04 starting revision (local main HEAD before edits) | `19a937e2b994c489159e12dd30bcdacbdbf42081` |
| Initial P04 tested implementation commit | `fd42abd297ca93fde95bdac9809feef69f447a1d` |
| Corrected P04 tested implementation commit | `a103d5bd8459ad6a776eff0d29c1fb254416452f` |
| Previous P03 tested implementation | `89c4aecbb0934858039fb1c82a218e681d59d458` |
| Governing documentation baseline | Project 26 EDMTIP v1.0.1 — Sets 01–04 supplied locally |
| P04 phase post / discussion URL | **NOT_PROVIDED_PENDING** — no P04 discussion URL or independent instructions-repository SHA was supplied. No value is invented. |
| Owner authorization evidence | P04 authorization text in this thread (P04 requirements, work items W01–W04 in order, conditions, evidence requirements); retained in the task record and summarized in this file |

## 2. Governing instructions provenance

| Provenance item | P04 record |
| --- | --- |
| Exact supplied document version | Project 26 EDMTIP v1.0.1 (Revision Manifest v1.0.1; Requirement Coverage Report v1.0.1) |
| P04-specific documents read | `Phase_Feeders/P04_Feeder.md` (`97651069...`); `Set04/Phase_Validation/P04_Validation.md` (`75c71fcb...`); `Set03/01_Invariants_and_Safety.md` (`7f3b105d...`); `Set03/03_Security_Data_and_Operations.md` (`969fd7da...`) |
| SHA-256 of governing documentation archives | `source/instructions_sha256.txt`: Set01 `45fd2b51...`, Set02 `92ccede3...`, Set03 `78a57ba4...`, Set04 `713417a9...`; revision manifest `9b212590...`; coverage report `83f3c59b...`; simulation HTML `6bab280e...` |
| Mechanism | Approved alternative mechanism: exact supplied version and filenames, SHA-256 of local supplied files, and approval text. No instructions-repository revision is invented. |
| P04 tested commit reference | Corrected: `a103d5bd8459ad6a776eff0d29c1fb254416452f`; fresh Repomix SHA-256 `2ee69eb1e1457b011cbe94c087e3d5a048c3d497a77981a30c17d7a2bfe1d3e8`. Previous tested commit `fd42abd297ca93fde95bdac9809feef69f447a1d` had Repomix SHA-256 `2b87590b77ac577dda74480455a577a3986f456ac654b5df4538e75f2e7f8b9f`. |

## 3. Approved decision dispositions relevant to P04

| Decision | Disposition | P04 implementation record |
| --- | --- | --- |
| DEC-02 | Retain Python/FastAPI, React/TypeScript and PostgreSQL stack; no worker implementation. | Stack unchanged. Additive migration `0007_p04_mapping.sql`; no new dependency; no worker, cloud or external storage introduced. |
| DEC-03 | CSV, XLSX and PostgreSQL read-only connectors for V1. | P04 consumes existing immutable schema snapshots; no connector change. |
| DEC-04 | Source and destination inspection remain read-only; no external destination writes. | P04 reads schema metadata only; no destination write adapter or external write path exists. |
| DEC-06 | Customer residency, retention, backup and recovery decisions remain open; local synthetic development authorized. | Only local synthetic fixtures and isolated synthetic PostgreSQL databases used. Customer-specific questions recorded in `CQ-P04-01..07`. |
| DEC-07 | Golden labels independent; second domain academic or retail; owner / P04. | P04 supplies provisional CRM and academic mapping fixtures/labels for engineering validation only; labels are explicitly `PROVISIONAL_NOT_INDEPENDENT` and derived from the supplied Set02 expected seed contract. Independent frozen labels and business ownership remain OPEN (`GAP-P03-08`, `GAP-P04-04`, `CQ-P04-01`). Owner review approved the independent-label authoring protocol for preparation (`P04_INDEPENDENT_LABEL_PROTOCOL.md`); the protocol is not executed. Zero wrong auto-accept is retained for frozen release fixtures; no coverage percentage is approved. |
| DEC-08 | Workload targets 100,000 records, 10 tables and five concurrent projects are provisional engineering qualification targets. | P04 validated on bounded synthetic schemas; scale/concurrency qualification not run. |
| DEC-12 | Separate production activation approval remains mandatory. | No customer data, production connectivity, production identity or deployment was added or claimed. |

## 4. Authorized P04 conditions and how they were met

| Condition | Implementation / evidence |
| --- | --- |
| W01–W04 in published order | Implemented and validated in order: candidates/dispositions (W01), evidence/versioned scoring (W02), independent metrics (W03), immutable versions/binding/no inherited approval (W04). |
| Use exact typed matches, approved aliases, entity evidence and compatibility checks | Deterministic engine `p04-engine-v1`/`p04-rules-v1` encodes only these rule sources; no heuristic or LLM authority. |
| REVIEW_REQUIRED on collision, misleading alias, incompatible type | Blocking reason codes (`CANDIDATE_COLLISION`, `MISLEADING_ALIAS`, `TYPE_INCOMPATIBLE`) force `REVIEW_REQUIRED`; unit and validation tests cover all three. |
| Explicit UNMAPPED/IGNORE_WITH_REASON/DEFAULT/TRANSFORM/LOOKUP; no silent mapping | Disposition validation requires exactly one explicit disposition per destination field; missing returns `422 MAPPING_DISPOSITION_MISSING`; parameters validated. |
| No AI-driven auto approval, no destination writes, no P05 approval workflow | No LLM/provider call exists in mapping code; no destination adapter; no approval route/state on mapping versions; `approval_inherited=false` asserted. |
| No fixes for RF-P03-01/02/03 | P03 discovery/profile code unchanged; findings recorded as OPEN in `GAP-P04-01..03`. |
| Tenant/project scope, least privilege, audit, immutable versions, no raw values in logs/artifacts | All routes use project access checks; reviewer create 403; cross-tenant read 404; direct-DB update rejected; audit metadata free of raw values; artifacts store schema metadata, field names and candidate rules only (no raw data rows). |
| Preserve prior accepted behavior | Full P00–P04 regression 121 passed; P00 subset 33 passed; legacy P01 `mapping_drafts` unchanged. |

## 5. Reference dispositions

| Reference | Guidance | P04 disposition | Code evidence / drift check |
| --- | --- | --- | --- |
| P04 feeder W01–W04 and V04-01..04 | Deterministic mapping candidates, evidence, independent metrics, immutable versions | **ADAPT** to local contracts (`AUTO_DIRECT`, `REVIEW_REQUIRED`, explicit dispositions, `score_rank` rank-not-probability). | `backend/app/mapping/engine.py`; `frontend/src/MappingWorkspace.tsx`; no vendor clone, no external write. |
| Set02 expected seed contract | Used as fixture source for target schemas and provisional labels | **ADOPT with limitation** — provisional only, marked `PROVISIONAL_NOT_INDEPENDENT`; not treated as independent golden labels. | `backend/fixtures/p04/golden_labels.json`; `GAP-P04-04`; `CQ-P04-01`. |
| Set02 screen contracts: Mapping Studio analyst/reviewer | Candidates, evidence, coverage and read-only role view | **ADAPT** — Mapping Studio tab after Discovery with generate, coverage dashboard, field mapping table, evidence drawer, disposition editing and read-only reviewer view. | `ui/P04_UI_WALKTHROUGH.json`; screenshots 01–06. |

Reference-to-code drift check found no out-of-scope reference-driven behavior:
no AI auto-approval, no approval workflow, no destination write, no silent
mapping, no inferred/approved status changes to P03 artifacts.

## 6. Scope exclusions preserved

No destination writes, no P05 approval workflow, no P03 finding fixes, no LLM
provider authority, no production authentication, no cloud infrastructure, no
P05 work started. Legacy P01 advisory mapping and submission workflow behavior
is preserved by additive changes only.

## 7. Bounded correction record (RF-P04-01..05)

Prepared 2026-12-27 under the independent P04 review disposition "CORRECTIONS
REQUIRED — BOUNDED SCOPE". No architectural redesign, no extra product scope and
no migration change were made. Term `ALIAS_COLLISION` was reconciled to engine
code `CANDIDATE_COLLISION`.

| Finding | Correction | Test / evidence |
| --- | --- | --- |
| RF-P04-01 | Server-side AUTO_DIRECT eligibility rejection; source-reuse collision rejection; selected-candidate evidence consistency | `test_rf_p04_01_blocked_candidate_auto_direct_rejected_api`; `test_rf_p04_01_auto_source_collision_rejected_unit` |
| RF-P04-02 | One binding validity rule for coverage, auto counts and uncovered lists; invalid bindings excluded; draft-only coverage labels | `test_rf_p04_02_coverage_consistency_unit`; validation script |
| RF-P04-03 | `expected_parent_version_id` binding; row-locked atomic allocation; 409 conflict; ownership and scope checks | `test_rf_p04_03_stale_conflict_invalid_ids_and_concurrent_edit`; validation script |
| RF-P04-04 | Scalar type-compatible defaults; approved transform operation allowlist; safe lookup reference validation; code and SQL rejected; execution validation remains P07 limitation | `test_rf_p04_04_disposition_parameter_validation` |
| RF-P04-05 | Validation CSV test names corrected; terminology reconciled; final submission and independent-label protocol added; fresh Repomix from corrected commit | `P04_FINAL_SUBMISSION.md`; `P04_INDEPENDENT_LABEL_PROTOCOL.md`; `validation/P04_VALIDATION_RESULTS.csv` |

Corrected tested commit: `a103d5bd8459ad6a776eff0d29c1fb254416452f`.
Corrected Repomix SHA-256:
`2ee69eb1e1457b011cbe94c087e3d5a048c3d497a77981a30c17d7a2bfe1d3e8`.
Evidence-only revisions after this commit record commands and results. Push was
not performed by the correction step; publication status is recorded in the
handoff message.
