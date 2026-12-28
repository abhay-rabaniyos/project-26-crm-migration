-- P05 bounded correction RF-P05-02: one governance decision per immutable
-- mapping version. A version is either APPROVED or RETURNED once; further
-- revisions require a new mapping version. The decision history stays
-- append-only and untouched by this migration.

DROP INDEX IF EXISTS mapping_approvals_one_approved_per_version;

CREATE UNIQUE INDEX mapping_approvals_one_decision_per_version
    ON mapping_approvals (tenant_id, project_id, mapping_version_id);
