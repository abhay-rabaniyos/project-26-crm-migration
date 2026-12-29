import csv
from pathlib import Path

path = Path("docs/gap-analysis/GAP_REGISTER.csv")
rows = list(csv.DictReader(path.open(encoding="utf-8", newline="")))
fields = list(rows[0].keys())
updates = {
    "GAP-P081-01": {
        "status": "OPEN",
        "actual_observation": "Official vendor docs reviewed as TEXT_ONLY; no competitor screenshots captured in P08.1 increment",
        "decision_now": "Retain as nonblocking UX research gap; capture permitted screenshots separately or accept text-only fallback",
    },
    "GAP-P081-02": {
        "status": "CLOSED_PENDING_REVIEW",
        "tested_commit": "14fb010a823dd160eba31536e927dc854f40346c",
        "actual_observation": "Real browser: CRM valid and invalid-row exclusion paths, academic orphan blocked path, reviewer exclusion approval, signoff and export verified; negative API checks 14/14",
        "evidence_ref": "docs/phase-evidence/P08.1/P08.1_COMPLETION_REPORT.md;docs/phase-evidence/P08.1/screenshots/;docs/phase-evidence/P08.1/logs/negative-api-checks.log",
        "decision_now": "Developer-closed; independent browser reproduction requested",
    },
    "GAP-P081-03": {
        "status": "OPEN",
        "tested_commit": "14fb010a823dd160eba31536e927dc854f40346c",
        "actual_observation": "Five AFTER screenshots captured; no BEFORE screenshots; 390px viewport no-overflow and single Tab focus check done; full keyboard walkthrough not done",
        "decision_now": "Retain; complete baseline captures and keyboard traversal in a follow-up increment",
    },
    "GAP-P081-04": {
        "status": "OPEN",
        "actual_observation": "P06 create forms, P07 quality workspace and P08 simulation/review workspace implemented and exercised for analyst and reviewer; operator/admin role UI not seeded locally (NOT_RUN)",
        "tested_commit": "14fb010a823dd160eba31536e927dc854f40346c",
        "decision_now": "Keep earlier gap rows open until owner/reviewer accepts this evidence",
    },
}
for row in rows:
    patch = updates.get(row["gap_id"])
    if patch:
        row.update(patch)
with path.open("w", encoding="utf-8", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
print("gap rows updated")
