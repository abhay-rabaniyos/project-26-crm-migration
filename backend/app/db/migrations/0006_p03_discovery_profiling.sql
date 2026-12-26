-- P03-W01..W04: complete acquired dataset rows, normalized schema registry,
-- deterministic profiling results, schema drift/diffs and dependent-artifact
-- stale markers. All rows are scoped by tenant_id and project_id. Connected
-- source and destination databases are never modified by this schema.
-- No external writes, no inferred FK enforcement and no raw-value logs.

CREATE TABLE snapshot_row_staging (
    job_id UUID NOT NULL,
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    object_name TEXT NOT NULL,
    row_index BIGINT NOT NULL,
    row_data JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT snapshot_row_staging_pkey PRIMARY KEY (job_id, object_name, row_index),
    CONSTRAINT snapshot_row_staging_index_check CHECK (row_index >= 0),
    CONSTRAINT snapshot_row_staging_object_not_blank
        CHECK (length(btrim(object_name)) > 0),
    CONSTRAINT snapshot_row_staging_row_object_check
        CHECK (jsonb_typeof(row_data) = 'object'),
    CONSTRAINT snapshot_row_staging_job_fk
        FOREIGN KEY (tenant_id, project_id, job_id)
        REFERENCES acquisition_jobs (tenant_id, project_id, id)
);

CREATE INDEX snapshot_row_staging_job_idx
    ON snapshot_row_staging (tenant_id, project_id, job_id, object_name, row_index);

-- Complete acquired dataset retained per immutable snapshot version. This
-- closes RF-P02-03: downstream profiling reads the exact acquired dataset and
-- never substitutes changed live source data.
CREATE TABLE snapshot_rows (
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    snapshot_id UUID NOT NULL,
    object_name TEXT NOT NULL,
    row_index BIGINT NOT NULL,
    row_data JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT snapshot_rows_pkey PRIMARY KEY (snapshot_id, object_name, row_index),
    CONSTRAINT snapshot_rows_index_check CHECK (row_index >= 0),
    CONSTRAINT snapshot_rows_object_not_blank
        CHECK (length(btrim(object_name)) > 0),
    CONSTRAINT snapshot_rows_row_object_check
        CHECK (jsonb_typeof(row_data) = 'object'),
    CONSTRAINT snapshot_rows_tenant_project_id_key
        UNIQUE (tenant_id, project_id, snapshot_id, object_name, row_index),
    CONSTRAINT snapshot_rows_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT snapshot_rows_snapshot_fk
        FOREIGN KEY (tenant_id, project_id, snapshot_id)
        REFERENCES connector_snapshots (tenant_id, project_id, id)
);

CREATE INDEX snapshot_rows_snapshot_object_idx
    ON snapshot_rows (tenant_id, project_id, snapshot_id, object_name, row_index);

CREATE FUNCTION snapshot_rows_reject_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'snapshot_rows is immutable; % is not allowed', TG_OP;
END;
$$;

CREATE TRIGGER snapshot_rows_immutable
BEFORE UPDATE OR DELETE ON snapshot_rows
FOR EACH ROW
EXECUTE FUNCTION snapshot_rows_reject_mutation();

-- Normalized immutable schema registry linked to a connector snapshot when
-- applicable. File sources keep explicit UNKNOWN constraint status; declared
-- database constraints are recorded with evidence source.
CREATE TABLE schema_snapshots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    connection_id UUID NOT NULL,
    snapshot_id UUID,
    connector_type TEXT NOT NULL,
    direction TEXT NOT NULL,
    registry_version TEXT NOT NULL,
    schema_hash TEXT NOT NULL,
    normalized_schema JSONB NOT NULL,
    source_identity JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by_membership_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT schema_snapshots_schema_hash_check
        CHECK (schema_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT schema_snapshots_type_check
        CHECK (connector_type IN ('CSV', 'XLSX', 'POSTGRESQL')),
    CONSTRAINT schema_snapshots_direction_check
        CHECK (direction IN ('SOURCE', 'DESTINATION')),
    CONSTRAINT schema_snapshots_registry_version_not_blank
        CHECK (length(btrim(registry_version)) > 0),
    CONSTRAINT schema_snapshots_schema_object_check
        CHECK (jsonb_typeof(normalized_schema) = 'object'),
    CONSTRAINT schema_snapshots_tenant_project_id_key
        UNIQUE (tenant_id, project_id, id),
    CONSTRAINT schema_snapshots_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT schema_snapshots_connection_fk
        FOREIGN KEY (tenant_id, project_id, connection_id)
        REFERENCES connector_connections (tenant_id, project_id, id),
    CONSTRAINT schema_snapshots_snapshot_fk
        FOREIGN KEY (tenant_id, project_id, snapshot_id)
        REFERENCES connector_snapshots (tenant_id, project_id, id),
    CONSTRAINT schema_snapshots_creator_membership_fk
        FOREIGN KEY (tenant_id, created_by_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX schema_snapshots_connection_created_idx
    ON schema_snapshots (tenant_id, project_id, connection_id, created_at DESC, id);

CREATE TABLE profile_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    snapshot_id UUID NOT NULL,
    schema_snapshot_id UUID,
    object_name TEXT NOT NULL,
    algorithm_version TEXT NOT NULL,
    profile_mode TEXT NOT NULL,
    row_count BIGINT NOT NULL,
    evaluated_rows BIGINT NOT NULL,
    sample_size BIGINT,
    result_hash TEXT NOT NULL,
    profile JSONB NOT NULL,
    created_by_membership_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT profile_results_mode_check
        CHECK (profile_mode IN ('EXACT', 'SAMPLED')),
    CONSTRAINT profile_results_counts_check CHECK (
        row_count >= 0
        AND evaluated_rows >= 0
        AND evaluated_rows <= row_count
        AND (sample_size IS NULL OR (sample_size >= 0 AND sample_size <= evaluated_rows))
    ),
    CONSTRAINT profile_results_result_hash_check
        CHECK (result_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT profile_results_profile_object_check
        CHECK (jsonb_typeof(profile) = 'object'),
    CONSTRAINT profile_results_object_not_blank
        CHECK (length(btrim(object_name)) > 0),
    CONSTRAINT profile_results_tenant_project_id_key
        UNIQUE (tenant_id, project_id, id),
    CONSTRAINT profile_results_replay_key UNIQUE (
        tenant_id, project_id, snapshot_id, object_name,
        algorithm_version, profile_mode, result_hash
    ),
    CONSTRAINT profile_results_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT profile_results_snapshot_fk
        FOREIGN KEY (tenant_id, project_id, snapshot_id)
        REFERENCES connector_snapshots (tenant_id, project_id, id),
    CONSTRAINT profile_results_schema_snapshot_fk
        FOREIGN KEY (tenant_id, project_id, schema_snapshot_id)
        REFERENCES schema_snapshots (tenant_id, project_id, id),
    CONSTRAINT profile_results_creator_membership_fk
        FOREIGN KEY (tenant_id, created_by_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX profile_results_snapshot_created_idx
    ON profile_results (tenant_id, project_id, snapshot_id, object_name, created_at DESC);

CREATE TABLE schema_diffs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    base_schema_snapshot_id UUID NOT NULL,
    target_schema_snapshot_id UUID NOT NULL,
    base_schema_hash TEXT NOT NULL,
    target_schema_hash TEXT NOT NULL,
    material_drift BOOLEAN NOT NULL,
    diff JSONB NOT NULL,
    created_by_membership_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT schema_diffs_base_hash_check
        CHECK (base_schema_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT schema_diffs_target_hash_check
        CHECK (target_schema_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT schema_diffs_diff_object_check
        CHECK (jsonb_typeof(diff) = 'object'),
    CONSTRAINT schema_diffs_not_self_check
        CHECK (base_schema_snapshot_id <> target_schema_snapshot_id),
    CONSTRAINT schema_diffs_tenant_project_id_key
        UNIQUE (tenant_id, project_id, id),
    CONSTRAINT schema_diffs_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT schema_diffs_base_fk
        FOREIGN KEY (tenant_id, project_id, base_schema_snapshot_id)
        REFERENCES schema_snapshots (tenant_id, project_id, id),
    CONSTRAINT schema_diffs_target_fk
        FOREIGN KEY (tenant_id, project_id, target_schema_snapshot_id)
        REFERENCES schema_snapshots (tenant_id, project_id, id),
    CONSTRAINT schema_diffs_creator_membership_fk
        FOREIGN KEY (tenant_id, created_by_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX schema_diffs_project_created_idx
    ON schema_diffs (tenant_id, project_id, created_at DESC, id);

-- Stale markers attach material drift to dependent artifacts. They do not
-- approve mappings, enforce inferred keys or mutate accepted workflow state.
CREATE TABLE drift_stale_markers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    schema_diff_id UUID NOT NULL,
    artifact_type TEXT NOT NULL,
    artifact_id UUID NOT NULL,
    stale_reason TEXT NOT NULL,
    detail JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT drift_stale_markers_artifact_type_check
        CHECK (artifact_type IN ('SCHEMA_SNAPSHOT', 'PROFILE_RESULT', 'MAPPING_DRAFT')),
    CONSTRAINT drift_stale_markers_reason_not_blank
        CHECK (length(btrim(stale_reason)) > 0),
    CONSTRAINT drift_stale_markers_detail_object_check
        CHECK (jsonb_typeof(detail) = 'object'),
    CONSTRAINT drift_stale_markers_dedup_key UNIQUE (
        tenant_id, project_id, schema_diff_id, artifact_type, artifact_id
    ),
    CONSTRAINT drift_stale_markers_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT drift_stale_markers_diff_fk
        FOREIGN KEY (tenant_id, project_id, schema_diff_id)
        REFERENCES schema_diffs (tenant_id, project_id, id)
);

CREATE INDEX drift_stale_markers_project_idx
    ON drift_stale_markers (tenant_id, project_id, created_at DESC, id);

CREATE FUNCTION schema_snapshots_reject_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'schema_snapshots is immutable; % is not allowed', TG_OP;
END;
$$;

CREATE TRIGGER schema_snapshots_immutable
BEFORE UPDATE OR DELETE ON schema_snapshots
FOR EACH ROW
EXECUTE FUNCTION schema_snapshots_reject_mutation();

CREATE FUNCTION profile_results_reject_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'profile_results is immutable; % is not allowed', TG_OP;
END;
$$;

CREATE TRIGGER profile_results_immutable
BEFORE UPDATE OR DELETE ON profile_results
FOR EACH ROW
EXECUTE FUNCTION profile_results_reject_mutation();

CREATE FUNCTION schema_diffs_reject_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'schema_diffs is immutable; % is not allowed', TG_OP;
END;
$$;

CREATE TRIGGER schema_diffs_immutable
BEFORE UPDATE OR DELETE ON schema_diffs
FOR EACH ROW
EXECUTE FUNCTION schema_diffs_reject_mutation();

CREATE FUNCTION drift_stale_markers_reject_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'drift_stale_markers is immutable; % is not allowed', TG_OP;
END;
$$;

CREATE TRIGGER drift_stale_markers_immutable
BEFORE UPDATE OR DELETE ON drift_stale_markers
FOR EACH ROW
EXECUTE FUNCTION drift_stale_markers_reject_mutation();

CREATE TRIGGER schema_snapshots_require_active_project
BEFORE INSERT ON schema_snapshots
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();

CREATE TRIGGER profile_results_require_active_project
BEFORE INSERT ON profile_results
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();

CREATE TRIGGER schema_diffs_require_active_project
BEFORE INSERT ON schema_diffs
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();

CREATE TRIGGER drift_stale_markers_require_active_project
BEFORE INSERT ON drift_stale_markers
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();

CREATE TRIGGER snapshot_rows_require_active_project
BEFORE INSERT ON snapshot_rows
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();
