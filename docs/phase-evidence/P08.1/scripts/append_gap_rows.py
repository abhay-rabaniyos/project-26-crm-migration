import csv
from pathlib import Path

path = Path("docs/gap-analysis/GAP_REGISTER.csv")
rows = list(csv.DictReader(path.open(encoding="utf-8", newline="")))
fields = list(rows[0].keys())
existing = {row["gap_id"] for row in rows}
base = {
    "project": "P26",
    "observed_phase": "P08.1",
    "observed_date": "2026-12-29",
    "repository": "https://github.com/abhay-rabaniyos/project-26-crm-migration",
    "tested_commit": "pending commit",
    "repomix_hash": "NOT_PROVIDED",
    "phase_post_url": "NOT_PROVIDED",
    "owner": "Product owner",
    "approval_ref": "PENDING",
    "final_stage_candidate": "true",
}
new_rows = [
    {
        "gap_id": "GAP-P081-01",
        "role_or_user_journey": "P08.1 W01 market reference study",
        "actual_observation": "Official vendor docs reviewed as TEXT_ONLY; no competitor screenshots captured",
        "expected_or_desired_outcome": "1-2 permitted reference visuals per comparator with source/date/Adopt-Adapt-Reject",
        "approved_requirement_or_phase": "P08.1 W01 / R08.1-01",
        "requirement_ref": "R08.1-01",
        "validation_ref": "V08.1-01",
        "classification": "Nonblocking UI research evidence gap",
        "business_impact": "Reference decisions are text-only; no behaviour impact",
        "architecture_or_security_impact": "None",
        "evidence_ref": "docs/phase-evidence/P08.1/P08.1_MARKET_AND_UI_REFERENCE_STUDY.md",
        "decision_now": "Recorded fallback; capture permitted screenshots separately",
        "closure_criteria": "Reference visuals or approved fallback recorded with attribution",
        "target_correction_phase": "P08.1",
        "status": "OPEN",
    },
    {
        "gap_id": "GAP-P081-02",
        "role_or_user_journey": "Analyst and reviewer CRM and academic end-to-end UI journey",
        "actual_observation": "New P07/P08 and P06 creation forms compile and render, but runtime create/review/export paths were not exercised against seeded fixtures in this increment",
        "expected_or_desired_outcome": "Both domains complete supported tasks through the real UI with no API console",
        "approved_requirement_or_phase": "P08.1 W03-W06 / R08.1-03..06",
        "requirement_ref": "R08.1-03..06",
        "validation_ref": "V08.1-03..06",
        "classification": "Required validation evidence missing",
        "business_impact": "UI behaviour unverified at runtime",
        "architecture_or_security_impact": "None observed; verification pending",
        "evidence_ref": "docs/phase-evidence/P08.1/P08.1_VALIDATION_RESULTS.csv",
        "decision_now": "Continue implementation and seed synthetic fixtures for real browser runs",
        "closure_criteria": "CRM valid export and academic blocked path completed in browser with screenshots and API parity",
        "target_correction_phase": "P08.1",
        "status": "OPEN",
    },
    {
        "gap_id": "GAP-P081-03",
        "role_or_user_journey": "Before/after visual evidence and responsive/keyboard checks",
        "actual_observation": "One after screenshot captured; no before screenshots, narrow viewport or keyboard walkthrough",
        "expected_or_desired_outcome": "Baseline and after screenshots per workspace/role; keyboard and narrow layout checks recorded",
        "approved_requirement_or_phase": "P08.1 W02/W06",
        "requirement_ref": "R08.1-02 / R08.1-06",
        "validation_ref": "V08.1-02 / V08.1-06",
        "classification": "Required validation evidence missing",
        "business_impact": "Visual quality unverified",
        "architecture_or_security_impact": "None",
        "evidence_ref": "docs/phase-evidence/P08.1/screenshots/",
        "decision_now": "Capture before/after and responsive evidence in next increment",
        "closure_criteria": "Screenshot set, keyboard tab order and narrow viewport results recorded",
        "target_correction_phase": "P08.1",
        "status": "OPEN",
    },
    {
        "gap_id": "GAP-P081-04",
        "role_or_user_journey": "Gap closure for GAP-P05-05, GAP-P06-01, GAP-P07-08 and P08 UI SKIP",
        "actual_observation": "P06 create forms, P07 quality workspace and P08 simulation/review workspace implemented in frontend code; closure evidence not yet complete",
        "expected_or_desired_outcome": "Closure only with actual tests and screenshots",
        "approved_requirement_or_phase": "P08.1 W03-W06",
        "requirement_ref": "R08.1-03..05",
        "validation_ref": "V08.1-03..05",
        "classification": "Tracking row; not a new defect",
        "business_impact": "Earlier gaps stay open until evidence exists",
        "architecture_or_security_impact": "None",
        "evidence_ref": "docs/phase-evidence/P08.1/P08.1_COMPLETION_REPORT.md",
        "decision_now": "Keep earlier rows open; do not duplicate or close without evidence",
        "closure_criteria": "Runtime evidence satisfies each earlier gap's closure criteria",
        "target_correction_phase": "P08.1",
        "status": "OPEN",
    },
]

with path.open("w", encoding="utf-8", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=fields)
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    for item in new_rows:
        if item["gap_id"] in existing:
            continue
        merged = {**base, **item}
        writer.writerow({key: merged.get(key, "") for key in fields})
print("gap register rows appended")
