from __future__ import annotations

import csv
from pathlib import Path

PATH = Path("docs/gap-analysis/GAP_REGISTER.csv")
P08_REPO = "https://github.com/abhay-rabaniyos/project-26-crm-migration"
P08_COMMIT = "4daabc13c68c186b2b5404c2530a5a2d627a12ce"
P08_REPOMIX = "8da707a80356eb55072921e05e34bfcc2b4df1a4555c7e4124faa0d24ce2a6fd"
P08_EVIDENCE = "docs/phase-evidence/P08/P08_FINAL_SUBMISSION.md"

RESOLVED = {
    "GAP-P07-01": (
        "Reconciled in P08: simulation service loads the P06 relationship plan, passes it to the transformation engine, and readiness blocks unresolved relationships. Tested in backend/tests/test_p08_simulation.py.",
        "P08_SUBMISSION_PENDING_REVIEW",
    ),
    "GAP-P07-03": (
        "Reconciled in P08: selected source inventory is derived independently from snapshot_rows and reconciled to transformed + held + rejected + excluded with zero unexplained rows. Tested in backend/tests/test_p08_simulation.py.",
        "P08_SUBMISSION_PENDING_REVIEW",
    ),
    "GAP-P07-04": (
        "Reconciled in P08: effective transformation configuration is bound into the immutable package hash, mapping approval is validated by readiness, and changed input versions invalidate readiness and signoff. Tested in backend/tests/test_p08_simulation.py.",
        "P08_SUBMISSION_PENDING_REVIEW",
    ),
    "GAP-P07-06": (
        "Reconciled in P08: migration 0012 adds transformation_runs and transformation_exceptions immutability triggers and a composite exception-to-run foreign key. Covered by backend/tests/test_w01_migrations.py.",
        "P08_SUBMISSION_PENDING_REVIEW",
    ),
}
RETAINED_NOTES = {
    "GAP-P07-02": "Not exercised by P08 CRM/academic fixtures (no numeric destination fields); exact decimal qualification remains open for affected numeric scenarios.",
    "GAP-P07-05": "P08 validates declared single-column keys and foreign keys through P06 relationship plans; composite constraint coverage remains open.",
    "GAP-P07-07": "P08 validates simulation configuration/exclusions and returns controlled failures; broader P07 transformation parameter hardening remains open.",
    "GAP-P07-08": "P08 made no frontend changes (UI SKIP); integrated transformation/simulation UI remains deferred.",
    "GAP-P07-09": "P08 loads complete snapshot rows and returns full evidence packages in memory; performance and response-size qualification remains deferred.",
    "GAP-P07-10": "P08 masks reviewer row evidence but provisional masking, retention and export controls remain open before real customer data or external exposure.",
}

rows = list(csv.DictReader(PATH.open(encoding="utf-8", newline="")))
fieldnames = list(rows[0].keys())

for row in rows:
    gap_id = row["gap_id"]
    if gap_id in RESOLVED:
        note, approval_ref = RESOLVED[gap_id]
        row["status"] = "CLOSED"
        row["decision_now"] = note
        row["approval_ref"] = approval_ref
        if P08_EVIDENCE not in row["evidence_ref"]:
            row["evidence_ref"] = row["evidence_ref"] + ";" + P08_EVIDENCE
    elif gap_id in RETAINED_NOTES:
        row["decision_now"] = RETAINED_NOTES[gap_id]
        if P08_EVIDENCE not in row["evidence_ref"]:
            row["evidence_ref"] = row["evidence_ref"] + ";" + P08_EVIDENCE

existing_ids = {row["gap_id"] for row in rows}
common = {
    "project": "P26",
    "observed_phase": "P08",
    "observed_date": "2026-12-29",
    "repository": P08_REPO,
    "tested_commit": P08_COMMIT,
    "repomix_hash": P08_REPOMIX,
    "phase_post_url": "NOT_PROVIDED_PENDING",
    "approved_requirement_or_phase": "P08 Zero-write simulation and readiness gate",
    "evidence_ref": P08_EVIDENCE,
    "owner": "Technical owner",
    "status": "OPEN",
    "approval_ref": "PENDING",
    "final_stage_candidate": "true",
}
new_rows = [
    {
        **common,
        "gap_id": "GAP-P08-01",
        "role_or_user_journey": "Analyst or reviewer runs simulation and inspects or exports a package",
        "actual_observation": "Simulation creation loads complete snapshot rows and transformation artifacts in memory; list/get/export responses may return complete packages and evidence lists.",
        "expected_or_desired_outcome": "Qualify bounded workload limits, response-size boundaries and streaming/pagination for large source snapshots and packages.",
        "requirement_ref": "R08-01/R08-05",
        "validation_ref": "V08-01/V08-05",
        "classification": "Nonblocking performance and scalability observation",
        "business_impact": "Bounded synthetic fixtures work; large datasets may consume memory or response bandwidth.",
        "architecture_or_security_impact": "No destination write or data exposure beyond intended API response; resource limits not qualified.",
        "decision_now": "Log only; no new technology or unbounded scope added in P08.",
        "closure_criteria": "Approved workload boundaries and large-dataset qualification evidence.",
        "target_correction_phase": "Performance qualification",
    },
    {
        **common,
        "gap_id": "GAP-P08-02",
        "role_or_user_journey": "Reviewer exports a signed simulation evidence package",
        "actual_observation": "P08 export is an API JSON evidence package with SHA-256 checksums; signed downloadable archive format, encryption, retention/purge and external distribution policy are not defined.",
        "expected_or_desired_outcome": "Customer-approved export packaging, delivery, retention/purge, encryption and legal hold policy before real customer data or external exposure.",
        "requirement_ref": "R08-05",
        "validation_ref": "V08-05",
        "classification": "Customer policy pending / nonblocking for synthetic development",
        "business_impact": "Synthetic evidence package is recorded and checksum-bound; external customer distribution is not qualified.",
        "architecture_or_security_impact": "Masked reviewer evidence is available; real sensitive evidence policy remains open under GAP-P07-10.",
        "decision_now": "Record customer question CQ-P08-08; no external distribution or real customer data authorized.",
        "closure_criteria": "Customer-approved export format, retention, encryption and distribution policy validated.",
        "target_correction_phase": "Before real customer data or external exposure",
    },
]
for item in new_rows:
    if item["gap_id"] not in existing_ids:
        rows.append(item)

with PATH.open("w", newline="", encoding="utf-8") as handle:
    writer = csv.DictWriter(handle, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(rows)
print("gap register rows:", len(rows))
