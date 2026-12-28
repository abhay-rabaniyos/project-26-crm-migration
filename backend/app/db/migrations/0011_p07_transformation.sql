-- P07-W01..W04: deterministic transformation runs and data quality exceptions.
-- Additive only. Every row is tenant/project scoped. No destination write.

CREATE TABLE transformation_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    mapping_version_id UUID NOT NULL,
    source_snapshot_id UUID NOT NULL,
    source_object TEXT,
    target_object TEXT,
    engine_version TEXT NOT NULL,
    rules_version TEXT NOT NULL,
    status TEXT NOT NULL,
    artifact_sha256 TEXT NOT NULL,
    artifact JSONB NOT NULL,
    summary JSONB NOT NULL,
    created_by_membership_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT transformation_runs_version_not_blank CHECK (length(btrim(engine_version)) > 0),
    CONSTRAINT transformation_runs_status_check CHECK (status IN ('TRANSFORMATION_PREVIEW_READY', 'TRANSFORMATION_BLOCKED')),
    CONSTRAINT transformation_runs_hash_check CHECK (artifact_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT transformation_runs_json_types_check CHECK (jsonb_typeof(artifact) = 'object' AND jsonb_typeof(summary) = 'object'),
    CONSTRAINT transformation_runs_tenant_project_id_key UNIQUE (tenant_id, project_id, id),
    CONSTRAINT transformation_runs_project_fk FOREIGN KEY (tenant_id, project_id) REFERENCES projects (tenant_id, id),
    CONSTRAINT transformation_runs_mapping_version_fk FOREIGN KEY (tenant_id, project_id, mapping_version_id) REFERENCES mapping_versions (tenant_id, project_id, id),
    CONSTRAINT transformation_runs_source_snapshot_fk FOREIGN KEY (tenant_id, project_id, source_snapshot_id) REFERENCES connector_snapshots (tenant_id, project_id, id),
    CONSTRAINT transformation_runs_creator_membership_fk FOREIGN KEY (tenant_id, created_by_membership_id) REFERENCES memberships (tenant_id, id)
);

CREATE INDEX transformation_runs_project_created_idx ON transformation_runs (tenant_id, project_id, created_at DESC, id);

CREATE TABLE transformation_exceptions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    source_type TEXT NOT NULL,
    source_id UUID NOT NULL,
    exception_type TEXT NOT NULL,
    blocking BOOLEAN NOT NULL DEFAULT true,
    entity TEXT,
    source_object TEXT,
    source_row_index BIGINT,
    detail JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT transformation_exceptions_source_type_check CHECK (source_type IN ('TRANSFORMATION_RUN')),
    CONSTRAINT transformation_exceptions_type_not_blank CHECK (length(btrim(exception_type)) > 0),
    CONSTRAINT transformation_exceptions_row_index_check CHECK (source_row_index IS NULL OR source_row_index >= 0),
    CONSTRAINT transformation_exceptions_detail_object_check CHECK (jsonb_typeof(detail) = 'object'),
    CONSTRAINT transformation_exceptions_tenant_project_id_key UNIQUE (tenant_id, project_id, id),
    CONSTRAINT transformation_exceptions_project_fk FOREIGN KEY (tenant_id, project_id) REFERENCES projects (tenant_id, id)
);

CREATE INDEX transformation_exceptions_source_idx ON transformation_exceptions (tenant_id, project_id, source_type, source_id);

CREATE TRIGGER transformation_runs_require_active_project
BEFORE INSERT ON transformation_runs
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();

CREATE TRIGGER transformation_exceptions_require_active_project
BEFORE INSERT ON transformation_exceptions
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();
