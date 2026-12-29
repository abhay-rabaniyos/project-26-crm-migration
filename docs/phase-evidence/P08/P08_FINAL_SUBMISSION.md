# P08 final submission — zero-write simulation and readiness gate (corrected resubmission)

This is a developer resubmission after reviewer decision "P08: BOUNDED CORRECTIONS REQUIRED; P09: NOT YET AUTHORIZED". It does not claim reviewer acceptance or P09 authorization.

## Revisions

| Item | Reference |
| --- | --- |
| Source repository | https://github.com/abhay-rabaniyos/project-26-crm-migration |
| P07 evidence baseline | dd3c16a63fbfa5f53f84bf4d0581a98e59fc3d3e |
| Preserved P07 tested implementation | c438a41325f82f90b45be092614197639c486d55 |
| Original P08 tested commit | 4daabc13c68c186b2b5404c2530a5a2d627a12ce |
| Original P08 evidence commit | 20b1b255a069019be12940bc496a72a6c81aed49 |
| Corrected P08 tested commit | fb49a2fb0347e2c2519911fbc8004c4a98858a11 |
| Diff against original P08 tested commit (implementation paths) | 6 files, +765 / -7 |
| Approved instructions repo SHA | NOT_PROVIDED by owner; no value invented |
| Phase discussion link | NOT_PROVIDED by owner; no value invented |
| Governing files | P08 feeder, P08 validation workbook, Set02 domain/connector contracts, Set03 invariants/security; SHA-256 in `docs/phase-evidence/P08/source/instructions_sha256.txt` |

## Mandatory bounded corrections

### RF-P08-01 — Exclusion approval governance (HIGH)
- Proposed exclusions are stored as proposals and remain distinguishable from approved exclusions.
- New immutable table `simulation_exclusion_approvals` in `0013_p08_exclusion_approval.sql` binds approval to exact `package_sha256`, exact sorted exclusion rows and reasons (`exclusion_set_sha256`), exact exclusions JSON, author, and independent reviewer.
- New endpoint `POST /api/v1/projects/{project_id}/simulations/{simulation_id}/exclusion-approvals` is REVIEWER-only, active-project-only, and rejects self-approval.
- Proposed, unapproved, returned, wrong-package, or wrong-exclusion-set approvals cannot satisfy readiness: readiness returns BLOCKED with `EXCLUSION_APPROVAL_REQUIRED` and signoff/export are rejected 409 `SIMULATION_NOT_READY`.
- One decision per simulation; direct UPDATE/DELETE blocked by immutability trigger; maker-checker architecture preserved.
- Tests: `test_v08_02_invalid_row_blocks_until_approved_exclusion`, `test_rf_p08_01_returned_exclusion_approval_blocks_and_approval_is_immutable`, `test_rf_p08_01_no_exclusion_approval_without_proposed_exclusions`.

### RF-P08-02 — Export retrieval authorization (HIGH)
- Export creation, listing and retrieval all require explicit REVIEWER role with active project (`allowed_roles={"REVIEWER"}`, `require_active=True`).
- Unauthorized project-member analyst list/get return 403 `ROLE_NOT_ALLOWED`; denial is audited as `PROJECT_ACTION_DENIED`; reviewer read/list are audited (`SIMULATION_EXPORT_READ`, `SIMULATION_EXPORT_LISTED`); tenant/project scoping unchanged.
- Tests: assertions in `test_v08_01_v08_03_v08_05_end_to_end_ready_export_for_crm_and_second_domain`.

## Requirement and validation evidence

| Requirement | Validation | Reviewer assessment | Developer result after corrections | Evidence |
| --- | --- | --- | --- | --- |
| R08-01 | V08-01 | PASS WITH LIMITATIONS | PASS | `backend/tests/test_p08_simulation.py` |
| R08-02 | V08-02 | BOUNDED CORRECTION REQUIRED | PASS after RF-P08-01 | `test_v08_02_*`, `test_rf_p08_01_*` |
| R08-03 | V08-03 | PASS WITH LIMITATIONS | PASS | `test_v08_01_*`, `test_v08_02_invalid_row_blocks_until_approved_exclusion` |
| R08-04 | V08-04 | PASS WITH LIMITATIONS | PASS | `test_v08_04_*` |
| R08-05 | V08-05 | BOUNDED CORRECTION REQUIRED | PASS after RF-P08-02 | `test_v08_01_*`, `test_rf_p08_01_*` |

Updated matrix: `docs/phase-evidence/P08/P08_VALIDATION_RESULTS.csv`.

## Actual commands, environment and results

Environment: Windows git-bash, Python 3.12 virtualenv `backend/.venv`, local synthetic PostgreSQL at 127.0.0.1:5432.

```bash
cd backend
P01_TEST_DATABASE_URL="postgresql://p26:local-dev-only-p26-synthetic@127.0.0.1:5432/p26" .venv/Scripts/python.exe -m pytest tests/test_p08_simulation.py tests/test_w01_migrations.py -q
# 13 passed, 1 warning, exit 0, 35.29 seconds

P01_TEST_DATABASE_URL="postgresql://p26:local-dev-only-p26-synthetic@127.0.0.1:5432/p26" .venv/Scripts/python.exe -m pytest -q
# 174 passed, 1 warning, exit 0, 163.21 seconds

DATABASE_URL="postgresql://p26:local-dev-only-p26-synthetic@127.0.0.1:5432/p26" .venv/Scripts/python.exe -m app.db.migrate
# 0001-0012 skipped, 0013_p08_exclusion_approval applied, 13 migrations complete, exit 0

cd ..
npx --no-install repomix --style xml --output docs/phase-evidence/P08/repomix/repomix-output.xml --include "README.md,backend/**,frontend/src/**,frontend/index.html,frontend/package.json,frontend/tsconfig.json,frontend/vite.config.ts,ui_test_samples/**" --ignore "repomix-output.xml,frontend/node_modules/**,frontend/dist/**,backend/.venv/**,**/__pycache__/,**/.pytest_cache/,**/.env,**/*.pyc,docs/**,P001/**,md_files/**,temporal/**"
# 149 files, 1692871 bytes, SHA-256 9794762bbbe517173f8a6032b48144002a4ec65af03b0e4c098c9cc56faaf5ce, exit 0
```

## Negative and positive test outcomes
- Proposed exclusion alone: BLOCKED with EXCLUSION_APPROVAL_REQUIRED; signoff 409 SIMULATION_NOT_READY.
- Analyst exclusion approval: 403; reviewer approval with wrong package digest: 409 PACKAGE_CHECKSUM_MISMATCH; wrong exclusion set digest: 409 EXCLUSION_SET_MISMATCH.
- Reviewer APPROVED bound to exact package and exclusion set: readiness READY_FOR_APPROVAL; signoff and export succeed; export manifest includes APPROVED_VALID exclusion approval.
- Reviewer RETURNED: readiness BLOCKED; signoff 409; second decision on same simulation 409 EXCLUSION_APPROVAL_EXISTS; stored approval UPDATE/DELETE rejected as immutable.
- No proposed exclusions: exclusion approval request returns 409 NO_EXCLUSIONS_TO_APPROVE.
- Analyst export list/get: 403 ROLE_NOT_ALLOWED with PROJECT_ACTION_DENIED audit; reviewer list/get 200 with read audit; beta cross-tenant list denied.
- All earlier negative tests preserved: orphan relationship, invalid row without exclusion, unresolved mapping/mismatch, tamper checksum, input version invalidation, analyst signoff/export denial, absent execute route (404).

## Fresh Repomix and evidence artifacts
- Repomix: `docs/phase-evidence/P08/repomix/repomix-output.xml` (149 files, 1,692,871 bytes, SHA-256 `9794762bbbe517173f8a6032b48144002a4ec65af03b0e4c098c9cc56faaf5ce`).
- Manifest and summary: `docs/phase-evidence/P08/repomix/P08_REPOMIX_MANIFEST.csv`, `P08_REPOMIX_SUMMARY.json`.
- Validation: `docs/phase-evidence/P08/P08_VALIDATION_RESULTS.csv`.
- Logs: `docs/phase-evidence/P08/logs/p08f-focused-tests.log`, `p08f-backend-full-suite.log`, `p08f-migration-execution.log`.
- Correction report: `docs/phase-evidence/P08/P08_CORRECTION_REPORT.md`.
- Evidence manifest and SHA-256: `docs/phase-evidence/P08/P08_EVIDENCE_MANIFEST.csv`, `docs/phase-evidence/P08/SHA256SUMS`.

## Cumulative gap management
- GAP-P07-01/03/04/06 remain developer-reconciled in P08 pending reviewer evidence reconciliation; supporting tests and migration logs are present.
- Large workload/response-size: existing GAP-P08-01. Export retention/encryption/distribution: existing GAP-P08-02. Transformation/simulation UI: existing GAP-P07-08. No duplicate entries created.
- Added: GAP-P08-03 atomic readiness validation during signoff/export before P09 execution; GAP-P08-04 source-key masking before real customer data; GAP-P08-05 source snapshot integrity verification before P09 execution; GAP-P08-06 simulation engine version invalidation; GAP-P08-07 exact approval and identity registry binding before P09 execution.
- All unresolved P07 and earlier gaps retained in `docs/gap-analysis/GAP_REGISTER.csv`.

## UI/UX disposition
SKIP. No frontend changes. P08 backend delivery is unchanged for UI purposes and is accepted for proceeding with bounded UI/UX preparation through the planned dedicated exercise. Accepted backend contracts are not disrupted beyond the two bounded corrections.

## Limitations and NOT_VERIFIED items
- Independent runtime: NOT_VERIFIED.
- Complete Repomix integrity and sanitization: NOT_VERIFIED.
- Clean-environment migration: NOT_VERIFIED.
- Complete feeder provenance: NOT_VERIFIED.
- Full cumulative gap reconciliation: PENDING.
- Production qualification: NOT_AUTHORIZED.
- No destination execution or production customer-data processing is authorized. Readiness, exclusion approval and signoff are recommendations only; no execute route exists.
