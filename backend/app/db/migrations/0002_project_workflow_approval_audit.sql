-- P01-W02..W04: project lifecycle fields, durable workflow evidence, mapping
-- drafts, independent approvals and append-only project audit events.
-- Every scoped table carries tenant_id and project_id with composite foreign
-- keys to the owning project and membership.

ALTER TABLE projects
    ADD COLUMN archived_at TIMESTAMPTZ,
    ADD COLUMN archived_by_membership_id UUID,
    ADD COLUMN archive_reason TEXT,
    ADD CONSTRAINT projects_archived_by_membership_fk
        FOREIGN KEY (tenant_id, archived_by_membership_id)
        REFERENCES memberships (tenant_id, id),
    ADD CONSTRAINT projects_archive_consistency_check CHECK (
        (status = 'ACTIVE' AND archived_at IS NULL)
        OR (status = 'ARCHIVED' AND archived_at IS NOT NULL)
    );

CREATE TABLE workflow_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    workflow_id TEXT NOT NULL,
    requested_by_membership_id UUID NOT NULL,
    source_schema_name TEXT NOT NULL,
    destination_schema_name TEXT NOT NULL,
    status TEXT NOT NULL,
    route_name TEXT NOT NULL,
    result_sha256 TEXT NOT NULL,
    result JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT workflow_runs_tenant_workflow_key UNIQUE (tenant_id, workflow_id),
    CONSTRAINT workflow_runs_tenant_project_id_key UNIQUE (tenant_id, project_id, id),
    CONSTRAINT workflow_runs_status_check
        CHECK (status IN ('READY', 'REVIEW_REQUIRED', 'BLOCKED')),
    CONSTRAINT workflow_runs_route_check CHECK (
        route_name IN (
            'READY_CONTINUE',
            'HUMAN_REVIEW',
            'REQUIRED_FIELD_RESOLUTION'
        )
    ),
    CONSTRAINT workflow_runs_result_sha256_not_blank
        CHECK (length(btrim(result_sha256)) > 0),
    CONSTRAINT workflow_runs_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT workflow_runs_membership_fk
        FOREIGN KEY (tenant_id, requested_by_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX workflow_runs_project_created_idx
    ON workflow_runs (tenant_id, project_id, created_at, id);

CREATE TABLE mapping_drafts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    workflow_run_id UUID NOT NULL,
    author_membership_id UUID NOT NULL,
    author_user_id UUID NOT NULL REFERENCES users (id),
    artifact_sha256 TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'DRAFT',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT mapping_drafts_tenant_project_id_key UNIQUE (tenant_id, project_id, id),
    CONSTRAINT mapping_drafts_status_check
        CHECK (status IN ('DRAFT', 'IN_REVIEW', 'APPROVED', 'REJECTED')),
    CONSTRAINT mapping_drafts_artifact_sha256_not_blank
        CHECK (length(btrim(artifact_sha256)) > 0),
    CONSTRAINT mapping_drafts_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT mapping_drafts_workflow_run_fk
        FOREIGN KEY (tenant_id, project_id, workflow_run_id)
        REFERENCES workflow_runs (tenant_id, project_id, id),
    CONSTRAINT mapping_drafts_author_membership_fk
        FOREIGN KEY (tenant_id, author_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX mapping_drafts_project_created_idx
    ON mapping_drafts (tenant_id, project_id, created_at, id);

CREATE TABLE approvals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    draft_id UUID NOT NULL,
    artifact_sha256 TEXT NOT NULL,
    author_user_id UUID NOT NULL REFERENCES users (id),
    approver_membership_id UUID NOT NULL,
    approver_user_id UUID NOT NULL REFERENCES users (id),
    decision TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT approvals_draft_key UNIQUE (draft_id),
    CONSTRAINT approvals_decision_check
        CHECK (decision IN ('APPROVED', 'REJECTED')),
    CONSTRAINT approvals_reason_not_blank CHECK (length(btrim(reason)) > 0),
    CONSTRAINT approvals_artifact_sha256_not_blank
        CHECK (length(btrim(artifact_sha256)) > 0),
    CONSTRAINT approvals_independent_reviewer_check
        CHECK (author_user_id <> approver_user_id),
    CONSTRAINT approvals_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT approvals_draft_fk
        FOREIGN KEY (tenant_id, project_id, draft_id)
        REFERENCES mapping_drafts (tenant_id, project_id, id),
    CONSTRAINT approvals_approver_membership_fk
        FOREIGN KEY (tenant_id, approver_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX approvals_project_created_idx
    ON approvals (tenant_id, project_id, created_at, id);

CREATE TABLE audit_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    actor_user_id UUID NOT NULL REFERENCES users (id),
    actor_membership_id UUID NOT NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id UUID,
    correlation_id TEXT,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT audit_events_action_not_blank CHECK (length(btrim(action)) > 0),
    CONSTRAINT audit_events_entity_type_not_blank
        CHECK (length(btrim(entity_type)) > 0),
    CONSTRAINT audit_events_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT audit_events_actor_membership_fk
        FOREIGN KEY (tenant_id, actor_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX audit_events_project_created_idx
    ON audit_events (tenant_id, project_id, created_at, id);

-- Audit history is append-only. Corrections are new events, never edits.
CREATE FUNCTION audit_events_reject_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'audit_events is append-only; % is not allowed', TG_OP;
END;
$$;

CREATE TRIGGER audit_events_no_update_delete
BEFORE UPDATE OR DELETE ON audit_events
FOR EACH ROW
EXECUTE FUNCTION audit_events_reject_mutation();
