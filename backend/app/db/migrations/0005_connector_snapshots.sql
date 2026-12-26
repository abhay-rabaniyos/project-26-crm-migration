-- P02-W01..W05: connector connections, bounded snapshot acquisition jobs and
-- immutable versioned snapshots. Credentials are stored only as environment
-- references; config holds non-secret endpoint metadata. All rows are scoped
-- by tenant_id and project_id. Connected source and destination databases are
-- never modified by this schema.

CREATE TABLE connector_connections (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    name TEXT NOT NULL,
    connector_type TEXT NOT NULL,
    direction TEXT NOT NULL,
    config JSONB NOT NULL DEFAULT '{}'::jsonb,
    secret_ref TEXT,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_by_membership_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT connector_connections_name_not_blank
        CHECK (length(btrim(name)) > 0),
    CONSTRAINT connector_connections_type_check
        CHECK (connector_type IN ('CSV', 'XLSX', 'POSTGRESQL')),
    CONSTRAINT connector_connections_direction_check
        CHECK (direction IN ('SOURCE', 'DESTINATION')),
    CONSTRAINT connector_connections_status_check
        CHECK (status IN ('ACTIVE', 'DISABLED')),
    CONSTRAINT connector_connections_config_object_check
        CHECK (jsonb_typeof(config) = 'object'),
    CONSTRAINT connector_connections_secret_ref_check
        CHECK (secret_ref IS NULL OR secret_ref ~ '^env:[A-Z][A-Z0-9_]{0,80}$'),
    CONSTRAINT connector_connections_tenant_project_id_key
        UNIQUE (tenant_id, project_id, id),
    CONSTRAINT connector_connections_tenant_project_name_key
        UNIQUE (tenant_id, project_id, name),
    CONSTRAINT connector_connections_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT connector_connections_creator_membership_fk
        FOREIGN KEY (tenant_id, created_by_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX connector_connections_project_created_idx
    ON connector_connections (tenant_id, project_id, created_at, id);

CREATE TABLE connector_snapshots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    connection_id UUID NOT NULL,
    version INTEGER NOT NULL,
    connector_type TEXT NOT NULL,
    direction TEXT NOT NULL,
    source_identity JSONB NOT NULL,
    selected_objects JSONB NOT NULL,
    captured_at TIMESTAMPTZ NOT NULL,
    manifest JSONB NOT NULL,
    schema_hash TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    manifest_sha256 TEXT NOT NULL,
    row_count BIGINT NOT NULL,
    created_by_membership_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT connector_snapshots_version_positive CHECK (version > 0),
    CONSTRAINT connector_snapshots_row_count_check CHECK (row_count >= 0),
    CONSTRAINT connector_snapshots_schema_hash_check
        CHECK (schema_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT connector_snapshots_content_hash_check
        CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT connector_snapshots_manifest_sha256_check
        CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT connector_snapshots_type_check
        CHECK (connector_type IN ('CSV', 'XLSX', 'POSTGRESQL')),
    CONSTRAINT connector_snapshots_direction_check
        CHECK (direction IN ('SOURCE', 'DESTINATION')),
    CONSTRAINT connector_snapshots_tenant_project_id_key
        UNIQUE (tenant_id, project_id, id),
    CONSTRAINT connector_snapshots_connection_version_key
        UNIQUE (tenant_id, project_id, connection_id, version),
    CONSTRAINT connector_snapshots_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT connector_snapshots_connection_fk
        FOREIGN KEY (tenant_id, project_id, connection_id)
        REFERENCES connector_connections (tenant_id, project_id, id),
    CONSTRAINT connector_snapshots_creator_membership_fk
        FOREIGN KEY (tenant_id, created_by_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX connector_snapshots_connection_created_idx
    ON connector_snapshots (tenant_id, project_id, connection_id, version DESC);

CREATE TABLE acquisition_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    connection_id UUID NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING',
    requested_options JSONB NOT NULL DEFAULT '{}'::jsonb,
    progress_total BIGINT NOT NULL DEFAULT 0,
    progress_processed BIGINT NOT NULL DEFAULT 0,
    cancel_requested BOOLEAN NOT NULL DEFAULT false,
    error_code TEXT,
    error_message TEXT,
    snapshot_id UUID,
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    created_by_membership_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT acquisition_jobs_status_check
        CHECK (status IN ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED', 'CANCELLED')),
    CONSTRAINT acquisition_jobs_progress_check CHECK (
        progress_total >= 0
        AND progress_processed >= 0
        AND progress_processed <= greatest(progress_total, progress_processed)
    ),
    CONSTRAINT acquisition_jobs_options_object_check
        CHECK (jsonb_typeof(requested_options) = 'object'),
    CONSTRAINT acquisition_jobs_tenant_project_id_key
        UNIQUE (tenant_id, project_id, id),
    CONSTRAINT acquisition_jobs_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT acquisition_jobs_connection_fk
        FOREIGN KEY (tenant_id, project_id, connection_id)
        REFERENCES connector_connections (tenant_id, project_id, id),
    CONSTRAINT acquisition_jobs_snapshot_fk
        FOREIGN KEY (tenant_id, project_id, snapshot_id)
        REFERENCES connector_snapshots (tenant_id, project_id, id),
    CONSTRAINT acquisition_jobs_creator_membership_fk
        FOREIGN KEY (tenant_id, created_by_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX acquisition_jobs_connection_created_idx
    ON acquisition_jobs (tenant_id, project_id, connection_id, created_at DESC);

-- Connection configuration cannot be rewritten after creation; connections
-- can only be disabled. Deleting a connection with history is blocked.
CREATE FUNCTION connector_connections_guard_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'connector_connections cannot be deleted';
    END IF;
    IF NEW.tenant_id <> OLD.tenant_id
        OR NEW.project_id <> OLD.project_id
        OR NEW.name <> OLD.name
        OR NEW.connector_type <> OLD.connector_type
        OR NEW.direction <> OLD.direction
        OR NEW.config <> OLD.config
        OR NEW.secret_ref IS DISTINCT FROM OLD.secret_ref
        OR NEW.created_by_membership_id <> OLD.created_by_membership_id
        OR NEW.created_at <> OLD.created_at THEN
        RAISE EXCEPTION 'connector connection identity and endpoint configuration are immutable';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER connector_connections_guard_mutation
BEFORE UPDATE OR DELETE ON connector_connections
FOR EACH ROW
EXECUTE FUNCTION connector_connections_guard_mutation();

-- Snapshots are immutable evidence. A changed input creates a new version;
-- previous snapshot rows are never replaced or updated.
CREATE FUNCTION connector_snapshots_reject_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'connector_snapshots is immutable; % is not allowed', TG_OP;
END;
$$;

CREATE TRIGGER connector_snapshots_immutable
BEFORE UPDATE OR DELETE ON connector_snapshots
FOR EACH ROW
EXECUTE FUNCTION connector_snapshots_reject_mutation();

-- New connections, snapshot evidence and acquisition jobs are rejected for an
-- archived project. Reuses the P01 active-project trigger function.
CREATE TRIGGER connector_connections_require_active_project
BEFORE INSERT ON connector_connections
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();

CREATE TRIGGER connector_snapshots_require_active_project
BEFORE INSERT ON connector_snapshots
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();

CREATE TRIGGER acquisition_jobs_require_active_project
BEFORE INSERT ON acquisition_jobs
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();
