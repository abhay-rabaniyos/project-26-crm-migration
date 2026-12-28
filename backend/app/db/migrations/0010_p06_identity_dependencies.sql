-- P06-W01..W04: identity registries, deterministic dependency plans and the
-- identity exception queue. Additive only. Every row is tenant/project scoped.
-- No destination write, no guessed foreign key and no automatic merge exists.
-- Registries, entries, plans and queued exceptions are immutable evidence.

CREATE TABLE identity_registries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    source_connection_id UUID NOT NULL,
    source_snapshot_id UUID NOT NULL,
    source_schema_snapshot_id UUID NOT NULL,
    target_schema_snapshot_id UUID NOT NULL,
    source_object TEXT NOT NULL,
    target_entity TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    key_definition JSONB NOT NULL,
    alternate_keys JSONB NOT NULL DEFAULT '[]'::jsonb,
    artifact_sha256 TEXT NOT NULL,
    artifact JSONB NOT NULL,
    summary JSONB NOT NULL,
    created_by_membership_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT identity_registries_text_not_blank CHECK (
        length(btrim(source_object)) > 0
        AND length(btrim(target_entity)) > 0
        AND length(btrim(engine_version)) > 0
    ),
    CONSTRAINT identity_registries_hash_check
        CHECK (artifact_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT identity_registries_artifact_object_check
        CHECK (jsonb_typeof(artifact) = 'object' AND jsonb_typeof(summary) = 'object'),
    CONSTRAINT identity_registries_key_definition_check
        CHECK (
            jsonb_typeof(key_definition) = 'array'
            AND jsonb_array_length(key_definition) BETWEEN 1 AND 8
        ),
    CONSTRAINT identity_registries_alternate_keys_check
        CHECK (
            jsonb_typeof(alternate_keys) = 'array'
            AND jsonb_array_length(alternate_keys) <= 8
        ),
    CONSTRAINT identity_registries_tenant_project_id_key
        UNIQUE (tenant_id, project_id, id),
    CONSTRAINT identity_registries_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT identity_registries_connection_fk
        FOREIGN KEY (tenant_id, project_id, source_connection_id)
        REFERENCES connector_connections (tenant_id, project_id, id),
    CONSTRAINT identity_registries_source_snapshot_fk
        FOREIGN KEY (tenant_id, project_id, source_snapshot_id)
        REFERENCES connector_snapshots (tenant_id, project_id, id),
    CONSTRAINT identity_registries_source_schema_fk
        FOREIGN KEY (tenant_id, project_id, source_schema_snapshot_id)
        REFERENCES schema_snapshots (tenant_id, project_id, id),
    CONSTRAINT identity_registries_target_schema_fk
        FOREIGN KEY (tenant_id, project_id, target_schema_snapshot_id)
        REFERENCES schema_snapshots (tenant_id, project_id, id),
    CONSTRAINT identity_registries_creator_membership_fk
        FOREIGN KEY (tenant_id, created_by_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX identity_registries_project_created_idx
    ON identity_registries (tenant_id, project_id, created_at DESC, id);

CREATE TABLE identity_entries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    registry_id UUID NOT NULL,
    source_connection_id UUID NOT NULL,
    source_snapshot_id UUID NOT NULL,
    source_object TEXT NOT NULL,
    source_row_index BIGINT NOT NULL,
    namespace_key TEXT NOT NULL,
    source_key_canonical TEXT,
    source_key_sha256 TEXT,
    source_key_parts JSONB NOT NULL DEFAULT '[]'::jsonb,
    alternate_keys JSONB NOT NULL DEFAULT '[]'::jsonb,
    target_entity TEXT NOT NULL,
    target_key_canonical TEXT,
    target_key_sha256 TEXT,
    target_key_parts JSONB NOT NULL DEFAULT '[]'::jsonb,
    target_identity_key TEXT,
    status TEXT NOT NULL,
    exception_type TEXT,
    exception_detail JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT identity_entries_row_index_check CHECK (source_row_index >= 0),
    CONSTRAINT identity_entries_names_not_blank CHECK (
        length(btrim(namespace_key)) > 0
        AND length(btrim(source_object)) > 0
        AND length(btrim(target_entity)) > 0
    ),
    CONSTRAINT identity_entries_status_check
        CHECK (status IN ('RESOLVED', 'HELD')),
    CONSTRAINT identity_entries_source_hash_check
        CHECK (source_key_sha256 IS NULL OR source_key_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT identity_entries_target_hash_check
        CHECK (target_key_sha256 IS NULL OR target_key_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT identity_entries_target_identity_check
        CHECK (target_identity_key IS NULL OR target_identity_key ~ '^[0-9a-f]{64}$'),
    CONSTRAINT identity_entries_state_consistency_check CHECK (
        (
            status = 'RESOLVED'
            AND exception_type IS NULL
            AND target_identity_key IS NOT NULL
            AND target_key_sha256 IS NOT NULL
        )
        OR (
            status = 'HELD'
            AND exception_type IS NOT NULL
            AND length(btrim(exception_type)) > 0
        )
    ),
    CONSTRAINT identity_entries_json_types_check CHECK (
        jsonb_typeof(source_key_parts) = 'array'
        AND jsonb_typeof(alternate_keys) = 'array'
        AND jsonb_typeof(target_key_parts) = 'array'
        AND jsonb_typeof(exception_detail) = 'object'
    ),
    CONSTRAINT identity_entries_tenant_project_id_key
        UNIQUE (tenant_id, project_id, id),
    CONSTRAINT identity_entries_row_key
        UNIQUE (tenant_id, project_id, registry_id, source_object, source_row_index),
    CONSTRAINT identity_entries_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT identity_entries_registry_fk
        FOREIGN KEY (tenant_id, project_id, registry_id)
        REFERENCES identity_registries (tenant_id, project_id, id),
    CONSTRAINT identity_entries_source_snapshot_fk
        FOREIGN KEY (tenant_id, project_id, source_snapshot_id)
        REFERENCES connector_snapshots (tenant_id, project_id, id),
    CONSTRAINT identity_entries_connection_fk
        FOREIGN KEY (tenant_id, project_id, source_connection_id)
        REFERENCES connector_connections (tenant_id, project_id, id)
);

CREATE INDEX identity_entries_registry_status_idx
    ON identity_entries (tenant_id, project_id, registry_id, status, source_row_index);
CREATE INDEX identity_entries_target_identity_idx
    ON identity_entries (tenant_id, project_id, target_identity_key)
    WHERE target_identity_key IS NOT NULL;
CREATE INDEX identity_entries_source_key_idx
    ON identity_entries (tenant_id, project_id, source_key_sha256)
    WHERE source_key_sha256 IS NOT NULL;

CREATE TABLE relationship_plans (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    mapping_version_id UUID NOT NULL,
    source_schema_snapshot_id UUID NOT NULL,
    target_schema_snapshot_id UUID NOT NULL,
    planner_version TEXT NOT NULL,
    cycle_strategy TEXT NOT NULL,
    status TEXT NOT NULL,
    artifact_sha256 TEXT NOT NULL,
    artifact JSONB NOT NULL,
    summary JSONB NOT NULL,
    created_by_membership_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT relationship_plans_version_not_blank
        CHECK (length(btrim(planner_version)) > 0),
    CONSTRAINT relationship_plans_strategy_check CHECK (
        cycle_strategy IN ('REJECT', 'DEFER_NULLABLE_SELF_REFERENCE')
    ),
    CONSTRAINT relationship_plans_status_check CHECK (
        status IN (
            'ORDERED_PLAN_READY',
            'BLOCKED_CYCLE',
            'BLOCKED_UNRESOLVED'
        )
    ),
    CONSTRAINT relationship_plans_hash_check
        CHECK (artifact_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT relationship_plans_json_types_check CHECK (
        jsonb_typeof(artifact) = 'object' AND jsonb_typeof(summary) = 'object'
    ),
    CONSTRAINT relationship_plans_tenant_project_id_key
        UNIQUE (tenant_id, project_id, id),
    CONSTRAINT relationship_plans_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT relationship_plans_mapping_version_fk
        FOREIGN KEY (tenant_id, project_id, mapping_version_id)
        REFERENCES mapping_versions (tenant_id, project_id, id),
    CONSTRAINT relationship_plans_source_schema_fk
        FOREIGN KEY (tenant_id, project_id, source_schema_snapshot_id)
        REFERENCES schema_snapshots (tenant_id, project_id, id),
    CONSTRAINT relationship_plans_target_schema_fk
        FOREIGN KEY (tenant_id, project_id, target_schema_snapshot_id)
        REFERENCES schema_snapshots (tenant_id, project_id, id),
    CONSTRAINT relationship_plans_creator_membership_fk
        FOREIGN KEY (tenant_id, created_by_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX relationship_plans_project_created_idx
    ON relationship_plans (tenant_id, project_id, created_at DESC, id);

CREATE TABLE identity_exceptions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    source_type TEXT NOT NULL,
    source_id UUID NOT NULL,
    exception_type TEXT NOT NULL,
    blocking BOOLEAN NOT NULL DEFAULT true,
    entity TEXT,
    parent_entity TEXT,
    source_object TEXT,
    source_row_index BIGINT,
    reference_key_sha256 TEXT,
    detail JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT identity_exceptions_source_type_check
        CHECK (source_type IN ('IDENTITY_REGISTRY', 'RELATIONSHIP_PLAN')),
    CONSTRAINT identity_exceptions_type_not_blank
        CHECK (length(btrim(exception_type)) > 0),
    CONSTRAINT identity_exceptions_row_index_check
        CHECK (source_row_index IS NULL OR source_row_index >= 0),
    CONSTRAINT identity_exceptions_hash_check CHECK (
        reference_key_sha256 IS NULL
        OR reference_key_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT identity_exceptions_detail_object_check
        CHECK (jsonb_typeof(detail) = 'object'),
    CONSTRAINT identity_exceptions_tenant_project_id_key
        UNIQUE (tenant_id, project_id, id),
    CONSTRAINT identity_exceptions_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id)
);

CREATE INDEX identity_exceptions_project_created_idx
    ON identity_exceptions (tenant_id, project_id, created_at DESC, id);
CREATE INDEX identity_exceptions_source_idx
    ON identity_exceptions (tenant_id, project_id, source_type, source_id);

CREATE FUNCTION p06_reject_immutable_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION '% is immutable; % is not allowed', TG_TABLE_NAME, TG_OP;
END;
$$;

CREATE TRIGGER identity_registries_immutable
BEFORE UPDATE OR DELETE ON identity_registries
FOR EACH ROW
EXECUTE FUNCTION p06_reject_immutable_mutation();

CREATE TRIGGER identity_entries_immutable
BEFORE UPDATE OR DELETE ON identity_entries
FOR EACH ROW
EXECUTE FUNCTION p06_reject_immutable_mutation();

CREATE TRIGGER relationship_plans_immutable
BEFORE UPDATE OR DELETE ON relationship_plans
FOR EACH ROW
EXECUTE FUNCTION p06_reject_immutable_mutation();

CREATE TRIGGER identity_exceptions_immutable
BEFORE UPDATE OR DELETE ON identity_exceptions
FOR EACH ROW
EXECUTE FUNCTION p06_reject_immutable_mutation();

CREATE TRIGGER identity_registries_require_active_project
BEFORE INSERT ON identity_registries
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();

CREATE TRIGGER identity_entries_require_active_project
BEFORE INSERT ON identity_entries
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();

CREATE TRIGGER relationship_plans_require_active_project
BEFORE INSERT ON relationship_plans
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();

CREATE TRIGGER identity_exceptions_require_active_project
BEFORE INSERT ON identity_exceptions
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();
