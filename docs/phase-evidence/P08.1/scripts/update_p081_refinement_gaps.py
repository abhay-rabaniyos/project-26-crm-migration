import csv
from pathlib import Path

path = Path("docs/gap-analysis/GAP_REGISTER.csv")
rows = list(csv.DictReader(path.open(encoding="utf-8", newline="")))
fields = list(rows[0].keys())
updates = {
    "GAP-P081-01": {
        "actual_observation": (
            "Public reference screenshots captured for Syniti, Cloudingo, OnCoor and Azure Data Factory; "
            "concise personal assessment recorded; no live trial, no paid access and no second-person session"
        ),
        "decision_now": (
            "Reconciled for P08.1: access limits stated in P08.1_PERSONAL_PRODUCT_RESEARCH_ASSESSMENT.md; "
            "no further research cycle required; keep OPEN pending reviewer confirmation"
        ),
        "evidence_ref": (
            "docs/phase-evidence/P08.1/P08.1_PERSONAL_PRODUCT_RESEARCH_ASSESSMENT.md;"
            "docs/phase-evidence/P08.1/market-research/screenshots/"
        ),
    },
    "GAP-P081-02": {
        "actual_observation": (
            "Developer browser sessions rerun during refinement: analyst overview, connections, discovery, "
            "relationships, quality and simulation; reviewer overview and split-pane review desk; "
            "390px no horizontal overflow; independent reviewer reproduction still pending"
        ),
        "decision_now": "Retain; independent browser validation remains pending reviewer action",
        "evidence_ref": (
            "docs/phase-evidence/P08.1/P08.1_REFINEMENT_REPORT.md;"
            "docs/phase-evidence/P08.1/screenshots/after_refinement_*.png"
        ),
    },
    "GAP-P081-03": {
        "actual_observation": (
            "Nine AFTER refinement screenshots captured from real Chrome; BEFORE baseline evidence is the "
            "current-app review set (no dedicated BEFORE refinement captures); 390px check passed "
            "(scrollWidth 390 = innerWidth 390); full keyboard traversal NOT_RUN"
        ),
        "decision_now": (
            "Retain OPEN for dedicated BEFORE refinement captures and full keyboard traversal; "
            "AFTER refinement evidence now present"
        ),
        "evidence_ref": (
            "docs/phase-evidence/P08.1/screenshots/after_refinement_*.png;"
            "docs/phase-evidence/P08.1/current-app-review/"
        ),
    },
    "GAP-P081-04": {
        "actual_observation": (
            "Refinement reconciled earlier UI gaps against the tested frontend source and live render: "
            "overview no longer directs to legacy sample analysis first; project counts and package readiness "
            "are separated; reviewer-only actions and wording are role-gated; phase labels removed from headings; "
            "mixed CRM and academic artifact selection was investigated: packages are scoped per project and "
            "readiness is per package; no confirmed isolation defect was observed"
        ),
        "decision_now": (
            "Reconciled against implementation; keep OPEN for reviewer confirmation and close GAP-P07-08 "
            "only after P08.1 acceptance"
        ),
        "evidence_ref": "docs/phase-evidence/P08.1/P08.1_REFINEMENT_REPORT.md",
    },
    "GAP-P081-05": {
        "actual_observation": (
            "Concise personal research and application assessment recorded; grounded in recorded reference "
            "evidence and developer browser sessions; no unassisted second-person observation recorded"
        ),
        "decision_now": (
            "Assessment delivered under P08.1 refinement; keep OPEN pending reviewer acceptance of the "
            "personal assessment and access limits"
        ),
        "evidence_ref": "docs/phase-evidence/P08.1/P08.1_PERSONAL_PRODUCT_RESEARCH_ASSESSMENT.md",
    },
    "GAP-P081-06": {
        "actual_observation": (
            "Approved direction recorded (concepts A, B, C) and combined refinement implemented for "
            "RF-P081-01..05: guided pathway, package readiness overview, reviewer split-pane desk, "
            "plain-language context and consistent workspace styling"
        ),
        "decision_now": (
            "Direction and corrections recorded and implemented; keep OPEN until P08.1 final acceptance"
        ),
        "evidence_ref": (
            "docs/phase-evidence/P08.1/P08.1_REFINEMENT_REPORT.md;"
            "docs/phase-evidence/P08.1/P08.1_SCREEN_CONTRACTS.md"
        ),
    },
}
for row in rows:
    patch = updates.get(row["gap_id"])
    if not patch:
        continue
    row.update(patch)
    row["observed_date"] = "2027-01-02"
with path.open("w", encoding="utf-8", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
print("refinement gaps updated")
