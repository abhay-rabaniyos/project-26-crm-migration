-- P04-W01..W04: deterministic entity and field mapping drafts.
-- Additive only. Every row is tenant/project scoped. Mapping versions are
-- immutable: editing creates a new version row and never edits a prior
-- version. No approval state exists in P04 and no destination write occurs.
-- Existing P01 mapping_drafts (legacy advisory drafts) are unchanged.

CREATE TABLE mapping_sets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    source_connection_id UUID NOT NULL,
    target_connection_id UUID NOT NULL,
    source_schema_snapshot_id UUID NOT NULL,
    target_schema_snapshot_id UUID NOT NULL,
    rules_version TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    score_version TEXT NOT NULL,
    created_by_membership_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT mapping_sets_versions_not_blank CHECK (
        length(btrim(rules_version)) > 0
        AND length(btrim(engine_version)) > 0
        AND length(btrim(score_version)) > 0
    ),
    CONSTRAINT mapping_sets_distinct_snapshots_check
        CHECK (source_schema_snapshot_id <> target_schema_snapshot_id),
    CONSTRAINT mapping_sets_tenant_project_id_key
        UNIQUE (tenant_id, project_id, id),
    CONSTRAINT mapping_sets_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT mapping_sets_source_connection_fk
        FOREIGN KEY (tenant_id, project_id, source_connection_id)
        REFERENCES connector_connections (tenant_id, project_id, id),
    CONSTRAINT mapping_sets_target_connection_fk
        FOREIGN KEY (tenant_id, project_id, target_connection_id)
        REFERENCES connector_connections (tenant_id, project_id, id),
    CONSTRAINT mapping_sets_source_schema_fk
        FOREIGN KEY (tenant_id, project_id, source_schema_snapshot_id)
        REFERENCES schema_snapshots (tenant_id, project_id, id),
    CONSTRAINT mapping_sets_target_schema_fk
        FOREIGN KEY (tenant_id, project_id, target_schema_snapshot_id)
        REFERENCES schema_snapshots (tenant_id, project_id, id),
    CONSTRAINT mapping_sets_creator_membership_fk
        FOREIGN KEY (tenant_id, created_by_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX mapping_sets_project_created_idx
    ON mapping_sets (tenant_id, project_id, created_at DESC, id);

CREATE TABLE mapping_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    mapping_set_id UUID NOT NULL,
    version INTEGER NOT NULL,
    parent_version_id UUID,
    source_connection_id UUID NOT NULL,
    target_connection_id UUID NOT NULL,
    source_schema_snapshot_id UUID NOT NULL,
    target_schema_snapshot_id UUID NOT NULL,
    source_schema_hash TEXT NOT NULL,
    target_schema_hash TEXT NOT NULL,
    rules_version TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    score_version TEXT NOT NULL,
    artifact_sha256 TEXT NOT NULL,
    artifact JSONB NOT NULL,
    created_by_membership_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT mapping_versions_version_positive CHECK (version > 0),
    CONSTRAINT mapping_versions_source_hash_check
        CHECK (source_schema_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT mapping_versions_target_hash_check
        CHECK (target_schema_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT mapping_versions_artifact_sha256_check
        CHECK (artifact_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT mapping_versions_artifact_object_check
        CHECK (jsonb_typeof(artifact) = 'object'),
    CONSTRAINT mapping_versions_versions_not_blank CHECK (
        length(btrim(rules_version)) > 0
        AND length(btrim(engine_version)) > 0
        AND length(btrim(score_version)) > 0
    ),
    CONSTRAINT mapping_versions_tenant_project_id_key
        UNIQUE (tenant_id, project_id, id),
    CONSTRAINT mapping_versions_set_id_key
        UNIQUE (tenant_id, project_id, mapping_set_id, id),
    CONSTRAINT mapping_versions_set_version_key
        UNIQUE (tenant_id, project_id, mapping_set_id, version),
    CONSTRAINT mapping_versions_not_self_parent_check
        CHECK (parent_version_id IS NULL OR parent_version_id <> id),
    CONSTRAINT mapping_versions_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT mapping_versions_set_fk
        FOREIGN KEY (tenant_id, project_id, mapping_set_id)
        REFERENCES mapping_sets (tenant_id, project_id, id),
    CONSTRAINT mapping_versions_parent_fk
        FOREIGN KEY (tenant_id, project_id, mapping_set_id, parent_version_id)
        REFERENCES mapping_versions (tenant_id, project_id, mapping_set_id, id),
    CONSTRAINT mapping_versions_source_connection_fk
        FOREIGN KEY (tenant_id, project_id, source_connection_id)
        REFERENCES connector_connections (tenant_id, project_id, id),
    CONSTRAINT mapping_versions_target_connection_fk
        FOREIGN KEY (tenant_id, project_id, target_connection_id)
        REFERENCES connector_connections (tenant_id, project_id, id),
    CONSTRAINT mapping_versions_source_schema_fk
        FOREIGN KEY (tenant_id, project_id, source_schema_snapshot_id)
        REFERENCES schema_snapshots (tenant_id, project_id, id),
    CONSTRAINT mapping_versions_target_schema_fk
        FOREIGN KEY (tenant_id, project_id, target_schema_snapshot_id)
        REFERENCES schema_snapshots (tenant_id, project_id, id),
    CONSTRAINT mapping_versions_creator_membership_fk
        FOREIGN KEY (tenant_id, created_by_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX mapping_versions_project_created_idx
    ON mapping_versions (tenant_id, project_id, created_at DESC, id);

CREATE FUNCTION mapping_versions_reject_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'mapping_versions is immutable; % is not allowed', TG_OP;
END;
$$;

CREATE TRIGGER mapping_versions_immutable
BEFORE UPDATE OR DELETE ON mapping_versions
FOR EACH ROW
EXECUTE FUNCTION mapping_versions_reject_mutation();

CREATE TRIGGER mapping_sets_require_active_project
BEFORE INSERT ON mapping_sets
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();

CREATE TRIGGER mapping_versions_require_active_project
BEFORE INSERT ON mapping_versions
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();
