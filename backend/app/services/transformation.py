"""P07 transformation run and data quality service."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from app.errors import ApiError
from app.scope.context import ScopeContext
from app.services.project_access import require_project_access
from app.transformation.engine import (
    TRANSFORMATION_ENGINE_VERSION,
    TRANSFORMATION_RULES_VERSION,
    build_transformation_artifact,
    canonical_json,
    sha256_json,
)

RUN_COLUMNS = """
    id, tenant_id, project_id, mapping_version_id, source_snapshot_id,
    source_object, target_object, engine_version, rules_version, status,
    artifact_sha256, artifact, summary, created_by_membership_id, created_at
"""

EXCEPTION_COLUMNS = """
    id, tenant_id, project_id, source_type, source_id, exception_type,
    blocking, entity, source_object, source_row_index, detail, created_at
"""


def _iso(value: Any) -> Any:
    return value.isoformat() if hasattr(value, "isoformat") else value


def _audit(db, scope, project_id, **kwargs):
    from app.repositories.audit import insert_audit_event

    insert_audit_event(
        db,
        tenant_id=scope.tenant_id,
        project_id=project_id,
        actor_user_id=scope.user_id,
        actor_membership_id=scope.membership_id,
        **kwargs,
    )


def _load_mapping_version(db, scope, project_id, mapping_version_id):
    row = db.execute(
        """
        SELECT id, tenant_id, project_id, source_connection_id,
               source_schema_snapshot_id, target_schema_snapshot_id,
               artifact_sha256, artifact
        FROM mapping_versions
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, mapping_version_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "MAPPING_VERSION_NOT_FOUND", "Mapping version was not found.")
    return row


def _load_snapshot(db, scope, project_id, snapshot_id):
    row = db.execute(
        """
        SELECT id, tenant_id, project_id, connection_id, direction
        FROM connector_snapshots
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, snapshot_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "SNAPSHOT_NOT_FOUND", "Snapshot was not found.")
    return row


def _load_schema(db, scope, project_id, schema_snapshot_id):
    row = db.execute(
        """
        SELECT normalized_schema FROM schema_snapshots
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, schema_snapshot_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "SCHEMA_SNAPSHOT_NOT_FOUND", "Schema snapshot was not found.")
    return row["normalized_schema"] or {}


def _load_source_rows(db, scope, project_id, snapshot_id, source_object):
    if source_object:
        rows = db.execute(
            """
            SELECT row_index, row_data FROM snapshot_rows
            WHERE tenant_id = %s AND project_id = %s AND snapshot_id = %s
              AND object_name = %s
            ORDER BY row_index
            """,
            (scope.tenant_id, project_id, snapshot_id, source_object),
        ).fetchall()
        return {source_object: [(int(r["row_index"]), r["row_data"] or {}) for r in rows]}
    rows = db.execute(
        """
        SELECT object_name, row_index, row_data FROM snapshot_rows
        WHERE tenant_id = %s AND project_id = %s AND snapshot_id = %s
        ORDER BY object_name, row_index
        """,
        (scope.tenant_id, project_id, snapshot_id),
    ).fetchall()
    grouped = {}
    for r in rows:
        grouped.setdefault(r["object_name"], []).append((int(r["row_index"]), r["row_data"] or {}))
    return grouped


def create_transformation_run(
    db,
    scope: ScopeContext,
    project_id: UUID,
    *,
    mapping_version_id: UUID,
    source_snapshot_id: UUID,
    source_object: str | None = None,
    target_object: str | None = None,
    transform_parameters: dict[str, Any] | None = None,
    enum_lookups: dict[str, Any] | None = None,
    excluded_rows: list[dict[str, Any]] | None = None,
    relationship_plan: dict[str, Any] | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    require_project_access(
        db,
        scope,
        project_id,
        action="TRANSFORMATION_RUN_CREATE",
        allowed_roles={"ANALYST"},
        require_active=True,
        correlation_id=correlation_id,
    )
    version = _load_mapping_version(db, scope, project_id, mapping_version_id)
    snapshot = _load_snapshot(db, scope, project_id, source_snapshot_id)
    if snapshot["direction"] != "SOURCE":
        raise ApiError(422, "TRANSFORMATION_SOURCE_DIRECTION_INVALID", "Source snapshot must have SOURCE direction.")
    if str(snapshot["connection_id"]) != str(version["source_connection_id"]):
        raise ApiError(422, "TRANSFORMATION_SOURCE_CONNECTION_MISMATCH", "Source snapshot and mapping version must share a source connection.")
    target_schema = _load_schema(db, scope, project_id, version["target_schema_snapshot_id"])
    source_rows = _load_source_rows(db, scope, project_id, source_snapshot_id, source_object)

    artifact = build_transformation_artifact(
        tenant_id=str(scope.tenant_id),
        project_id=str(project_id),
        mapping_version_id=str(version["id"]),
        mapping_artifact_sha256=version["artifact_sha256"],
        source_schema_snapshot_id=str(version["source_schema_snapshot_id"]),
        target_schema_snapshot_id=str(version["target_schema_snapshot_id"]),
        source_rows=source_rows,
        mapping_artifact=version["artifact"] or {},
        target_schema=target_schema,
        transform_parameters=transform_parameters or {},
        enum_lookups=enum_lookups or {},
        excluded_rows=excluded_rows or [],
        relationship_plan=relationship_plan,
    )

    with db.transaction():
        row = db.execute(
            f"""
            INSERT INTO transformation_runs (
                tenant_id, project_id, mapping_version_id, source_snapshot_id,
                source_object, target_object, engine_version, rules_version, status,
                artifact_sha256, artifact, summary, created_by_membership_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {RUN_COLUMNS}
            """,
            (
                scope.tenant_id,
                project_id,
                version["id"],
                source_snapshot_id,
                source_object,
                target_object,
                TRANSFORMATION_ENGINE_VERSION,
                TRANSFORMATION_RULES_VERSION,
                artifact["status"],
                artifact["artifact_sha256"],
                Jsonb(artifact),
                Jsonb(artifact["summary"]),
                scope.membership_id,
            ),
        ).fetchone()
        # insert exceptions for held/rejected/excluded rows
        for r in artifact.get("rows", []):
            if r.get("disposition") in ("HELD", "REJECTED", "EXCLUDED"):
                db.execute(
                    """
                    INSERT INTO transformation_exceptions (
                        tenant_id, project_id, source_type, source_id, exception_type,
                        blocking, entity, source_object, source_row_index, detail
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        scope.tenant_id,
                        project_id,
                        "TRANSFORMATION_RUN",
                        row["id"],
                        r["disposition"],
                        True,
                        r.get("target_object"),
                        r.get("source_object"),
                        r.get("source_row_index"),
                        Jsonb(
                            {
                                "reason_codes": r.get("reason_codes"),
                                "validation_errors": r.get("validation_errors"),
                                "destination_row": r.get("destination_row"),
                                "row_hash": r.get("row_hash"),
                            }
                        ),
                    ),
                )
        _audit(
            db,
            scope,
            project_id,
            action="TRANSFORMATION_RUN_CREATED",
            entity_type="TRANSFORMATION_RUN",
            entity_id=row["id"],
            correlation_id=correlation_id,
            metadata={
                "transformation_run_id": row["id"],
                "mapping_version_id": version["id"],
                "artifact_sha256": artifact["artifact_sha256"],
                "summary": artifact["summary"],
            },
        )
    return _run_dict(row)


def _run_dict(row):
    return {
        "id": str(row["id"]),
        "tenant_id": str(row["tenant_id"]),
        "project_id": str(row["project_id"]),
        "mapping_version_id": str(row["mapping_version_id"]),
        "source_snapshot_id": str(row["source_snapshot_id"]),
        "source_object": row["source_object"],
        "target_object": row["target_object"],
        "engine_version": row["engine_version"],
        "rules_version": row["rules_version"],
        "status": row["status"],
        "artifact_sha256": row["artifact_sha256"],
        "summary": row["summary"],
        "created_by_membership_id": str(row["created_by_membership_id"]),
        "created_at": _iso(row["created_at"]),
        "artifact": row["artifact"],
    }


def list_transformation_runs(db, scope, project_id, *, correlation_id=None):
    require_project_access(db, scope, project_id, action="TRANSFORMATION_RUN_LIST", correlation_id=correlation_id)
    rows = db.execute(
        f"SELECT {RUN_COLUMNS} FROM transformation_runs WHERE tenant_id = %s AND project_id = %s ORDER BY created_at DESC, id DESC LIMIT 100",
        (scope.tenant_id, project_id),
    ).fetchall()
    return [_run_dict(r) for r in rows]


def get_transformation_run(db, scope, project_id, run_id, *, correlation_id=None):
    require_project_access(db, scope, project_id, action="TRANSFORMATION_RUN_READ", correlation_id=correlation_id)
    row = db.execute(
        f"SELECT {RUN_COLUMNS} FROM transformation_runs WHERE tenant_id = %s AND project_id = %s AND id = %s",
        (scope.tenant_id, project_id, run_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "TRANSFORMATION_RUN_NOT_FOUND", "Transformation run was not found.")
    return _run_dict(row)


def list_transformation_exceptions(db, scope, project_id, *, run_id=None, correlation_id=None):
    require_project_access(db, scope, project_id, action="TRANSFORMATION_EXCEPTION_LIST", correlation_id=correlation_id)
    conditions = ["tenant_id = %s", "project_id = %s"]
    params = [scope.tenant_id, project_id]
    if run_id is not None:
        conditions.append("source_id = %s")
        params.append(run_id)
    rows = db.execute(
        f"SELECT {EXCEPTION_COLUMNS} FROM transformation_exceptions WHERE {' AND '.join(conditions)} ORDER BY created_at DESC, id DESC LIMIT 500",
        params,
    ).fetchall()
    return [
        {
            "id": str(r["id"]),
            "tenant_id": str(r["tenant_id"]),
            "project_id": str(r["project_id"]),
            "source_type": r["source_type"],
            "source_id": str(r["source_id"]),
            "exception_type": r["exception_type"],
            "blocking": bool(r["blocking"]),
            "entity": r["entity"],
            "source_object": r["source_object"],
            "source_row_index": r["source_row_index"],
            "detail": r["detail"],
            "created_at": _iso(r["created_at"]),
        }
        for r in rows
    ]
