-- P08-W01..W05: zero-write simulation packages, readiness gate, reviewer
-- signoff and restricted export. Additive only. Every row is tenant/project
-- scoped. No destination write occurs. Evidence rows are immutable.
-- Also closes GAP-P07-06: transformation runs/exceptions become immutable and
-- exceptions are bound to their run by a composite foreign key.

CREATE TABLE simulation_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    mapping_version_id UUID NOT NULL,
    mapping_artifact_sha256 TEXT NOT NULL,
    source_connection_id UUID NOT NULL,
    source_snapshot_id UUID NOT NULL,
    source_snapshot_version INTEGER NOT NULL,
    source_snapshot_content_hash TEXT NOT NULL,
    source_snapshot_manifest_sha256 TEXT NOT NULL,
    source_schema_snapshot_id UUID NOT NULL,
    source_schema_hash TEXT NOT NULL,
    target_connection_id UUID NOT NULL,
    target_schema_snapshot_id UUID NOT NULL,
    target_schema_hash TEXT NOT NULL,
    relationship_plan_id UUID NOT NULL,
    relationship_plan_artifact_sha256 TEXT NOT NULL,
    transformation_run_id UUID NOT NULL,
    transformation_artifact_sha256 TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    rules_version TEXT NOT NULL,
    status TEXT NOT NULL,
    package_sha256 TEXT NOT NULL,
    package JSONB NOT NULL,
    readiness JSONB NOT NULL,
    config JSONB NOT NULL DEFAULT '{}'::jsonb,
    summary JSONB NOT NULL,
    created_by_membership_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT simulation_runs_status_check
        CHECK (status IN ('READY_FOR_APPROVAL', 'BLOCKED')),
    CONSTRAINT simulation_runs_hashes_check CHECK (
        mapping_artifact_sha256 ~ '^[0-9a-f]{64}$'
        AND source_snapshot_content_hash ~ '^[0-9a-f]{64}$'
        AND source_snapshot_manifest_sha256 ~ '^[0-9a-f]{64}$'
        AND source_schema_hash ~ '^[0-9a-f]{64}$'
        AND target_schema_hash ~ '^[0-9a-f]{64}$'
        AND relationship_plan_artifact_sha256 ~ '^[0-9a-f]{64}$'
        AND transformation_artifact_sha256 ~ '^[0-9a-f]{64}$'
        AND package_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT simulation_runs_versions_not_blank CHECK (
        length(btrim(engine_version)) > 0
        AND length(btrim(rules_version)) > 0
    ),
    CONSTRAINT simulation_runs_json_types_check CHECK (
        jsonb_typeof(package) = 'object'
        AND jsonb_typeof(readiness) = 'object'
        AND jsonb_typeof(config) = 'object'
        AND jsonb_typeof(summary) = 'object'
    ),
    CONSTRAINT simulation_runs_snapshot_version_check CHECK (source_snapshot_version > 0),
    CONSTRAINT simulation_runs_tenant_project_id_key UNIQUE (tenant_id, project_id, id),
    CONSTRAINT simulation_runs_project_fk
        FOREIGN KEY (tenant_id, project_id) REFERENCES projects (tenant_id, id),
    CONSTRAINT simulation_runs_mapping_version_fk
        FOREIGN KEY (tenant_id, project_id, mapping_version_id)
        REFERENCES mapping_versions (tenant_id, project_id, id),
    CONSTRAINT simulation_runs_source_snapshot_fk
        FOREIGN KEY (tenant_id, project_id, source_snapshot_id)
        REFERENCES connector_snapshots (tenant_id, project_id, id),
    CONSTRAINT simulation_runs_source_schema_fk
        FOREIGN KEY (tenant_id, project_id, source_schema_snapshot_id)
        REFERENCES schema_snapshots (tenant_id, project_id, id),
    CONSTRAINT simulation_runs_target_schema_fk
        FOREIGN KEY (tenant_id, project_id, target_schema_snapshot_id)
        REFERENCES schema_snapshots (tenant_id, project_id, id),
    CONSTRAINT simulation_runs_relationship_plan_fk
        FOREIGN KEY (tenant_id, project_id, relationship_plan_id)
        REFERENCES relationship_plans (tenant_id, project_id, id),
    CONSTRAINT simulation_runs_transformation_run_fk
        FOREIGN KEY (tenant_id, project_id, transformation_run_id)
        REFERENCES transformation_runs (tenant_id, project_id, id),
    CONSTRAINT simulation_runs_creator_membership_fk
        FOREIGN KEY (tenant_id, created_by_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX simulation_runs_project_created_idx
    ON simulation_runs (tenant_id, project_id, created_at DESC, id);

CREATE TABLE simulation_signoffs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    simulation_id UUID NOT NULL,
    package_sha256 TEXT NOT NULL,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL,
    author_membership_id UUID NOT NULL,
    author_user_id UUID NOT NULL,
    reviewer_membership_id UUID NOT NULL,
    reviewer_user_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT simulation_signoffs_decision_check
        CHECK (decision IN ('APPROVED', 'RETURNED')),
    CONSTRAINT simulation_signoffs_reason_check
        CHECK (length(btrim(reason)) BETWEEN 1 AND 500),
    CONSTRAINT simulation_signoffs_package_hash_check
        CHECK (package_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT simulation_signoffs_independent_reviewer_check
        CHECK (author_user_id <> reviewer_user_id),
    CONSTRAINT simulation_signoffs_tenant_project_id_key
        UNIQUE (tenant_id, project_id, id),
    CONSTRAINT simulation_signoffs_one_per_simulation_key
        UNIQUE (tenant_id, project_id, simulation_id),
    CONSTRAINT simulation_signoffs_project_fk
        FOREIGN KEY (tenant_id, project_id) REFERENCES projects (tenant_id, id),
    CONSTRAINT simulation_signoffs_simulation_fk
        FOREIGN KEY (tenant_id, project_id, simulation_id)
        REFERENCES simulation_runs (tenant_id, project_id, id),
    CONSTRAINT simulation_signoffs_author_membership_fk
        FOREIGN KEY (tenant_id, author_membership_id)
        REFERENCES memberships (tenant_id, id),
    CONSTRAINT simulation_signoffs_reviewer_membership_fk
        FOREIGN KEY (tenant_id, reviewer_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE TABLE simulation_exports (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    simulation_id UUID NOT NULL,
    signoff_id UUID NOT NULL,
    package_sha256 TEXT NOT NULL,
    export_sha256 TEXT NOT NULL,
    row_count INTEGER NOT NULL,
    export_manifest JSONB NOT NULL,
    created_by_membership_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT simulation_exports_hash_check CHECK (
        package_sha256 ~ '^[0-9a-f]{64}$'
        AND export_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT simulation_exports_row_count_check CHECK (row_count >= 0),
    CONSTRAINT simulation_exports_manifest_object_check
        CHECK (jsonb_typeof(export_manifest) = 'object'),
    CONSTRAINT simulation_exports_tenant_project_id_key
        UNIQUE (tenant_id, project_id, id),
    CONSTRAINT simulation_exports_project_fk
        FOREIGN KEY (tenant_id, project_id) REFERENCES projects (tenant_id, id),
    CONSTRAINT simulation_exports_simulation_fk
        FOREIGN KEY (tenant_id, project_id, simulation_id)
        REFERENCES simulation_runs (tenant_id, project_id, id),
    CONSTRAINT simulation_exports_signoff_fk
        FOREIGN KEY (tenant_id, project_id, signoff_id)
        REFERENCES simulation_signoffs (tenant_id, project_id, id),
    CONSTRAINT simulation_exports_creator_membership_fk
        FOREIGN KEY (tenant_id, created_by_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX simulation_exports_simulation_idx
    ON simulation_exports (tenant_id, project_id, simulation_id, created_at DESC, id);

CREATE FUNCTION p08_reject_self_signoff()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.author_user_id = NEW.reviewer_user_id THEN
        RAISE EXCEPTION 'simulation signoff requires a reviewer different from the author';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER simulation_signoffs_require_independent_reviewer
BEFORE INSERT ON simulation_signoffs
FOR EACH ROW
EXECUTE FUNCTION p08_reject_self_signoff();

CREATE TRIGGER simulation_runs_immutable
BEFORE UPDATE OR DELETE ON simulation_runs
FOR EACH ROW
EXECUTE FUNCTION p06_reject_immutable_mutation();

CREATE TRIGGER simulation_signoffs_immutable
BEFORE UPDATE OR DELETE ON simulation_signoffs
FOR EACH ROW
EXECUTE FUNCTION p06_reject_immutable_mutation();

CREATE TRIGGER simulation_exports_immutable
BEFORE UPDATE OR DELETE ON simulation_exports
FOR EACH ROW
EXECUTE FUNCTION p06_reject_immutable_mutation();

CREATE TRIGGER simulation_runs_require_active_project
BEFORE INSERT ON simulation_runs
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();

CREATE TRIGGER simulation_signoffs_require_active_project
BEFORE INSERT ON simulation_signoffs
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();

CREATE TRIGGER simulation_exports_require_active_project
BEFORE INSERT ON simulation_exports
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();

-- GAP-P07-06: bind transformation exceptions to their run and make the
-- accepted P07 transformation evidence immutable before P08 uses it.
ALTER TABLE transformation_exceptions
    ADD CONSTRAINT transformation_exceptions_run_fk
    FOREIGN KEY (tenant_id, project_id, source_id)
    REFERENCES transformation_runs (tenant_id, project_id, id);

CREATE TRIGGER transformation_runs_immutable
BEFORE UPDATE OR DELETE ON transformation_runs
FOR EACH ROW
EXECUTE FUNCTION p06_reject_immutable_mutation();

CREATE TRIGGER transformation_exceptions_immutable
BEFORE UPDATE OR DELETE ON transformation_exceptions
FOR EACH ROW
EXECUTE FUNCTION p06_reject_immutable_mutation();
