# P04 — Deterministic entity and field mapping

Evidence folder for P04. Status: **corrected baseline submitted for bounded review** (independent evaluation remains pending).

| Item | Reference |
| --- | --- |
| Approved starting revision | `19a937e2b994c489159e12dd30bcdacbdbf42081` |
| Initial tested implementation commit | `fd42abd297ca93fde95bdac9809feef69f447a1d` |
| Corrected tested implementation commit | `a103d5bd8459ad6a776eff0d29c1fb254416452f` |
| Final correction submission | `P04_FINAL_SUBMISSION.md` |
| Independent-label authoring protocol | `P04_INDEPENDENT_LABEL_PROTOCOL.md` (prepared, not executed) |
| Completion report | `P04_COMPLETION_REPORT.md` |
| Decisions and provenance | `P04_DECISION_DISPOSITIONS_AND_PROVENANCE.md` |
| Validation results | `validation/P04_VALIDATION_RESULTS.csv` |
| Mapping engine/API/DB validation | `validation/P04_MAPPING_VALIDATION.json`; `logs/p04-mapping-validation.log` (21/21 checks, corrected) |
| Full backend regression | `logs/pytest-p04-full.log` — 126 passed, 1 warning, exit 0 |
| P00 regression | `logs/pytest-p00-regression.log` — 33 passed, exit 0 |
| Frontend build | `logs/frontend-build-p04.log` — passed, exit 0 |
| Browser walkthrough | `ui/P04_UI_WALKTHROUGH.json`; 6 screenshots in `ui/`; `logs/p04-ui-validation-run.log` |
| Repomix | `repomix/repomix-output.xml`; SHA-256 `2ee69eb1e1457b011cbe94c087e3d5a048c3d497a77981a30c17d7a2bfe1d3e8`; 117 included of 330 tracked at corrected commit; `repomix/P04_REPOMIX_MANIFEST.csv`; `repomix/P04_REPOMIX_SUMMARY.json` |
| Evidence manifest | `P04_EVIDENCE_MANIFEST.csv`; `SHA256SUMS` |
| Source provenance checksums | `source/instructions_sha256.txt` |
| Gap register | `docs/gap-analysis/GAP_REGISTER.csv` (P04 rows `GAP-P04-01`..`GAP-P04-12`; RF-P04-01..05 at `GAP-P04-08`..`GAP-P04-12`, corrected and closed) |
| Customer validation queue | `docs/Customer_Validation_Queue/P04_Business_Questions.md` |

All results are developer-reproduced. Reviewer reproduction, independent
Repomix reconciliation and independent visual review are outstanding. Golden
mapping labels used for W03 metrics are **PROVISIONAL_NOT_INDEPENDENT**; no
independent golden evaluation is claimed. No credentials, customer data,
destination writes or production connectivity are included. No P05 work was
started.
