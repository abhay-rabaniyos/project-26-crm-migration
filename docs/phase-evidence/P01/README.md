# P01-W01 evidence index

Phase: P01 — Enterprise foundation and scoped projects. Work item: **P01-W01
(R01-01) only**. Status: validated, committed as `2ba9cbb4f8363f8ad383df2405bcb662642904dd`
and pushed to the FDE Project 26 repository `main` on 2026-12-25; owner review
pending. A follow-up docs commit records the push and adds no runtime changes.

| Path | Content |
| --- | --- |
| `P01_W01_REPORT.md` | Full W01 report: authorization, changed files, schema, commands, results, limits, handoff |
| `P01_W02_W04_REPORT.md` | W02–W04 backend report: grants, reviewer independence, lifecycle, durable audit, advisory compatibility and limits |
| `validation/P01_W02_W04_VALIDATION_RESULTS.csv` | Row-level W02–W04 checks; V01-02..04 PASS, V01-01 PARTIAL for worker bypass |
| `logs/pytest-p01-w02-w04-full.log` | Full backend suite with real PostgreSQL: 81 passed, exit 0 |
| `logs/migration-cli-0002.log` | Clean apply and repeat skip for migrations 0001 and 0002; 10 tables, 71 constraints |
| `P01_W01_GITHUB_COMMENT.md` | Short evidence text suitable for a GitHub progress comment (post on the Project 26 repository) |
| `P01_REVIEW_RESPONSE.md` | Response to owner review comments: repository references, tested-source reconciliation, Repomix checksum and coverage, evidence references |
| `repomix/repomix-output.xml` | Fresh sanitized Repomix of tested commit `2ba9cbb`, SHA-256 `1a5584ac4bc0e800491700d54a868b265e53b4c70bb5ed3271a9954367c053ff` (64 files included of 135 tracked) |
| `repomix/P01_REPOMIX_MANIFEST.csv` / `P01_REPOMIX_SUMMARY.json` | Repomix-to-source coverage: per-file commit mode, blob SHA, bytes, SHA-256, included flag, rationale |
| `validation/P01_W01_VALIDATION_RESULTS.csv` | Row-level W01 checks plus V01-01 PARTIAL and V01-02..04 NOT_RUN |
| `source/instructions_sha256.txt` | SHA-256 of supplied local governing instruction files |
| `logs/starting-state.txt` | Starting branch/HEAD, pre-evidence status and diff stat |
| `logs/pytest-p00-regression.log` | Accepted P00 regression tests, 33 passed, exit 0 |
| `logs/pytest-p01-full.log` | Full W01 suite against real PostgreSQL, 63 passed, exit 0 |
| `logs/migration-cli.log` | Clean migration APPLIED, repeat SKIPPED, tables and constraints |
| `logs/compose-postgres.log` | Compose config, postgres healthy, version and image digest |
| `logs/compose-live-smoke.log` | Compose backend health and live tenant isolation/denial smoke |
| `logs/git-push.txt` | Commit `2ba9cbb` and push result to the FDE Project 26 repository |
| `logs/pytest-p01-full-at-tested-commit.log` | Full backend suite on a clean archive of exact commit `2ba9cbb`, real PostgreSQL: 63 passed, exit 0 |
| `logs/source-reconciliation.log` | Commit relationship `309b67f..2ba9cbb..1a78058` and runtime/test diff check |
| `logs/repomix.log` / `logs/repomix-summary.log` | Repomix generation output and coverage summary |
| `logs/pip-freeze.txt` | Resolved Python environment for the tested run |
| `P01_EVIDENCE_MANIFEST.csv` / `SHA256SUMS` | Hashes of evidence files |

Governing authorization and related records:

- `docs/REPO_LINKAGE.md` (P01-W01 linkage fields)
- `docs/DATABASE_SETUP.md` (database setup and local configuration)
- `docs/gap-analysis/GAP_REGISTER.csv` (GAP-P01-01..04)
- `docs/Customer_Validation_Queue/P01_Business_Questions.md` (CQ-P01-01..04)
