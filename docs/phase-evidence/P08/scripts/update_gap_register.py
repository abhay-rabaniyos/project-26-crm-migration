from __future__ import annotations

import csv
from pathlib import Path

PATH = Path("docs/gap-analysis/GAP_REGISTER.csv")
P08_REPO = "https://github.com/abhay-rabaniyos/project-26-crm-migration"
P08_COMMIT = "fb49a2fb0347e2c2519911fbc8004c4a98858a11"
P08_REPOMIX = "9794762bbbe517173f8a6032b48144002a4ec65af03b0e4c098c9cc56faaf5ce"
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
    "GAP-P07-08": "P08 made no frontend changes (UI SKIP); integrated transformation/simulation UI remains deferred. This existing gap covers the reviewer cumulative UI observation; no duplicate entry.",
    "GAP-P07-09": "P08 loads complete snapshot rows and returns full evidence packages in memory; performance and response-size qualification remains deferred. This existing gap relates to reviewer large-workload observation and GAP-P08-01.",
    "GAP-P07-10": "P08 masks reviewer row evidence but provisional masking, retention and export controls remain open before real customer data or external exposure. Source-key masking before real customer data is tracked in GAP-P08-04 and export retention/encryption in GAP-P08-02.",
}
P08_EXISTING_NOTES = {
    "GAP-P08-01": "Covers reviewer large workload and response-size qualification observation; log only, no new scope added in P08.",
    "GAP-P08-02": "Covers reviewer export retention, encryption and distribution observation; customer question CQ-P08-08 recorded; no external distribution or real customer data authorized.",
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
    elif gap_id in P08_EXISTING_NOTES:
        row["decision_now"] = P08_EXISTING_NOTES[gap_id]
        row["tested_commit"] = P08_COMMIT
        row["repomix_hash"] = P08_REPOMIX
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
        "decision_now": P08_EXISTING_NOTES["GAP-P08-01"],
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
        "architecture_or_security_impact": "Masked reviewer evidence is available; export listing/retrieval is reviewer-only; real sensitive evidence policy remains open under GAP-P07-10.",
        "decision_now": P08_EXISTING_NOTES["GAP-P08-02"],
        "closure_criteria": "Customer-approved export format, retention, encryption and distribution policy validated.",
        "target_correction_phase": "Before real customer data or external exposure",
    },
    {
        **common,
        "gap_id": "GAP-P08-03",
        "role_or_user_journey": "Reviewer signs off or exports a simulation while bound inputs change concurrently",
        "actual_observation": "Readiness is recomputed before signoff/export insert but without a serializable transaction or lock binding the readiness check and insert.",
        "expected_or_desired_outcome": "Atomic readiness validation during signoff and export so a concurrent input change cannot slip between check and insert.",
        "requirement_ref": "R08-05",
        "validation_ref": "V08-05",
        "classification": "Nonblocking concurrency hardening observation",
        "business_impact": "No destination write occurs; a narrow concurrent-change window is not qualified.",
        "architecture_or_security_impact": "Signoff/export could be recorded against a package whose input changed concurrently; corrected before P09 execution.",
        "decision_now": "Log only; corrections limited to reviewer-identified scope; no redesign in P08.",
        "closure_criteria": "Atomic lock/transaction readiness validation tested for signoff and export before P09 execution.",
        "target_correction_phase": "Before P09 execution",
    },
    {
        **common,
        "gap_id": "GAP-P08-04",
        "role_or_user_journey": "Reviewer inspects simulation staging and masked evidence for real customer data",
        "actual_observation": "Staging rows and masked evidence include source_key values derived from source primary-key fields in raw form, alongside source_key_sha256; masking is synthetic-fixture only.",
        "expected_or_desired_outcome": "Apply approved source-key masking or hashing before any real customer data is processed or exposed.",
        "requirement_ref": "R08-03/R08-05",
        "validation_ref": "V08-03/V08-05",
        "classification": "Security / data privacy observation before real customer data",
        "business_impact": "Synthetic fixtures only; real customer key exposure is not permitted.",
        "architecture_or_security_impact": "Raw source keys could expose customer identifiers if real data were used without masking.",
        "decision_now": "Log only; no real customer data authorized; relates to GAP-P07-10 without duplicate entry.",
        "closure_criteria": "Approved key masking policy implemented and tested before real customer data.",
        "target_correction_phase": "Before real customer data",
    },
    {
        **common,
        "gap_id": "GAP-P08-05",
        "role_or_user_journey": "Readiness and signoff trust the source snapshot content binding",
        "actual_observation": "Readiness compares snapshot metadata content_hash and manifest_sha256 and checks newer snapshots, but does not recompute row data integrity from snapshot_rows against the stored content hash.",
        "expected_or_desired_outcome": "Re-verify source snapshot row integrity against the bound content hash before P09 execution.",
        "requirement_ref": "R08-02/R08-04",
        "validation_ref": "V08-02/V08-04",
        "classification": "Nonblocking integrity verification observation",
        "business_impact": "Synthetic snapshots are immutable; deep content re-hash is deferred.",
        "architecture_or_security_impact": "A tampered snapshot_rows table could not be detected by metadata comparison alone.",
        "decision_now": "Log only; corrected before P09 execution.",
        "closure_criteria": "Source snapshot rows re-hashed and verified against content_hash before P09 execution.",
        "target_correction_phase": "Before P09 execution",
    },
    {
        **common,
        "gap_id": "GAP-P08-06",
        "role_or_user_journey": "Simulation engine code changes after package creation",
        "actual_observation": "Readiness checks simulation_rules_version and transformation engine/rules versions, but does not invalidate a package when simulation_engine_version changes.",
        "expected_or_desired_outcome": "Invalidate readiness and signoff when simulation engine version changes after package creation.",
        "requirement_ref": "R08-04",
        "validation_ref": "V08-04",
        "classification": "Nonblocking version invalidation observation",
        "business_impact": "Rules and transformation versions already invalidate readiness; engine version check is deferred.",
        "architecture_or_security_impact": "Engine behavior change without rules change could leave an earlier package READY.",
        "decision_now": "Log only; corrected before P09 execution.",
        "closure_criteria": "Simulation engine version change invalidates readiness and signoff with focused test.",
        "target_correction_phase": "Before P09 execution",
    },
    {
        **common,
        "gap_id": "GAP-P08-07",
        "role_or_user_journey": "Readiness validates mapping approval and identity registry binding",
        "actual_observation": "Readiness validates current APPROVED_VALID mapping approval state and relationship plan artifact hash, but does not bind the exact mapping approval decision id/reviewer or exact identity registry versions/artifact hashes into the package readiness check.",
        "expected_or_desired_outcome": "Bind exact approval decision and identity registry versions/artifact hashes into package readiness before P09 execution.",
        "requirement_ref": "R08-02/R08-04",
        "validation_ref": "V08-02/V08-04",
        "classification": "Nonblocking binding hardening observation",
        "business_impact": "Current approval state and plan hash are validated; exact decision and registry version binding is deferred.",
        "architecture_or_security_impact": "Approval or registry changes that preserve current valid state may not be individually identifiable in readiness detail.",
        "decision_now": "Log only; corrected before P09 execution.",
        "closure_criteria": "Readiness binds and tests exact mapping approval decision and identity registry versions/artifact hashes.",
        "target_correction_phase": "Before P09 execution",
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
