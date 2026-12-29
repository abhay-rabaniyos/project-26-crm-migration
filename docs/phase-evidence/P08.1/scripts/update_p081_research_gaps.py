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
    "tested_commit": "14fb010a823dd160eba31536e927dc854f40346c",
    "repomix_hash": "NOT_PROVIDED",
    "phase_post_url": "NOT_PROVIDED",
    "owner": "Product owner",
    "approval_ref": "PENDING",
    "final_stage_candidate": "true",
}
updates = {
    "GAP-P081-01": {
        "actual_observation": (
            "Public official docs and permitted reference screenshots captured for Syniti, Cloudingo, "
            "OnCoor and Azure Data Factory; no live trial and no full personal video walkthrough; AI-assisted desk research only"
        ),
        "decision_now": (
            "Keep OPEN; owner must complete personal market research and confirm screenshots/fallback before W01 closure"
        ),
        "evidence_ref": (
            "docs/phase-evidence/P08.1/P08.1_MARKET_RESEARCH_AND_UX_ASSESSMENT.md;"
            "docs/phase-evidence/P08.1/market-research/screenshots/"
        ),
    },
    "GAP-P081-03": {
        "actual_observation": (
            "Six AFTER evidence screenshots plus six current-app review screenshots captured; no BEFORE screenshots; "
            "390px no-overflow and single Tab focus check done; full keyboard walkthrough not done"
        ),
        "decision_now": "Retain; add BEFORE captures and full keyboard traversal before closure",
        "evidence_ref": (
            "docs/phase-evidence/P08.1/screenshots/;docs/phase-evidence/P08.1/current-app-review/"
        ),
    },
}
new_rows = [
    {
        "gap_id": "GAP-P081-05",
        "role_or_user_journey": "Human-led market research and unassisted first-time user observation",
        "actual_observation": (
            "AI-assisted desk research of public vendor docs/demos and local app walkthrough completed; "
            "no live product trial, no full personal video viewing by phase owner, no unassisted second-person session"
        ),
        "expected_or_desired_outcome": (
            "Phase owner personally studies product demos/trials, operates the app unassisted, records own observations "
            "and, where practical, observes another person using the app"
        ),
        "approved_requirement_or_phase": "P08.1 review response sections 3 and 4; R08.1-01",
        "requirement_ref": "R08.1-01",
        "validation_ref": "V08.1-01",
        "classification": "Required human-led research evidence missing",
        "business_impact": "Visual direction would rest on AI desk research rather than owner product judgment",
        "architecture_or_security_impact": "None",
        "evidence_ref": "docs/phase-evidence/P08.1/P08.1_MARKET_RESEARCH_AND_UX_ASSESSMENT.md",
        "decision_now": "Do not treat research as complete; owner performs personal research and app observation",
        "closure_criteria": "Owner-written research notes, access limits and unassisted operation observations recorded under the discussion",
        "target_correction_phase": "P08.1",
        "status": "OPEN",
    },
    {
        "gap_id": "GAP-P081-06",
        "role_or_user_journey": "Owner visual direction selection before frontend refinement",
        "actual_observation": (
            "Three static concepts prepared (Guided Migration Pathway, Readiness Control Room, Review Desk); "
            "no frontend refinement started; owner visual direction review pending"
        ),
        "expected_or_desired_outcome": (
            "Owner reviews concepts and research, records chosen direction or changes, then authorizes a bounded frontend refinement"
        ),
        "approved_requirement_or_phase": "P08.1 review response sections 5 and 7",
        "requirement_ref": "R08.1-01 / R08.1-02",
        "validation_ref": "V08.1-01 / V08.1-02",
        "classification": "Required owner decision pending",
        "business_impact": "Further UI work would proceed without approved visual direction",
        "architecture_or_security_impact": "None; concepts are static and no product code changed",
        "evidence_ref": (
            "docs/phase-evidence/P08.1/design-concepts/;"
            "docs/phase-evidence/P08.1/design-concepts/screenshots/"
        ),
        "decision_now": "Pause frontend refinement; await owner visual direction review",
        "closure_criteria": "Owner records chosen concept/direction and review outcome under the phase discussion",
        "target_correction_phase": "P08.1",
        "status": "OPEN",
    },
]
for row in rows:
    patch = updates.get(row["gap_id"])
    if patch:
        row.update(patch)
with path.open("w", encoding="utf-8", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    for item in new_rows:
        if item["gap_id"] in existing:
            continue
        merged = {**base, **item}
        writer.writerow({key: merged.get(key, "") for key in fields})
print("research gaps updated")
