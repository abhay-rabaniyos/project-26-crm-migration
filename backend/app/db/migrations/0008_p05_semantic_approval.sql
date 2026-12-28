-- P05-W01..W04: controlled semantic suggestions and immutable mapping approval.
-- Additive only. Tenant/project scoped. No request/response prompt text is
-- stored: provider traces keep hashes, status and counts only. Suggestions are
-- advisory and never change a mapping version, validation or readiness.
-- Approval rows bind to one immutable mapping version and the exact artifact,
-- schema and policy versions. All three tables are append-only.

CREATE TABLE semantic_suggestion_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    mapping_version_id UUID NOT NULL,
    artifact_sha256 TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    status TEXT NOT NULL,
    validation_status TEXT NOT NULL,
    fallback_used BOOLEAN NOT NULL,
    duration_ms INTEGER NOT NULL,
    prompt_sha256 TEXT NOT NULL,
    response_sha256 TEXT,
    policy_version TEXT NOT NULL,
    provider_version TEXT NOT NULL,
    suggestion_count INTEGER NOT NULL,
    rejected_count INTEGER NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by_membership_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT semantic_runs_status_check CHECK (
        status IN (
            'success',
            'no_suggestion',
            'disabled',
            'provider_not_authorized',
            'not_configured',
            'timeout',
            'quota',
            'provider_error',
            'invalid_output'
        )
    ),
    CONSTRAINT semantic_runs_validation_check CHECK (
        validation_status IN ('passed', 'failed', 'not_attempted')
    ),
    CONSTRAINT semantic_runs_artifact_hash_check
        CHECK (artifact_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT semantic_runs_prompt_hash_check
        CHECK (prompt_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT semantic_runs_duration_check CHECK (duration_ms >= 0),
    CONSTRAINT semantic_runs_counts_check CHECK (
        suggestion_count >= 0 AND suggestion_count <= 40
        AND rejected_count >= 0 AND rejected_count <= 40
    ),
    CONSTRAINT semantic_runs_text_not_blank CHECK (
        length(btrim(provider)) > 0
        AND length(btrim(model)) > 0
        AND length(btrim(policy_version)) > 0
        AND length(btrim(provider_version)) > 0
    ),
    CONSTRAINT semantic_runs_tenant_project_id_key
        UNIQUE (tenant_id, project_id, id),
    CONSTRAINT semantic_runs_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT semantic_runs_version_fk
        FOREIGN KEY (tenant_id, project_id, mapping_version_id)
        REFERENCES mapping_versions (tenant_id, project_id, id),
    CONSTRAINT semantic_runs_creator_membership_fk
        FOREIGN KEY (tenant_id, created_by_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX semantic_runs_version_created_idx
    ON semantic_suggestion_runs (tenant_id, project_id, mapping_version_id, created_at DESC, id);

CREATE TABLE semantic_suggestions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    run_id UUID NOT NULL,
    mapping_version_id UUID NOT NULL,
    target_field TEXT NOT NULL,
    source_field TEXT NOT NULL,
    transform TEXT,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PROPOSED',
    decided_by_membership_id UUID,
    decided_by_user_id UUID,
    decided_at TIMESTAMPTZ,
    decision_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT semantic_suggestions_status_check
        CHECK (status IN ('PROPOSED', 'ADOPTED', 'REJECTED', 'RETURNED')),
    CONSTRAINT semantic_suggestions_reason_check
        CHECK (length(reason) BETWEEN 1 AND 400),
    CONSTRAINT semantic_suggestions_decision_check CHECK (
        (status = 'PROPOSED' AND decided_by_membership_id IS NULL
            AND decided_at IS NULL)
        OR (status <> 'PROPOSED' AND decided_by_membership_id IS NOT NULL
            AND decided_at IS NOT NULL)
    ),
    CONSTRAINT semantic_suggestions_fields_not_blank CHECK (
        length(btrim(target_field)) > 0 AND length(btrim(source_field)) > 0
    ),
    CONSTRAINT semantic_suggestions_tenant_project_id_key
        UNIQUE (tenant_id, project_id, id),
    CONSTRAINT semantic_suggestions_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT semantic_suggestions_run_fk
        FOREIGN KEY (tenant_id, project_id, run_id)
        REFERENCES semantic_suggestion_runs (tenant_id, project_id, id),
    CONSTRAINT semantic_suggestions_version_fk
        FOREIGN KEY (tenant_id, project_id, mapping_version_id)
        REFERENCES mapping_versions (tenant_id, project_id, id),
    CONSTRAINT semantic_suggestions_decider_membership_fk
        FOREIGN KEY (tenant_id, decided_by_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX semantic_suggestions_version_idx
    ON semantic_suggestions (tenant_id, project_id, mapping_version_id, created_at, id);

CREATE TABLE mapping_approvals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    mapping_set_id UUID NOT NULL,
    mapping_version_id UUID NOT NULL,
    mapping_version INTEGER NOT NULL,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL,
    artifact_sha256 TEXT NOT NULL,
    source_schema_snapshot_id UUID NOT NULL,
    target_schema_snapshot_id UUID NOT NULL,
    source_schema_hash TEXT NOT NULL,
    target_schema_hash TEXT NOT NULL,
    rules_version TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    score_version TEXT NOT NULL,
    policy_version TEXT NOT NULL,
    author_membership_id UUID NOT NULL,
    author_user_id UUID NOT NULL,
    reviewer_membership_id UUID NOT NULL,
    reviewer_user_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT mapping_approvals_decision_check
        CHECK (decision IN ('APPROVED', 'RETURNED')),
    CONSTRAINT mapping_approvals_reason_check
        CHECK (length(btrim(reason)) BETWEEN 1 AND 500),
    CONSTRAINT mapping_approvals_artifact_hash_check
        CHECK (artifact_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT mapping_approvals_schema_hash_check CHECK (
        source_schema_hash ~ '^[0-9a-f]{64}$'
        AND target_schema_hash ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT mapping_approvals_independent_reviewer_check
        CHECK (author_user_id <> reviewer_user_id),
    CONSTRAINT mapping_approvals_version_positive CHECK (mapping_version > 0),
    CONSTRAINT mapping_approvals_tenant_project_id_key
        UNIQUE (tenant_id, project_id, id),
    CONSTRAINT mapping_approvals_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT mapping_approvals_set_fk
        FOREIGN KEY (tenant_id, project_id, mapping_set_id)
        REFERENCES mapping_sets (tenant_id, project_id, id),
    CONSTRAINT mapping_approvals_version_fk
        FOREIGN KEY (tenant_id, project_id, mapping_set_id, mapping_version_id)
        REFERENCES mapping_versions (tenant_id, project_id, mapping_set_id, id),
    CONSTRAINT mapping_approvals_author_membership_fk
        FOREIGN KEY (tenant_id, author_membership_id)
        REFERENCES memberships (tenant_id, id),
    CONSTRAINT mapping_approvals_reviewer_membership_fk
        FOREIGN KEY (tenant_id, reviewer_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE UNIQUE INDEX mapping_approvals_one_approved_per_version
    ON mapping_approvals (tenant_id, project_id, mapping_version_id)
    WHERE decision = 'APPROVED';

CREATE INDEX mapping_approvals_version_idx
    ON mapping_approvals (tenant_id, project_id, mapping_version_id, created_at DESC, id);

CREATE FUNCTION p05_reject_approval_self_review()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.author_user_id = NEW.reviewer_user_id THEN
        RAISE EXCEPTION 'mapping approval requires a reviewer different from the author';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER mapping_approvals_require_independent_reviewer
BEFORE INSERT ON mapping_approvals
FOR EACH ROW
EXECUTE FUNCTION p05_reject_approval_self_review();

CREATE FUNCTION p05_reject_append_only_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION '% is append-only; % is not allowed', TG_TABLE_NAME, TG_OP;
END;
$$;

CREATE TRIGGER semantic_suggestion_runs_append_only
BEFORE UPDATE OR DELETE ON semantic_suggestion_runs
FOR EACH ROW
EXECUTE FUNCTION p05_reject_append_only_mutation();

CREATE TRIGGER mapping_approvals_append_only
BEFORE UPDATE OR DELETE ON mapping_approvals
FOR EACH ROW
EXECUTE FUNCTION p05_reject_append_only_mutation();

CREATE FUNCTION p05_guard_suggestion_decision()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'semantic_suggestions is append-only; DELETE is not allowed';
    END IF;
    IF OLD.status <> 'PROPOSED' OR NEW.status = 'PROPOSED' THEN
        RAISE EXCEPTION 'semantic suggestion decisions are final';
    END IF;
    IF NEW.target_field <> OLD.target_field
        OR NEW.source_field <> OLD.source_field
        OR NEW.reason <> OLD.reason
        OR NEW.transform IS DISTINCT FROM OLD.transform
        OR NEW.run_id <> OLD.run_id
        OR NEW.mapping_version_id <> OLD.mapping_version_id THEN
        RAISE EXCEPTION 'semantic suggestion content is immutable';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER semantic_suggestions_decide_once
BEFORE UPDATE OR DELETE ON semantic_suggestions
FOR EACH ROW
EXECUTE FUNCTION p05_guard_suggestion_decision();

CREATE TRIGGER semantic_runs_require_active_project
BEFORE INSERT ON semantic_suggestion_runs
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();

CREATE TRIGGER mapping_approvals_require_active_project
BEFORE INSERT ON mapping_approvals
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();
