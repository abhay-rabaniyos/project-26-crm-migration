-- P08 bounded corrections RF-P08-01: independent reviewer approval for
-- simulation exclusion proposals. An approval binds the exact package hash
-- and the exact sorted exclusion rows and reasons (exclusion_set_sha256).
-- Proposed exclusions alone cannot satisfy the readiness gate. Additive only.

CREATE TABLE simulation_exclusion_approvals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    simulation_id UUID NOT NULL,
    package_sha256 TEXT NOT NULL,
    exclusion_set_sha256 TEXT NOT NULL,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL,
    exclusions JSONB NOT NULL,
    author_membership_id UUID NOT NULL,
    author_user_id UUID NOT NULL,
    reviewer_membership_id UUID NOT NULL,
    reviewer_user_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT simulation_exclusion_approvals_decision_check
        CHECK (decision IN ('APPROVED', 'RETURNED')),
    CONSTRAINT simulation_exclusion_approvals_reason_check
        CHECK (length(btrim(reason)) BETWEEN 1 AND 500),
    CONSTRAINT simulation_exclusion_approvals_hash_check CHECK (
        package_sha256 ~ '^[0-9a-f]{64}$'
        AND exclusion_set_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT simulation_exclusion_approvals_exclusions_array_check
        CHECK (jsonb_typeof(exclusions) = 'array' AND jsonb_array_length(exclusions) > 0),
    CONSTRAINT simulation_exclusion_approvals_independent_reviewer_check
        CHECK (author_user_id <> reviewer_user_id),
    CONSTRAINT simulation_exclusion_approvals_tenant_project_id_key
        UNIQUE (tenant_id, project_id, id),
    CONSTRAINT simulation_exclusion_approvals_one_per_simulation_key
        UNIQUE (tenant_id, project_id, simulation_id),
    CONSTRAINT simulation_exclusion_approvals_project_fk
        FOREIGN KEY (tenant_id, project_id) REFERENCES projects (tenant_id, id),
    CONSTRAINT simulation_exclusion_approvals_simulation_fk
        FOREIGN KEY (tenant_id, project_id, simulation_id)
        REFERENCES simulation_runs (tenant_id, project_id, id),
    CONSTRAINT simulation_exclusion_approvals_author_membership_fk
        FOREIGN KEY (tenant_id, author_membership_id)
        REFERENCES memberships (tenant_id, id),
    CONSTRAINT simulation_exclusion_approvals_reviewer_membership_fk
        FOREIGN KEY (tenant_id, reviewer_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE TRIGGER simulation_exclusion_approvals_require_independent_reviewer
BEFORE INSERT ON simulation_exclusion_approvals
FOR EACH ROW
EXECUTE FUNCTION p08_reject_self_signoff();

CREATE TRIGGER simulation_exclusion_approvals_immutable
BEFORE UPDATE OR DELETE ON simulation_exclusion_approvals
FOR EACH ROW
EXECUTE FUNCTION p06_reject_immutable_mutation();

CREATE TRIGGER simulation_exclusion_approvals_require_active_project
BEFORE INSERT ON simulation_exclusion_approvals
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();
