"""P04 mapping service: deterministic candidates and immutable draft versions."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from app.errors import ApiError
from app.mapping.engine import (
    ENGINE_VERSION,
    RULES_VERSION,
    SCORE_VERSION,
    MappingValidationError,
    apply_dispositions,
    build_mapping_artifact,
    mapping_artifact_hash,
    validate_dispositions,
)
from app.repositories.audit import insert_audit_event, record_audit_event
from app.scope.context import ScopeContext
from app.services.project_access import require_project_access

SCHEMA_COLUMNS = """
    id, tenant_id, project_id, connection_id, snapshot_id, connector_type,
    direction, registry_version, schema_hash, normalized_schema,
    source_identity, created_by_membership_id, created_at
"""

SET_COLUMNS = """
    id, tenant_id, project_id, source_connection_id, target_connection_id,
    source_schema_snapshot_id, target_schema_snapshot_id, rules_version,
    engine_version, score_version, created_by_membership_id, created_at
"""

VERSION_COLUMNS = """
    id, tenant_id, project_id, mapping_set_id, version, parent_version_id,
    source_connection_id, target_connection_id, source_schema_snapshot_id,
    target_schema_snapshot_id, source_schema_hash, target_schema_hash,
    rules_version, engine_version, score_version, artifact_sha256, artifact,
    created_by_membership_id, created_at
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


def _load_schema_snapshot(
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


def _load_set(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    set_id: UUID,
) -> dict[str, Any]:
    row = db.execute(
        f"""
        SELECT {SET_COLUMNS} FROM mapping_sets
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, set_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "MAPPING_SET_NOT_FOUND", "Mapping set was not found.")
    return row


def _stale_markers(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    schema_snapshot_ids: list[UUID],
) -> list[dict[str, Any]]:
    if not schema_snapshot_ids:
        return []
    rows = db.execute(
        """
        SELECT id, schema_diff_id, artifact_type, artifact_id, stale_reason,
               detail, created_at
        FROM drift_stale_markers
        WHERE tenant_id = %s AND project_id = %s
          AND artifact_type = 'SCHEMA_SNAPSHOT'
          AND artifact_id = ANY(%s)
        ORDER BY created_at, id
        """,
        (scope.tenant_id, project_id, schema_snapshot_ids),
    ).fetchall()
    return [
        {
            "id": str(row["id"]),
            "schema_diff_id": str(row["schema_diff_id"]),
            "artifact_type": row["artifact_type"],
            "artifact_id": str(row["artifact_id"]),
            "stale_reason": row["stale_reason"],
            "detail": row["detail"],
            "created_at": _iso(row["created_at"]),
        }
        for row in rows
    ]


def _version_dict(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    row: dict[str, Any],
    *,
    include_artifact: bool = True,
) -> dict[str, Any]:
    markers = _stale_markers(
        db,
        scope,
        project_id,
        [row["source_schema_snapshot_id"], row["target_schema_snapshot_id"]],
    )
    artifact = row["artifact"] or {}
    payload: dict[str, Any] = {
        "id": str(row["id"]),
        "tenant_id": str(row["tenant_id"]),
        "project_id": str(row["project_id"]),
        "mapping_set_id": str(row["mapping_set_id"]),
        "version": row["version"],
        "parent_version_id": (
            str(row["parent_version_id"]) if row["parent_version_id"] else None
        ),
        "source_connection_id": str(row["source_connection_id"]),
        "target_connection_id": str(row["target_connection_id"]),
        "source_schema_snapshot_id": str(row["source_schema_snapshot_id"]),
        "target_schema_snapshot_id": str(row["target_schema_snapshot_id"]),
        "source_schema_hash": row["source_schema_hash"],
        "target_schema_hash": row["target_schema_hash"],
        "rules_version": row["rules_version"],
        "engine_version": row["engine_version"],
        "score_version": row["score_version"],
        "artifact_sha256": row["artifact_sha256"],
        "approval_inherited": False,
        "stale": bool(markers),
        "stale_markers": markers,
        "created_by_membership_id": str(row["created_by_membership_id"]),
        "created_at": _iso(row["created_at"]),
    }
    if include_artifact:
        payload["artifact"] = artifact
        payload["coverage"] = artifact.get("coverage") or {}
        payload["fields"] = artifact.get("fields") or []
    else:
        payload["coverage"] = artifact.get("coverage") or {}
    return payload


def _set_dict(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    row: dict[str, Any],
) -> dict[str, Any]:
    version_rows = db.execute(
        f"""
        SELECT {VERSION_COLUMNS} FROM mapping_versions
        WHERE tenant_id = %s AND project_id = %s AND mapping_set_id = %s
        ORDER BY version
        """,
        (scope.tenant_id, project_id, row["id"]),
    ).fetchall()
    versions = [
        _version_dict(db, scope, project_id, version_row, include_artifact=False)
        for version_row in version_rows
    ]
    latest = versions[-1] if versions else None
    return {
        "id": str(row["id"]),
        "tenant_id": str(row["tenant_id"]),
        "project_id": str(row["project_id"]),
        "source_connection_id": str(row["source_connection_id"]),
        "target_connection_id": str(row["target_connection_id"]),
        "source_schema_snapshot_id": str(row["source_schema_snapshot_id"]),
        "target_schema_snapshot_id": str(row["target_schema_snapshot_id"]),
        "rules_version": row["rules_version"],
        "engine_version": row["engine_version"],
        "score_version": row["score_version"],
        "created_by_membership_id": str(row["created_by_membership_id"]),
        "created_at": _iso(row["created_at"]),
        "latest_version": latest,
        "versions": versions,
    }


def _validation_error(exc: MappingValidationError) -> ApiError:
    return ApiError(422, exc.code, exc.message)


def generate_mapping_version(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    source_schema_snapshot_id: UUID,
    target_schema_snapshot_id: UUID,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """P04-W01/W02/W04: derive deterministic candidates and persist version 1."""
    require_project_access(
        db,
        scope,
        project_id,
        action="MAPPING_VERSION_CREATE",
        allowed_roles={"ANALYST"},
        require_active=True,
        correlation_id=correlation_id,
    )
    if source_schema_snapshot_id == target_schema_snapshot_id:
        raise ApiError(
            422,
            "MAPPING_SCHEMA_INVALID",
            "Source and target schema snapshots must be different versions.",
        )
    source = _load_schema_snapshot(db, scope, project_id, source_schema_snapshot_id)
    target = _load_schema_snapshot(db, scope, project_id, target_schema_snapshot_id)
    if source["direction"] != "SOURCE":
        raise ApiError(
            422,
            "MAPPING_SCHEMA_DIRECTION_INVALID",
            "The source schema snapshot must have SOURCE direction.",
        )
    if target["direction"] != "DESTINATION":
        raise ApiError(
            422,
            "MAPPING_SCHEMA_DIRECTION_INVALID",
            "The target schema snapshot must have DESTINATION direction.",
        )
    bindings = {
        "source_connection_id": str(source["connection_id"]),
        "target_connection_id": str(target["connection_id"]),
        "source_schema_snapshot_id": str(source["id"]),
        "target_schema_snapshot_id": str(target["id"]),
        "source_schema_hash": source["schema_hash"],
        "target_schema_hash": target["schema_hash"],
        "source_connector_type": source["connector_type"],
        "target_connector_type": target["connector_type"],
        "source_object_names": [
            str(obj.get("name")) for obj in (source["normalized_schema"] or {}).get("objects") or []
        ],
        "target_object_names": [
            str(obj.get("name")) for obj in (target["normalized_schema"] or {}).get("objects") or []
        ],
    }
    artifact = build_mapping_artifact(
        source["normalized_schema"] or {},
        target["normalized_schema"] or {},
        bindings=bindings,
        version=1,
        parent_version_id=None,
    )
    artifact_sha256 = mapping_artifact_hash(artifact)
    with db.transaction():
        mapping_set = db.execute(
            f"""
            INSERT INTO mapping_sets (
                tenant_id, project_id, source_connection_id, target_connection_id,
                source_schema_snapshot_id, target_schema_snapshot_id, rules_version,
                engine_version, score_version, created_by_membership_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {SET_COLUMNS}
            """,
            (
                scope.tenant_id,
                project_id,
                source["connection_id"],
                target["connection_id"],
                source["id"],
                target["id"],
                RULES_VERSION,
                ENGINE_VERSION,
                SCORE_VERSION,
                scope.membership_id,
            ),
        ).fetchone()
        row = db.execute(
            f"""
            INSERT INTO mapping_versions (
                tenant_id, project_id, mapping_set_id, version, parent_version_id,
                source_connection_id, target_connection_id,
                source_schema_snapshot_id, target_schema_snapshot_id,
                source_schema_hash, target_schema_hash, rules_version,
                engine_version, score_version, artifact_sha256, artifact,
                created_by_membership_id
            )
            VALUES (%s, %s, %s, 1, NULL, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {VERSION_COLUMNS}
            """,
            (
                scope.tenant_id,
                project_id,
                mapping_set["id"],
                source["connection_id"],
                target["connection_id"],
                source["id"],
                target["id"],
                source["schema_hash"],
                target["schema_hash"],
                RULES_VERSION,
                ENGINE_VERSION,
                SCORE_VERSION,
                artifact_sha256,
                Jsonb(artifact),
                scope.membership_id,
            ),
        ).fetchone()
        _audit(
            db,
            scope,
            project_id,
            action="MAPPING_VERSION_CREATED",
            entity_type="MAPPING_VERSION",
            entity_id=row["id"],
            correlation_id=correlation_id,
            metadata={
                "mapping_set_id": mapping_set["id"],
                "mapping_version_id": row["id"],
                "version": 1,
                "artifact_sha256": artifact_sha256,
                "rules_version": RULES_VERSION,
                "engine_version": ENGINE_VERSION,
                "score_version": SCORE_VERSION,
                "source_schema_snapshot_id": source["id"],
                "target_schema_snapshot_id": target["id"],
                "source_schema_hash": source["schema_hash"],
                "target_schema_hash": target["schema_hash"],
                "required_coverage": artifact["coverage"]["required_coverage"],
                "review_required": artifact["coverage"]["review_required"],
            },
        )
    payload = _version_dict(db, scope, project_id, row)
    payload["mapping_set"] = _set_dict(db, scope, project_id, mapping_set)
    return payload


def create_mapping_version(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    set_id: UUID,
    *,
    expected_parent_version_id: UUID,
    dispositions: list[dict[str, Any]],
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """P04-W04: save edits as a new immutable version. Prior versions stay intact.

    The edit is bound to the exact parent version the analyst reviewed. The
    mapping set row and latest version are locked in one transaction, so a
    stale or concurrent edit gets a controlled 409 conflict and creates no
    new version.
    """
    require_project_access(
        db,
        scope,
        project_id,
        action="MAPPING_VERSION_EDIT",
        allowed_roles={"ANALYST"},
        require_active=True,
        correlation_id=correlation_id,
    )
    mapping_set = _load_set(db, scope, project_id, set_id)
    try:
        with db.transaction():
            locked_set = db.execute(
                f"""
                SELECT {SET_COLUMNS} FROM mapping_sets
                WHERE tenant_id = %s AND project_id = %s AND id = %s
                FOR UPDATE
                """,
                (scope.tenant_id, project_id, set_id),
            ).fetchone()
            if locked_set is None:
                raise ApiError(404, "MAPPING_SET_NOT_FOUND", "Mapping set was not found.")
            latest = db.execute(
                f"""
                SELECT {VERSION_COLUMNS} FROM mapping_versions
                WHERE tenant_id = %s AND project_id = %s AND mapping_set_id = %s
                ORDER BY version DESC
                LIMIT 1
                FOR UPDATE
                """,
                (scope.tenant_id, project_id, set_id),
            ).fetchone()
            if latest is None:
                raise ApiError(
                    404, "MAPPING_VERSION_NOT_FOUND", "Mapping version was not found."
                )
            if str(expected_parent_version_id) != str(latest["id"]):
                raise ApiError(
                    409,
                    "MAPPING_VERSION_CONFLICT",
                    "Mapping draft changed since it was loaded. Reload the latest version and retry.",
                )
            source = _load_schema_snapshot(
                db, scope, project_id, latest["source_schema_snapshot_id"]
            )
            artifact = latest["artifact"] or {}
            normalized = validate_dispositions(
                artifact=artifact,
                supplied=dispositions,
                source_schema=source["normalized_schema"] or {},
            )
            new_version = int(latest["version"]) + 1
            new_artifact = apply_dispositions(artifact, normalized)
            new_artifact["version"] = new_version
            new_artifact["parent_version_id"] = str(latest["id"])
            new_artifact["approval_inherited"] = False
            new_artifact_sha256 = mapping_artifact_hash(new_artifact)
            row = db.execute(
                f"""
                INSERT INTO mapping_versions (
                    tenant_id, project_id, mapping_set_id, version, parent_version_id,
                    source_connection_id, target_connection_id,
                    source_schema_snapshot_id, target_schema_snapshot_id,
                    source_schema_hash, target_schema_hash, rules_version,
                    engine_version, score_version, artifact_sha256, artifact,
                    created_by_membership_id
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING {VERSION_COLUMNS}
                """,
                (
                    scope.tenant_id,
                    project_id,
                    locked_set["id"],
                    new_version,
                    latest["id"],
                    latest["source_connection_id"],
                    latest["target_connection_id"],
                    latest["source_schema_snapshot_id"],
                    latest["target_schema_snapshot_id"],
                    latest["source_schema_hash"],
                    latest["target_schema_hash"],
                    latest["rules_version"],
                    latest["engine_version"],
                    latest["score_version"],
                    new_artifact_sha256,
                    Jsonb(new_artifact),
                    scope.membership_id,
                ),
            ).fetchone()
            _audit(
                db,
                scope,
                project_id,
                action="MAPPING_VERSION_CREATED",
                entity_type="MAPPING_VERSION",
                entity_id=row["id"],
                correlation_id=correlation_id,
                metadata={
                    "mapping_set_id": locked_set["id"],
                    "mapping_version_id": row["id"],
                    "parent_version_id": latest["id"],
                    "expected_parent_version_id": str(expected_parent_version_id),
                    "version": new_version,
                    "artifact_sha256": new_artifact_sha256,
                    "approval_inherited": False,
                    "required_coverage": new_artifact["coverage"]["required_coverage"],
                    "review_required": new_artifact["coverage"]["review_required"],
                },
            )
    except MappingValidationError as exc:
        record_audit_event(
            db,
            tenant_id=scope.tenant_id,
            project_id=project_id,
            actor_user_id=scope.user_id,
            actor_membership_id=scope.membership_id,
            action="MAPPING_VERSION_EDIT_REJECTED",
            entity_type="MAPPING_SET",
            entity_id=set_id,
            correlation_id=correlation_id,
            metadata={"reason_code": exc.code, "mapping_set_id": set_id},
        )
        raise _validation_error(exc) from exc
    except psycopg.errors.UniqueViolation as exc:
        raise ApiError(
            409,
            "MAPPING_VERSION_CONFLICT",
            "Mapping draft changed since it was loaded. Reload the latest version and retry.",
        ) from exc
    payload = _version_dict(db, scope, project_id, row)
    payload["mapping_set"] = _set_dict(db, scope, project_id, mapping_set)
    return payload


def list_mapping_sets(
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
        action="MAPPING_SET_LIST",
        correlation_id=correlation_id,
    )
    rows = db.execute(
        f"""
        SELECT {SET_COLUMNS} FROM mapping_sets
        WHERE tenant_id = %s AND project_id = %s
        ORDER BY created_at DESC, id DESC
        LIMIT 100
        """,
        (scope.tenant_id, project_id),
    ).fetchall()
    return [_set_dict(db, scope, project_id, row) for row in rows]


def get_mapping_set(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    set_id: UUID,
    *,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    require_project_access(
        db,
        scope,
        project_id,
        action="MAPPING_SET_READ",
        correlation_id=correlation_id,
    )
    return _set_dict(db, scope, project_id, _load_set(db, scope, project_id, set_id))


def get_mapping_version(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    version_id: UUID,
    *,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    require_project_access(
        db,
        scope,
        project_id,
        action="MAPPING_VERSION_READ",
        correlation_id=correlation_id,
    )
    row = db.execute(
        f"""
        SELECT {VERSION_COLUMNS} FROM mapping_versions
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, version_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "MAPPING_VERSION_NOT_FOUND", "Mapping version was not found.")
    return _version_dict(db, scope, project_id, row)


def get_mapping_coverage(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    version_id: UUID,
    *,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    version = get_mapping_version(
        db, scope, project_id, version_id, correlation_id=correlation_id
    )
    return {
        "mapping_version_id": version["id"],
        "mapping_set_id": version["mapping_set_id"],
        "version": version["version"],
        "artifact_sha256": version["artifact_sha256"],
        "rules_version": version["rules_version"],
        "engine_version": version["engine_version"],
        "score_version": version["score_version"],
        "stale": version["stale"],
        "stale_markers": version["stale_markers"],
        "coverage": version["coverage"],
    }
