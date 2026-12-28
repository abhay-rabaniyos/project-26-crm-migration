"""P06 identity registry, dependency plan and exception queue service."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from app.errors import ApiError
from app.identity.dependencies import (
    CYCLE_STRATEGIES,
    PLANNER_VERSION,
    build_relationship_plan_artifact,
)
from app.identity.keys import (
    IDENTITY_ENGINE_VERSION,
    KEY_TYPES,
    build_identity_registry_artifact,
    canonical_json,
    normalize_key_definition,
    sha256_text,
)
from app.repositories.audit import insert_audit_event
from app.scope.context import ScopeContext
from app.services.project_access import require_project_access

SNAPSHOT_COLUMNS = """
    id, tenant_id, project_id, connection_id, version, connector_type,
    direction, source_identity, selected_objects, captured_at, manifest,
    schema_hash, content_hash, manifest_sha256, row_count,
    created_by_membership_id, created_at
"""

SCHEMA_COLUMNS = """
    id, tenant_id, project_id, connection_id, snapshot_id, connector_type,
    direction, registry_version, schema_hash, normalized_schema,
    source_identity, created_by_membership_id, created_at
"""

MAPPING_VERSION_COLUMNS = """
    id, tenant_id, project_id, mapping_set_id, version, parent_version_id,
    source_connection_id, target_connection_id,
    source_schema_snapshot_id, target_schema_snapshot_id,
    source_schema_hash, target_schema_hash, rules_version,
    engine_version, score_version, artifact_sha256, artifact,
    created_by_membership_id, created_at
"""

REGISTRY_COLUMNS = """
    id, tenant_id, project_id, source_connection_id, source_snapshot_id,
    source_schema_snapshot_id, target_schema_snapshot_id, source_object,
    target_entity, engine_version, key_definition, alternate_keys,
    artifact_sha256, artifact, summary, created_by_membership_id, created_at
"""

ENTRY_COLUMNS = """
    id, tenant_id, project_id, registry_id, source_connection_id,
    source_snapshot_id, source_object, source_row_index, namespace_key,
    source_key_canonical, source_key_sha256, source_key_parts, alternate_keys,
    target_entity, target_key_canonical, target_key_sha256, target_key_parts,
    target_identity_key, status, exception_type, exception_detail, created_at
"""

PLAN_COLUMNS = """
    id, tenant_id, project_id, mapping_version_id, source_schema_snapshot_id,
    target_schema_snapshot_id, planner_version, cycle_strategy, status,
    artifact_sha256, artifact, summary, created_by_membership_id, created_at
"""

EXCEPTION_COLUMNS = """
    id, tenant_id, project_id, source_type, source_id, exception_type,
    blocking, entity, parent_entity, source_object, source_row_index,
    reference_key_sha256, detail, created_at
"""


def _iso(value: Any) -> Any:
    return value.isoformat() if hasattr(value, "isoformat") else value


def _audit(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    action: str,
    entity_type: str,
    entity_id: UUID | None,
    correlation_id: str | None,
    metadata: dict[str, Any] | None = None,
) -> None:
    insert_audit_event(
        db,
        tenant_id=scope.tenant_id,
        project_id=project_id,
        actor_user_id=scope.user_id,
        actor_membership_id=scope.membership_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        correlation_id=correlation_id,
        metadata=metadata or {},
    )


def _load_snapshot(
    db: psycopg.Connection, scope: ScopeContext, project_id: UUID, snapshot_id: UUID
) -> dict[str, Any]:
    row = db.execute(
        f"""
        SELECT {SNAPSHOT_COLUMNS} FROM connector_snapshots
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, snapshot_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "SNAPSHOT_NOT_FOUND", "Snapshot was not found.")
    return row


def _load_schema(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    schema_snapshot_id: UUID,
) -> dict[str, Any]:
    row = db.execute(
        f"""
        SELECT {SCHEMA_COLUMNS} FROM schema_snapshots
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, schema_snapshot_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "SCHEMA_SNAPSHOT_NOT_FOUND", "Schema snapshot was not found.")
    return row


def _resolve_object(
    schema: dict[str, Any], reference: str
) -> dict[str, Any] | None:
    objects = (schema.get("normalized_schema") or {}).get("objects") or []
    wanted = str(reference).strip()
    matches = []
    for obj in objects:
        name = str(obj.get("name") or "")
        table = str(obj.get("table") or "")
        leaf = name.split(".")[-1]
        if wanted in {name, table, leaf}:
            matches.append(obj)
    if len(matches) == 1:
        return matches[0]
    return None


def _validate_key_definition(
    key_definition: list[dict[str, Any]],
    *,
    code: str,
) -> list[dict[str, str]]:
    if not isinstance(key_definition, list) or not key_definition:
        raise ApiError(422, code, "A key definition with at least one part is required.")
    if len(key_definition) > 8:
        raise ApiError(422, code, "A key definition may have at most 8 parts.")
    normalized = normalize_key_definition(key_definition)
    source_columns: list[str] = []
    target_columns: list[str] = []
    for part in normalized:
        if not part["source_column"] or not part["target_column"]:
            raise ApiError(422, code, "Each key part needs a source and target column.")
        if part["type"] not in KEY_TYPES:
            raise ApiError(
                422,
                code,
                "Key part type must be one of: " + ", ".join(KEY_TYPES) + ".",
            )
        source_columns.append(part["source_column"])
        target_columns.append(part["target_column"])
    if len(set(source_columns)) != len(source_columns):
        raise ApiError(422, code, "Key source columns must be unique.")
    if len(set(target_columns)) != len(target_columns):
        raise ApiError(422, code, "Key target columns must be unique.")
    return normalized


def _validate_alternate_keys(
    alternate_keys: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not isinstance(alternate_keys, list):
        raise ApiError(422, "IDENTITY_ALTERNATE_KEY_INVALID", "Alternate keys must be a list.")
    if len(alternate_keys) > 8:
        raise ApiError(
            422, "IDENTITY_ALTERNATE_KEY_INVALID", "At most 8 alternate keys are allowed."
        )
    normalized: list[dict[str, Any]] = []
    names: set[str] = set()
    for item in alternate_keys:
        if not isinstance(item, dict):
            raise ApiError(
                422, "IDENTITY_ALTERNATE_KEY_INVALID", "Each alternate key must be an object."
            )
        name = str(item.get("name") or "").strip()
        if not name or len(name) > 100 or any(ord(ch) < 32 for ch in name):
            raise ApiError(
                422,
                "IDENTITY_ALTERNATE_KEY_INVALID",
                "Each alternate key needs a non-empty name without control characters.",
            )
        if name in names:
            raise ApiError(
                422, "IDENTITY_ALTERNATE_KEY_INVALID", "Alternate key names must be unique."
            )
        names.add(name)
        parts = _validate_key_definition(
            item.get("parts") or [], code="IDENTITY_ALTERNATE_KEY_INVALID"
        )
        normalized.append({"name": name, "parts": parts})
    return normalized


def _registry_dict(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    row: dict[str, Any],
    *,
    include_entries: bool,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": str(row["id"]),
        "tenant_id": str(row["tenant_id"]),
        "project_id": str(row["project_id"]),
        "source_connection_id": str(row["source_connection_id"]),
        "source_snapshot_id": str(row["source_snapshot_id"]),
        "source_schema_snapshot_id": str(row["source_schema_snapshot_id"]),
        "target_schema_snapshot_id": str(row["target_schema_snapshot_id"]),
        "source_object": row["source_object"],
        "target_entity": row["target_entity"],
        "engine_version": row["engine_version"],
        "key_definition": row["key_definition"],
        "alternate_keys": row["alternate_keys"],
        "artifact_sha256": row["artifact_sha256"],
        "summary": row["summary"],
        "created_by_membership_id": str(row["created_by_membership_id"]),
        "created_at": _iso(row["created_at"]),
        "no_automatic_merge": True,
    }
    if include_entries:
        entry_rows = db.execute(
            f"""
            SELECT {ENTRY_COLUMNS} FROM identity_entries
            WHERE tenant_id = %s AND project_id = %s AND registry_id = %s
            ORDER BY source_row_index
            """,
            (scope.tenant_id, project_id, row["id"]),
        ).fetchall()
        payload["entries"] = [_entry_dict(entry) for entry in entry_rows]
        payload["artifact"] = row["artifact"]
    return payload


def _entry_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "registry_id": str(row["registry_id"]),
        "source_connection_id": str(row["source_connection_id"]),
        "source_snapshot_id": str(row["source_snapshot_id"]),
        "source_object": row["source_object"],
        "source_row_index": row["source_row_index"],
        "namespace_key": row["namespace_key"],
        "source_key_canonical": row["source_key_canonical"],
        "source_key_sha256": row["source_key_sha256"],
        "source_key_parts": row["source_key_parts"],
        "alternate_keys": row["alternate_keys"],
        "target_entity": row["target_entity"],
        "target_key_canonical": row["target_key_canonical"],
        "target_key_sha256": row["target_key_sha256"],
        "target_key_parts": row["target_key_parts"],
        "target_identity_key": row["target_identity_key"],
        "status": row["status"],
        "exception_type": row["exception_type"],
        "exception_detail": row["exception_detail"],
        "created_at": _iso(row["created_at"]),
    }


def _plan_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "tenant_id": str(row["tenant_id"]),
        "project_id": str(row["project_id"]),
        "mapping_version_id": str(row["mapping_version_id"]),
        "source_schema_snapshot_id": str(row["source_schema_snapshot_id"]),
        "target_schema_snapshot_id": str(row["target_schema_snapshot_id"]),
        "planner_version": row["planner_version"],
        "cycle_strategy": row["cycle_strategy"],
        "status": row["status"],
        "artifact_sha256": row["artifact_sha256"],
        "summary": row["summary"],
        "created_by_membership_id": str(row["created_by_membership_id"]),
        "created_at": _iso(row["created_at"]),
        "artifact": row["artifact"],
        "no_guessed_foreign_keys": True,
        "no_automatic_merge": True,
    }


def _exception_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "tenant_id": str(row["tenant_id"]),
        "project_id": str(row["project_id"]),
        "source_type": row["source_type"],
        "source_id": str(row["source_id"]),
        "exception_type": row["exception_type"],
        "blocking": bool(row["blocking"]),
        "entity": row["entity"],
        "parent_entity": row["parent_entity"],
        "source_object": row["source_object"],
        "source_row_index": row["source_row_index"],
        "reference_key_sha256": row["reference_key_sha256"],
        "detail": row["detail"],
        "created_at": _iso(row["created_at"]),
    }


def _insert_exceptions(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    source_type: str,
    source_id: UUID,
    exceptions: list[dict[str, Any]],
) -> None:
    for exception in exceptions:
        db.execute(
            """
            INSERT INTO identity_exceptions (
                tenant_id, project_id, source_type, source_id, exception_type,
                blocking, entity, parent_entity, source_object, source_row_index,
                reference_key_sha256, detail
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                scope.tenant_id,
                project_id,
                source_type,
                source_id,
                exception["exception_type"],
                bool(exception.get("blocking", True)),
                exception.get("entity"),
                exception.get("parent_entity"),
                exception.get("source_object"),
                exception.get("source_row_index"),
                exception.get("reference_key_sha256"),
                Jsonb(exception.get("detail") or {}),
            ),
        )


# ------------------------------------------------------- P06-W01 identity registry


def create_identity_registry(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    source_snapshot_id: UUID,
    source_schema_snapshot_id: UUID,
    source_object: str,
    target_schema_snapshot_id: UUID,
    target_entity: str,
    key_definition: list[dict[str, Any]],
    alternate_keys: list[dict[str, Any]] | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    require_project_access(
        db,
        scope,
        project_id,
        action="IDENTITY_REGISTRY_CREATE",
        allowed_roles={"ANALYST"},
        require_active=True,
        correlation_id=correlation_id,
    )
    clean_source_object = str(source_object or "").strip()
    clean_target_entity = str(target_entity or "").strip()
    if (
        not clean_source_object
        or not clean_target_entity
        or len(clean_source_object) > 200
        or len(clean_target_entity) > 200
        or any(ord(ch) < 32 for ch in clean_source_object + clean_target_entity)
    ):
        raise ApiError(
            422,
            "IDENTITY_REGISTRY_INVALID",
            "Source object and target entity must be non-empty names without control characters.",
        )
    definition = _validate_key_definition(key_definition, code="IDENTITY_KEY_DEFINITION_INVALID")
    alternates = _validate_alternate_keys(alternate_keys or [])

    source_snapshot = _load_snapshot(db, scope, project_id, source_snapshot_id)
    if source_snapshot["direction"] != "SOURCE":
        raise ApiError(
            422,
            "IDENTITY_SOURCE_DIRECTION_INVALID",
            "The source snapshot must have SOURCE direction.",
        )
    source_schema = _load_schema(db, scope, project_id, source_schema_snapshot_id)
    if source_schema["direction"] != "SOURCE":
        raise ApiError(
            422,
            "IDENTITY_SOURCE_DIRECTION_INVALID",
            "The source schema snapshot must have SOURCE direction.",
        )
    if str(source_schema["connection_id"]) != str(source_snapshot["connection_id"]):
        raise ApiError(
            422,
            "IDENTITY_SOURCE_BINDING_MISMATCH",
            "The source snapshot and source schema snapshot belong to different connections.",
        )
    source_obj = _resolve_object(source_schema, clean_source_object)
    if source_obj is None:
        raise ApiError(
            422,
            "IDENTITY_SOURCE_OBJECT_UNKNOWN",
            "The source schema snapshot has no unique matching source object.",
        )
    source_columns = {
        str(column.get("name")) for column in source_obj.get("columns") or []
    }
    required_source_columns = [part["source_column"] for part in definition]
    for alternate in alternates:
        required_source_columns.extend(part["source_column"] for part in alternate["parts"])
    missing_source = sorted(set(required_source_columns) - source_columns)
    if missing_source:
        raise ApiError(
            422,
            "IDENTITY_SOURCE_COLUMN_UNKNOWN",
            "Source key columns are not in the source schema: " + ", ".join(missing_source),
        )

    target_schema = _load_schema(db, scope, project_id, target_schema_snapshot_id)
    if target_schema["direction"] != "DESTINATION":
        raise ApiError(
            422,
            "IDENTITY_TARGET_DIRECTION_INVALID",
            "The target schema snapshot must have DESTINATION direction.",
        )
    target_obj = _resolve_object(target_schema, clean_target_entity)
    if target_obj is None:
        raise ApiError(
            422,
            "IDENTITY_TARGET_ENTITY_UNKNOWN",
            "The target schema snapshot has no unique matching target entity.",
        )
    target_columns = {
        str(column.get("name")): column for column in target_obj.get("columns") or []
    }
    target_key_columns = [part["target_column"] for part in definition]
    missing_target = sorted(set(target_key_columns) - set(target_columns))
    if missing_target:
        raise ApiError(
            422,
            "IDENTITY_TARGET_COLUMN_UNKNOWN",
            "Target key columns are not in the target entity: " + ", ".join(missing_target),
        )
    declared_keys: list[list[str]] = []
    if target_obj.get("constraint_status") != "DECLARED":
        raise ApiError(
            422,
            "IDENTITY_TARGET_KEY_NOT_DECLARED",
            "Target key capability must be declared; file targets keep UNKNOWN constraints.",
        )
    if target_obj.get("primary_key"):
        declared_keys.append(list(target_obj.get("primary_key") or []))
    for unique_key in target_obj.get("unique_keys") or []:
        declared_keys.append(list(unique_key.get("columns") or []))
    if not any(
        len(key) == len(target_key_columns) and set(key) == set(target_key_columns)
        for key in declared_keys
    ):
        raise ApiError(
            422,
            "IDENTITY_TARGET_KEY_NOT_DECLARED",
            "The target key columns must match a declared primary or unique target key.",
        )

    row = db.execute(
        """
        SELECT row_index, row_data FROM snapshot_rows
        WHERE tenant_id = %s AND project_id = %s AND snapshot_id = %s
          AND object_name = %s
        ORDER BY row_index
        """,
        (scope.tenant_id, project_id, source_snapshot_id, str(source_obj.get("name"))),
    ).fetchall()
    if not row:
        raise ApiError(
            422,
            "IDENTITY_SOURCE_DATASET_MISSING",
            "Retained complete snapshot rows are required for identity registry creation.",
        )
    rows = [(int(item["row_index"]), item["row_data"] or {}) for item in row]

    artifact = build_identity_registry_artifact(
        tenant_id=str(scope.tenant_id),
        project_id=str(project_id),
        source_connection_id=str(source_snapshot["connection_id"]),
        source_snapshot_id=str(source_snapshot_id),
        source_object=str(source_obj.get("name")),
        target_entity=str(target_obj.get("name")),
        key_definition=definition,
        alternate_keys=alternates,
        rows=rows,
    )
    artifact_sha256 = sha256_text(canonical_json(artifact))
    with db.transaction():
        registry_row = db.execute(
            f"""
            INSERT INTO identity_registries (
                tenant_id, project_id, source_connection_id, source_snapshot_id,
                source_schema_snapshot_id, target_schema_snapshot_id, source_object,
                target_entity, engine_version, key_definition, alternate_keys,
                artifact_sha256, artifact, summary, created_by_membership_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {REGISTRY_COLUMNS}
            """,
            (
                scope.tenant_id,
                project_id,
                source_snapshot["connection_id"],
                source_snapshot_id,
                source_schema_snapshot_id,
                target_schema_snapshot_id,
                str(source_obj.get("name")),
                str(target_obj.get("name")),
                IDENTITY_ENGINE_VERSION,
                Jsonb(definition),
                Jsonb(alternates),
                artifact_sha256,
                Jsonb(artifact),
                Jsonb(artifact["summary"]),
                scope.membership_id,
            ),
        ).fetchone()
        for entry in artifact["entries"]:
            db.execute(
                """
                INSERT INTO identity_entries (
                    tenant_id, project_id, registry_id, source_connection_id,
                    source_snapshot_id, source_object, source_row_index,
                    namespace_key, source_key_canonical, source_key_sha256,
                    source_key_parts, alternate_keys, target_entity,
                    target_key_canonical, target_key_sha256, target_key_parts,
                    target_identity_key, status, exception_type, exception_detail
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    scope.tenant_id,
                    project_id,
                    registry_row["id"],
                    source_snapshot["connection_id"],
                    source_snapshot_id,
                    str(source_obj.get("name")),
                    entry["source_row_index"],
                    entry["namespace_key"],
                    entry["source_key_canonical"],
                    entry["source_key_sha256"],
                    Jsonb(entry["source_key_parts"]),
                    Jsonb(entry["alternate_keys"]),
                    entry["target_entity"],
                    entry["target_key_canonical"],
                    entry["target_key_sha256"],
                    Jsonb(entry["target_key_parts"]),
                    entry["target_identity_key"],
                    entry["status"],
                    entry["exception_type"],
                    Jsonb(entry["exception_detail"]),
                ),
            )
        _insert_exceptions(
            db,
            scope,
            project_id,
            source_type="IDENTITY_REGISTRY",
            source_id=registry_row["id"],
            exceptions=artifact["exceptions"],
        )
        _audit(
            db,
            scope,
            project_id,
            action="IDENTITY_REGISTRY_CREATED",
            entity_type="IDENTITY_REGISTRY",
            entity_id=registry_row["id"],
            correlation_id=correlation_id,
            metadata={
                "registry_id": registry_row["id"],
                "source_object": str(source_obj.get("name")),
                "target_entity": str(target_obj.get("name")),
                "artifact_sha256": artifact_sha256,
                "engine_version": IDENTITY_ENGINE_VERSION,
                "summary": artifact["summary"],
                "no_automatic_merge": True,
            },
        )
    return _registry_dict(db, scope, project_id, registry_row, include_entries=True)


def list_identity_registries(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    correlation_id: str | None = None,
) -> list[dict[str, Any]]:
    require_project_access(
        db,
        scope,
        project_id,
        action="IDENTITY_REGISTRY_LIST",
        correlation_id=correlation_id,
    )
    rows = db.execute(
        f"""
        SELECT {REGISTRY_COLUMNS} FROM identity_registries
        WHERE tenant_id = %s AND project_id = %s
        ORDER BY created_at DESC, id DESC
        LIMIT 100
        """,
        (scope.tenant_id, project_id),
    ).fetchall()
    return [
        _registry_dict(db, scope, project_id, row, include_entries=False)
        for row in rows
    ]


def get_identity_registry(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    registry_id: UUID,
    *,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    require_project_access(
        db,
        scope,
        project_id,
        action="IDENTITY_REGISTRY_READ",
        correlation_id=correlation_id,
    )
    row = db.execute(
        f"""
        SELECT {REGISTRY_COLUMNS} FROM identity_registries
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, registry_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "IDENTITY_REGISTRY_NOT_FOUND", "Identity registry was not found.")
    return _registry_dict(db, scope, project_id, row, include_entries=True)


# ------------------------------------------------------- P06-W02/W03 dependency plan


def create_relationship_plan(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    mapping_version_id: UUID,
    identity_registry_ids: list[UUID],
    cycle_strategy: str = "REJECT",
    correlation_id: str | None = None,
) -> dict[str, Any]:
    require_project_access(
        db,
        scope,
        project_id,
        action="RELATIONSHIP_PLAN_CREATE",
        allowed_roles={"ANALYST"},
        require_active=True,
        correlation_id=correlation_id,
    )
    if cycle_strategy not in CYCLE_STRATEGIES:
        raise ApiError(
            422,
            "CYCLE_STRATEGY_INVALID",
            "Cycle strategy must be REJECT or DEFER_NULLABLE_SELF_REFERENCE.",
        )
    if not identity_registry_ids:
        raise ApiError(
            422,
            "IDENTITY_REGISTRY_REQUIRED",
            "At least one identity registry is required.",
        )
    if len(identity_registry_ids) > 20:
        raise ApiError(
            422,
            "IDENTITY_REGISTRY_LIMIT",
            "At most 20 identity registries are allowed in one plan.",
        )
    if len(set(str(item) for item in identity_registry_ids)) != len(identity_registry_ids):
        raise ApiError(
            422,
            "IDENTITY_REGISTRY_DUPLICATE",
            "Identity registry IDs must be unique.",
        )
    version = db.execute(
        f"""
        SELECT {MAPPING_VERSION_COLUMNS} FROM mapping_versions
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, mapping_version_id),
    ).fetchone()
    if version is None:
        raise ApiError(404, "MAPPING_VERSION_NOT_FOUND", "Mapping version was not found.")
    source_schema = _load_schema(
        db, scope, project_id, version["source_schema_snapshot_id"]
    )
    target_schema = _load_schema(
        db, scope, project_id, version["target_schema_snapshot_id"]
    )

    registries: list[dict[str, Any]] = []
    rows_by_registry: dict[str, dict[int, dict[str, Any]]] = {}
    for registry_id in identity_registry_ids:
        registry_row = db.execute(
            f"""
            SELECT {REGISTRY_COLUMNS} FROM identity_registries
            WHERE tenant_id = %s AND project_id = %s AND id = %s
            """,
            (scope.tenant_id, project_id, registry_id),
        ).fetchone()
        if registry_row is None:
            raise ApiError(
                404, "IDENTITY_REGISTRY_NOT_FOUND", "Identity registry was not found."
            )
        if str(registry_row["target_schema_snapshot_id"]) != str(
            version["target_schema_snapshot_id"]
        ):
            raise ApiError(
                422,
                "IDENTITY_REGISTRY_TARGET_SCHEMA_MISMATCH",
                "Every identity registry must bind the same target schema snapshot as the mapping version.",
            )
        if str(registry_row["source_connection_id"]) != str(version["source_connection_id"]):
            raise ApiError(
                422,
                "IDENTITY_REGISTRY_SOURCE_CONNECTION_MISMATCH",
                "Every identity registry must bind the same source connection as the mapping version.",
            )
        if str(registry_row["source_schema_snapshot_id"]) != str(
            version["source_schema_snapshot_id"]
        ):
            raise ApiError(
                422,
                "IDENTITY_REGISTRY_SOURCE_SCHEMA_MISMATCH",
                "Every identity registry must bind the same source schema snapshot as the mapping version.",
            )
        entry_rows = db.execute(
            f"""
            SELECT {ENTRY_COLUMNS} FROM identity_entries
            WHERE tenant_id = %s AND project_id = %s AND registry_id = %s
            ORDER BY source_row_index
            """,
            (scope.tenant_id, project_id, registry_row["id"]),
        ).fetchall()
        entries = [_entry_dict(entry) for entry in entry_rows]
        row_rows = db.execute(
            """
            SELECT row_index, row_data FROM snapshot_rows
            WHERE tenant_id = %s AND project_id = %s AND snapshot_id = %s
              AND object_name = %s
            ORDER BY row_index
            """,
            (
                scope.tenant_id,
                project_id,
                registry_row["source_snapshot_id"],
                registry_row["source_object"],
            ),
        ).fetchall()
        rows_by_registry[str(registry_row["id"])] = {
            int(item["row_index"]): (item["row_data"] or {}) for item in row_rows
        }
        registries.append(
            {
                "id": str(registry_row["id"]),
                "artifact_sha256": registry_row["artifact_sha256"],
                "source_connection_id": str(registry_row["source_connection_id"]),
                "source_snapshot_id": str(registry_row["source_snapshot_id"]),
                "source_object": registry_row["source_object"],
                "target_entity": registry_row["target_entity"],
                "key_definition": list(registry_row["key_definition"] or []),
                "entries": entries,
            }
        )

    artifact = build_relationship_plan_artifact(
        tenant_id=str(scope.tenant_id),
        project_id=str(project_id),
        mapping_version_id=str(version["id"]),
        mapping_artifact_sha256=version["artifact_sha256"],
        source_schema_snapshot_id=str(version["source_schema_snapshot_id"]),
        target_schema_snapshot_id=str(version["target_schema_snapshot_id"]),
        target_schema_hash=str(version["target_schema_hash"]),
        mapping_artifact=version["artifact"] or {},
        target_schema=target_schema["normalized_schema"] or {},
        registries=registries,
        rows_by_registry=rows_by_registry,
        cycle_strategy=cycle_strategy,
    )
    artifact_sha256 = sha256_text(canonical_json(artifact))
    with db.transaction():
        plan_row = db.execute(
            f"""
            INSERT INTO relationship_plans (
                tenant_id, project_id, mapping_version_id,
                source_schema_snapshot_id, target_schema_snapshot_id,
                planner_version, cycle_strategy, status, artifact_sha256,
                artifact, summary, created_by_membership_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {PLAN_COLUMNS}
            """,
            (
                scope.tenant_id,
                project_id,
                version["id"],
                version["source_schema_snapshot_id"],
                version["target_schema_snapshot_id"],
                PLANNER_VERSION,
                cycle_strategy,
                artifact["status"],
                artifact_sha256,
                Jsonb(artifact),
                Jsonb(artifact["summary"]),
                scope.membership_id,
            ),
        ).fetchone()
        _insert_exceptions(
            db,
            scope,
            project_id,
            source_type="RELATIONSHIP_PLAN",
            source_id=plan_row["id"],
            exceptions=artifact["exceptions"],
        )
        _audit(
            db,
            scope,
            project_id,
            action="RELATIONSHIP_PLAN_CREATED",
            entity_type="RELATIONSHIP_PLAN",
            entity_id=plan_row["id"],
            correlation_id=correlation_id,
            metadata={
                "relationship_plan_id": plan_row["id"],
                "mapping_version_id": version["id"],
                "mapping_artifact_sha256": version["artifact_sha256"],
                "cycle_strategy": cycle_strategy,
                "status": artifact["status"],
                "planner_version": PLANNER_VERSION,
                "artifact_sha256": artifact_sha256,
                "registry_ids": [str(item) for item in identity_registry_ids],
                "summary": artifact["summary"],
                "no_guessed_foreign_keys": True,
                "no_automatic_merge": True,
            },
        )
    return _plan_dict(plan_row)


def list_relationship_plans(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    correlation_id: str | None = None,
) -> list[dict[str, Any]]:
    require_project_access(
        db,
        scope,
        project_id,
        action="RELATIONSHIP_PLAN_LIST",
        correlation_id=correlation_id,
    )
    rows = db.execute(
        f"""
        SELECT {PLAN_COLUMNS} FROM relationship_plans
        WHERE tenant_id = %s AND project_id = %s
        ORDER BY created_at DESC, id DESC
        LIMIT 100
        """,
        (scope.tenant_id, project_id),
    ).fetchall()
    return [_plan_dict(row) for row in rows]


def get_relationship_plan(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    plan_id: UUID,
    *,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    require_project_access(
        db,
        scope,
        project_id,
        action="RELATIONSHIP_PLAN_READ",
        correlation_id=correlation_id,
    )
    row = db.execute(
        f"""
        SELECT {PLAN_COLUMNS} FROM relationship_plans
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, plan_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "RELATIONSHIP_PLAN_NOT_FOUND", "Relationship plan was not found.")
    return _plan_dict(row)


def list_identity_exceptions(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    source_type: str | None = None,
    source_id: UUID | None = None,
    correlation_id: str | None = None,
) -> list[dict[str, Any]]:
    require_project_access(
        db,
        scope,
        project_id,
        action="IDENTITY_EXCEPTION_LIST",
        correlation_id=correlation_id,
    )
    conditions = ["tenant_id = %s", "project_id = %s"]
    params: list[Any] = [scope.tenant_id, project_id]
    if source_type is not None:
        if source_type not in {"IDENTITY_REGISTRY", "RELATIONSHIP_PLAN"}:
            raise ApiError(
                422,
                "IDENTITY_EXCEPTION_FILTER_INVALID",
                "Source type must be IDENTITY_REGISTRY or RELATIONSHIP_PLAN.",
            )
        conditions.append("source_type = %s")
        params.append(source_type)
    if source_id is not None:
        conditions.append("source_id = %s")
        params.append(source_id)
    rows = db.execute(
        f"""
        SELECT {EXCEPTION_COLUMNS} FROM identity_exceptions
        WHERE {' AND '.join(conditions)}
        ORDER BY created_at DESC, id DESC
        LIMIT 500
        """,
        params,
    ).fetchall()
    return [_exception_dict(row) for row in rows]
