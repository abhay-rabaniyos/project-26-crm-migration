# P08 final submission — zero-write simulation and readiness gate

This is a developer submission. It does not claim reviewer acceptance or P09 authorization.

## Revisions

| Item | Reference |
| --- | --- |
| Approved phase | P08 Zero-write simulation and readiness gate |
| P08 starting baseline | dd3c16a63fbfa5f53f84bf4d0581a98e59fc3d3e (accepted P07 evidence revision) |
| Accepted P07 tested implementation preserved | c438a41325f82f90b45be092614197639c486d55 |
| P08 tested commit | 4daabc13c68c186b2b5404c2530a5a2d627a12ce |
| Approved instructions repository SHA | NOT_PROVIDED by the owner; no value is invented |
| Phase discussion URL | NOT_PROVIDED by the owner; no value is invented |
| Governing supplied files | P08_Feeder.md, P08_Validation.md, Set03 invariants/security, Set02 domain/connector contracts; SHA-256 in source/instructions_sha256.txt |

## Requirement and validation evidence

| Requirement | Validation | Developer result | Evidence |
| --- | --- | --- | --- |
| R08-01 | V08-01 | PASS | backend/tests/test_p08_simulation.py |
| R08-02 | V08-02 | PASS | backend/tests/test_p08_simulation.py |
| R08-03 | V08-03 | PASS | backend/tests/test_p08_simulation.py |
| R08-04 | V08-04 | PASS | backend/tests/test_p08_simulation.py |
| R08-05 | V08-05 | PASS | backend/tests/test_p08_simulation.py |

## Actual commands, environment and results

Environment: Windows git-bash, Python 3.12 virtualenv backend/.venv, local synthetic PostgreSQL at 127.0.0.1:5432.

```bash
cd backend
P01_TEST_DATABASE_URL="postgresql://p26:local-dev-only-p26-synthetic@127.0.0.1:5432/p26" .venv/Scripts/python.exe -m pytest tests/test_p08_simulation.py tests/test_w01_migrations.py -q
# 11 passed, 1 warning, exit 0

P01_TEST_DATABASE_URL="postgresql://p26:local-dev-only-p26-synthetic@127.0.0.1:5432/p26" .venv/Scripts/python.exe -m pytest -q
# 172 passed, 1 warning, exit 0, 143.97 seconds

DATABASE_URL="postgresql://p26:local-dev-only-p26-synthetic@127.0.0.1:5432/p26" .venv/Scripts/python.exe -m app.db.migrate
# 0001-0011 skipped, 0012 applied, 12 migrations complete, exit 0

cd ..
npx --no-install repomix --style xml --output docs/phase-evidence/P08/repomix/repomix-output.xml --include "README.md,backend/**,frontend/src/**,frontend/index.html,frontend/package.json,frontend/tsconfig.json,frontend/vite.config.ts,ui_test_samples/**" --ignore "repomix-output.xml,frontend/node_modules/**,frontend/dist/**,backend/.venv/**,**/__pycache__/,**/.pytest_cache/,**/.env,**/*.pyc,docs/**,P001/**,md_files/**,temporal/**"
# 148 files, 1662091 bytes, SHA-256 8da707a80356eb55072921e05e34bfcc2b4df1a4555c7e4124faa0d24ce2a6fd, exit 0
```

## Negative and failure tests
- Blocked academic fixture with orphan relationship E03 -> L99: readiness BLOCKED with UNRESOLVED_RELATIONSHIP; signoff/export rejected 409 SIMULATION_NOT_READY.
- Invalid row without approved exclusion: BLOCKED with INVALID_ROWS_WITHOUT_APPROVED_EXCLUSION; approved exclusion makes selected rows reconcile and export only transformed eligible rows.
- Generated unmapped mapping plus extra unmapped source object: UNRESOLVED_REQUIRED_MAPPING, MISMATCHED_ROW_COUNT, MAPPING_APPROVAL_REQUIRED.
- Rules version change, mapping version supersession, source snapshot version change, schema snapshot version change and relationship plan version change each produce BLOCKED readiness and stale signoff.
- Tampered expected checksum rejected 409 PACKAGE_CHECKSUM_MISMATCH; stored package checksum recomputed; direct UPDATE rejected by immutability trigger.
- Analyst signoff/export denied 403; cross-tenant beta analyst denied; POST /simulations/{id}/execute returns 404.

## Independent fixture reconciliation
Tests independently derive selected source inventory from snapshot_rows and compare against transformation artifact dispositions. Result: selected rows = transformed + held + rejected + excluded; unexplained rows = 0; staging rows contain only TRANSFORMED destination-shaped rows with source key and version lineage.

## Evidence artifacts
- Validation: docs/phase-evidence/P08/validation/P08_VALIDATION_RESULTS.csv
- Migration log: docs/phase-evidence/P08/logs/p08-migration-execution.log
- Full suite log: docs/phase-evidence/P08/logs/p08-backend-full-suite.log
- Repomix: docs/phase-evidence/P08/repomix/repomix-output.xml
- Repomix manifest and summary: docs/phase-evidence/P08/repomix/
- Evidence manifest and SHA-256: docs/phase-evidence/P08/P08_EVIDENCE_MANIFEST.csv, SHA256SUMS
- Gap register: docs/gap-analysis/GAP_REGISTER.csv (GAP-P07-01/03/04/06 reconciled; P08 observations logged)
- Customer validation queue: docs/Customer_Validation_Queue/P08_Business_Questions.md

## UI disposition
SKIP. No frontend changes. P08 provides backend simulation workspace, readiness, signoff and export APIs. UI remains deferred under GAP-P07-08.

## Sanitization
Repomix excludes local .env, virtual environments, node_modules, build output, caches, binary fixtures, lockfile, PDF guide, docs, P001 and md_files. No credentials, customer values or local paths are included.

## Limitations and NOT_VERIFIED items
- Independent runtime reproduction: NOT_VERIFIED.
- Independent complete Repomix verification and sanitization: NOT_VERIFIED.
- Independent clean-environment migration reproduction: NOT_VERIFIED.
- Pinned instruction revision and complete feeder provenance: NOT_PROVIDED by the owner; no value invented.
- UI/UX role journey: SKIP (no UI change; deferred under GAP-P07-08).
- Production and real customer-data qualification: NOT_AUTHORIZED.
- No migration execution route exists; readiness and signoff do not grant execution permission.
