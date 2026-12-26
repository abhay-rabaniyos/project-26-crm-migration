"""P03 schema discovery, deterministic profiling, drift and masking service."""

from __future__ import annotations

import math
import os
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from app.connectors.base import sha256_hex
from app.connectors.registry import build_adapter, validate_options
from app.connectors.safety import ConnectorError, load_limits, sanitize_error_message
from app.discovery.masking import can_unmask, classify_columns, mask_rows
from app.discovery.profiling import (
    ALGORITHM_VERSION,
    DEFAULT_EXACT_ROW_LIMIT,
    DEFAULT_SAMPLE_ROWS,
    build_profile,
    profile_result_hash,
)
from app.discovery.schema import (
    REGISTRY_VERSION,
    diff_schemas,
    normalize_discovered_schema,
    normalized_schema_hash,
)
from app.errors import ApiError
from app.repositories.audit import insert_audit_event, record_audit_event, redact_text
from app.scope.context import ScopeContext
from app.services.project_access import require_project_access

SCHEMA_SNAPSHOT_COLUMNS = """
    id, tenant_id, project_id, connection_id, snapshot_id, connector_type,
    direction, registry_version, schema_hash, normalized_schema,
    source_identity, created_by_membership_id, created_at
"""

PROFILE_COLUMNS = """
    id, tenant_id, project_id, snapshot_id, schema_snapshot_id, object_name,
    algorithm_version, profile_mode, row_count, evaluated_rows, sample_size,
    result_hash, profile, created_by_membership_id, created_at
"""

DIFF_COLUMNS = """
    id, tenant_id, project_id, base_schema_snapshot_id, target_schema_snapshot_id,
    base_schema_hash, target_schema_hash, material_drift, diff,
    created_by_membership_id, created_at
"""

MARKER_COLUMNS = """
    id, tenant_id, project_id, schema_diff_id, artifact_type, artifact_id,
    stale_reason, detail, created_at
"""


def _iso(value: Any) -> Any:
    return value.isoformat() if hasattr(value, "isoformat") else value


def _schema_snapshot_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "tenant_id": str(row["tenant_id"]),
        "project_id": str(row["project_id"]),
        "connection_id": str(row["connection_id"]),
        "snapshot_id": str(row["snapshot_id"]) if row["snapshot_id"] else None,
        "connector_type": row["connector_type"],
        "direction": row["direction"],
        "registry_version": row["registry_version"],
        "schema_hash": row["schema_hash"],
        "normalized_schema": row["normalized_schema"],
        "source_identity": row["source_identity"],
        "created_by_membership_id": str(row["created_by_membership_id"]),
        "created_at": _iso(row["created_at"]),
    }


def _profile_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "tenant_id": str(row["tenant_id"]),
        "project_id": str(row["project_id"]),
        "snapshot_id": str(row["snapshot_id"]),
        "schema_snapshot_id": (
            str(row["schema_snapshot_id"]) if row["schema_snapshot_id"] else None
        ),
        "object_name": row["object_name"],
        "algorithm_version": row["algorithm_version"],
        "profile_mode": row["profile_mode"],
        "row_count": row["row_count"],
        "evaluated_rows": row["evaluated_rows"],
        "sample_size": row["sample_size"],
        "result_hash": row["result_hash"],
        "result": row["profile"],
        "profile": row["profile"],
        "created_by_membership_id": str(row["created_by_membership_id"]),
        "created_at": _iso(row["created_at"]),
    }


def _diff_dict(row: dict[str, Any], markers: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "tenant_id": str(row["tenant_id"]),
        "project_id": str(row["project_id"]),
        "base_schema_snapshot_id": str(row["base_schema_snapshot_id"]),
        "target_schema_snapshot_id": str(row["target_schema_snapshot_id"]),
        "base_schema_hash": row["base_schema_hash"],
        "target_schema_hash": row["target_schema_hash"],
        "material_drift": bool(row["material_drift"]),
        "material_drift_label": (
            "MATERIAL_DRIFT" if row["material_drift"] else "NO_MATERIAL_DRIFT"
        ),
        "diff": row["diff"],
        "stale_markers": markers or [],
        "created_by_membership_id": str(row["created_by_membership_id"]),
        "created_at": _iso(row["created_at"]),
    }


def _marker_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "tenant_id": str(row["tenant_id"]),
        "project_id": str(row["project_id"]),
        "schema_diff_id": str(row["schema_diff_id"]),
        "artifact_type": row["artifact_type"],
        "artifact_id": str(row["artifact_id"]),
        "stale_reason": row["stale_reason"],
        "detail": row["detail"],
        "created_at": _iso(row["created_at"]),
    }


def _load_connection(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    connection_id: UUID,
) -> dict[str, Any]:
    row = db.execute(
        """
        SELECT id, tenant_id, project_id, name, connector_type, direction,
               config, secret_ref, status, created_by_membership_id,
               created_at, updated_at
        FROM connector_connections
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, connection_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "CONNECTION_NOT_FOUND", "Connection was not found.")
    return row


def _load_snapshot(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    snapshot_id: UUID,
) -> dict[str, Any]:
    row = db.execute(
        """
        SELECT id, tenant_id, project_id, connection_id, version, connector_type,
               direction, source_identity, selected_objects, captured_at,
               manifest, schema_hash, content_hash, manifest_sha256, row_count,
               created_by_membership_id, created_at
        FROM connector_snapshots
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, snapshot_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "SNAPSHOT_NOT_FOUND", "Snapshot was not found.")
    return row


def _load_schema_snapshot(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    schema_snapshot_id: UUID,
) -> dict[str, Any]:
    row = db.execute(
        f"""
        SELECT {SCHEMA_SNAPSHOT_COLUMNS}
        FROM schema_snapshots
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, schema_snapshot_id),
    ).fetchone()
    if row is None:
        raise ApiError(
            404, "SCHEMA_SNAPSHOT_NOT_FOUND", "Schema snapshot was not found."
        )
    return row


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


def _record_audit(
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
    record_audit_event(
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


def _get_or_create_schema_snapshot(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    connection_id: UUID,
    snapshot_id: UUID | None,
    connector_type: str,
    direction: str,
    source_identity: dict[str, Any],
    normalized_schema: dict[str, Any],
    schema_hash: str,
) -> dict[str, Any]:
    existing = db.execute(
        f"""
        SELECT {SCHEMA_SNAPSHOT_COLUMNS}
        FROM schema_snapshots
        WHERE tenant_id = %s AND project_id = %s AND connection_id = %s
          AND snapshot_id IS NOT DISTINCT FROM %s
          AND schema_hash = %s
          AND registry_version = %s
        ORDER BY created_at, id
        LIMIT 1
        """,
        (
            scope.tenant_id,
            project_id,
            connection_id,
            snapshot_id,
            schema_hash,
            REGISTRY_VERSION,
        ),
    ).fetchone()
    if existing is not None:
        return existing
    row = db.execute(
        f"""
        INSERT INTO schema_snapshots (
            tenant_id, project_id, connection_id, snapshot_id, connector_type,
            direction, registry_version, schema_hash, normalized_schema,
            source_identity, created_by_membership_id
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING {SCHEMA_SNAPSHOT_COLUMNS}
        """,
        (
            scope.tenant_id,
            project_id,
            connection_id,
            snapshot_id,
            connector_type,
            direction,
            REGISTRY_VERSION,
            schema_hash,
            Jsonb(normalized_schema),
            Jsonb(source_identity),
            scope.membership_id,
        ),
    ).fetchone()
    return row


def normalize_connection_schema(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    connection_id: UUID,
    *,
    options: dict[str, Any] | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """P03-W01: discover and normalize a connection schema (source or destination)."""
    require_project_access(
        db,
        scope,
        project_id,
        action="SCHEMA_DISCOVER",
        allowed_roles={"ANALYST"},
        require_active=True,
        correlation_id=correlation_id,
    )
    connection = _load_connection(db, scope, project_id, connection_id)
    if connection["status"] != "ACTIVE":
        raise ApiError(409, "CONNECTION_DISABLED", "The connection is disabled.")
    try:
        validated = validate_options(
            connection["connector_type"],
            connection["direction"],
            "discover",
            options or {},
        )
        adapter = build_adapter(
            connection["connector_type"],
            connection["config"],
            connection["secret_ref"],
        )
        try:
            discovered = adapter.discover(validated.get("objects"))
        finally:
            adapter.close()
    except ConnectorError as exc:
        raise ApiError(exc.status_code, exc.code, sanitize_error_message(exc.message)) from exc

    normalized = normalize_discovered_schema(
        discovered,
        connector_type=connection["connector_type"],
        direction=connection["direction"],
    )
    schema_hash = normalized_schema_hash(normalized)
    row = _get_or_create_schema_snapshot(
        db,
        scope,
        project_id,
        connection_id=connection_id,
        snapshot_id=None,
        connector_type=connection["connector_type"],
        direction=connection["direction"],
        source_identity=discovered.get("source_identity") or {},
        normalized_schema=normalized,
        schema_hash=schema_hash,
    )
    _audit(
        db,
        scope,
        project_id,
        action="SCHEMA_NORMALIZED",
        entity_type="SCHEMA_SNAPSHOT",
        entity_id=row["id"],
        correlation_id=correlation_id,
        metadata={
            "schema_snapshot_id": row["id"],
            "connection_id": connection_id,
            "connector_type": connection["connector_type"],
            "direction": connection["direction"],
            "schema_hash": schema_hash,
            "object_count": len(normalized.get("objects") or []),
            "unknown_constraint_count": len(normalized.get("unknown_constraints") or []),
            "unsupported_type_count": len(normalized.get("unsupported_types") or []),
            "snapshot_linked": False,
        },
    )
    return _schema_snapshot_dict(row)


def normalize_snapshot_schema(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    snapshot_id: UUID,
    *,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """P03-W01: normalize a snapshot's schema and link it to the snapshot evidence."""
    require_project_access(
        db,
        scope,
        project_id,
        action="SCHEMA_NORMALIZE",
        allowed_roles={"ANALYST"},
        require_active=True,
        correlation_id=correlation_id,
    )
    snapshot = _load_snapshot(db, scope, project_id, snapshot_id)
    manifest = snapshot["manifest"] or {}
    discovered = {
        "connector_type": snapshot["connector_type"],
        "source_identity": snapshot["source_identity"] or manifest.get("source_identity") or {},
        "objects": manifest.get("objects") or [],
        "schema_hash": snapshot["schema_hash"],
    }
    normalized = normalize_discovered_schema(
        discovered,
        connector_type=snapshot["connector_type"],
        direction=snapshot["direction"],
    )
    schema_hash = normalized_schema_hash(normalized)
    row = _get_or_create_schema_snapshot(
        db,
        scope,
        project_id,
        connection_id=snapshot["connection_id"],
        snapshot_id=snapshot_id,
        connector_type=snapshot["connector_type"],
        direction=snapshot["direction"],
        source_identity=snapshot["source_identity"] or {},
        normalized_schema=normalized,
        schema_hash=schema_hash,
    )
    _audit(
        db,
        scope,
        project_id,
        action="SCHEMA_NORMALIZED",
        entity_type="SCHEMA_SNAPSHOT",
        entity_id=row["id"],
        correlation_id=correlation_id,
        metadata={
            "schema_snapshot_id": row["id"],
            "snapshot_id": snapshot_id,
            "connection_id": snapshot["connection_id"],
            "connector_type": snapshot["connector_type"],
            "direction": snapshot["direction"],
            "schema_hash": schema_hash,
            "object_count": len(normalized.get("objects") or []),
            "unknown_constraint_count": len(normalized.get("unknown_constraints") or []),
            "unsupported_type_count": len(normalized.get("unsupported_types") or []),
            "snapshot_linked": True,
            "snapshot_version": snapshot["version"],
        },
    )
    return _schema_snapshot_dict(row)


def list_schema_snapshots(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    connection_id: UUID | None = None,
    snapshot_id: UUID | None = None,
    correlation_id: str | None = None,
) -> list[dict[str, Any]]:
    require_project_access(
        db,
        scope,
        project_id,
        action="SCHEMA_SNAPSHOT_LIST",
        correlation_id=correlation_id,
    )
    conditions = ["tenant_id = %s", "project_id = %s"]
    params: list[Any] = [scope.tenant_id, project_id]
    if connection_id is not None:
        conditions.append("connection_id = %s")
        params.append(connection_id)
    if snapshot_id is not None:
        conditions.append("snapshot_id = %s")
        params.append(snapshot_id)
    rows = db.execute(
        f"""
        SELECT {SCHEMA_SNAPSHOT_COLUMNS}
        FROM schema_snapshots
        WHERE {' AND '.join(conditions)}
        ORDER BY created_at DESC, id DESC
        LIMIT 200
        """,
        params,
    ).fetchall()
    return [_schema_snapshot_dict(row) for row in rows]


def get_schema_snapshot(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    schema_snapshot_id: UUID,
    *,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    require_project_access(
        db,
        scope,
        project_id,
        action="SCHEMA_SNAPSHOT_READ",
        correlation_id=correlation_id,
    )
    return _schema_snapshot_dict(
        _load_schema_snapshot(db, scope, project_id, schema_snapshot_id)
    )


def _env_int(name: str, default: int, minimum: int = 1, maximum: int = 1_000_000) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        return max(minimum, min(maximum, int(raw)))
    except ValueError:
        return default


def _profile_options(options: dict[str, Any] | None) -> dict[str, Any]:
    payload = options or {}
    if not isinstance(payload, dict):
        raise ApiError(422, "PROFILE_OPTIONS_INVALID", "Profile options must be an object.")
    unknown = sorted(set(payload) - {"sample_rows"})
    if unknown:
        raise ApiError(
            422,
            "PROFILE_OPTIONS_INVALID",
            "Unsupported profile options were supplied.",
        )
    sample_rows = payload.get("sample_rows")
    if sample_rows is not None:
        if isinstance(sample_rows, bool) or not isinstance(sample_rows, int) or sample_rows < 1:
            raise ApiError(
                422,
                "PROFILE_OPTIONS_INVALID",
                "sample_rows must be a positive integer.",
            )
    return {"sample_rows": sample_rows}


def _fetch_snapshot_rows(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    snapshot_id: UUID,
    object_name: str,
    *,
    sample_rows: int | None,
    total_rows: int,
) -> tuple[list[dict[str, Any]], str, dict[str, Any] | None]:
    """Return evaluated rows, effective mode and sampling metadata."""
    exact_limit = _env_int("P03_EXACT_ROW_LIMIT", DEFAULT_EXACT_ROW_LIMIT, 1, 1_000_000)
    default_sample = _env_int("P03_SAMPLE_ROWS", DEFAULT_SAMPLE_ROWS, 1, 1_000_000)
    effective_sample = sample_rows if sample_rows is not None else default_sample
    should_sample = (
        (sample_rows is not None and sample_rows < total_rows)
        or (sample_rows is None and total_rows > exact_limit)
    )
    if not should_sample:
        rows = db.execute(
            """
            SELECT row_data FROM snapshot_rows
            WHERE tenant_id = %s AND project_id = %s AND snapshot_id = %s
              AND object_name = %s
            ORDER BY row_index
            """,
            (scope.tenant_id, project_id, snapshot_id, object_name),
        ).fetchall()
        return [row["row_data"] for row in rows], "EXACT", None

    bounded_sample = max(1, min(effective_sample, total_rows))
    step = max(1, math.ceil(total_rows / bounded_sample))
    rows = db.execute(
        """
        SELECT row_data FROM snapshot_rows
        WHERE tenant_id = %s AND project_id = %s AND snapshot_id = %s
          AND object_name = %s
          AND ((row_index - 1) %% %s) = 0
        ORDER BY row_index
        LIMIT %s
        """,
        (scope.tenant_id, project_id, snapshot_id, object_name, step, bounded_sample),
    ).fetchall()
    sampling = {
        "requested": sample_rows is not None,
        "method": "deterministic_systematic",
        "total_rows": total_rows,
        "sample_size": len(rows),
        "step": step,
        "exact_limit": exact_limit,
        "note": "Deterministic sample; estimates are not exhaustive validation.",
    }
    return [row["row_data"] for row in rows], "SAMPLED", sampling


def profile_snapshot(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    snapshot_id: UUID,
    *,
    object_name: str | None = None,
    options: dict[str, Any] | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """P03-W02: compute and persist a deterministic typed profile."""
    require_project_access(
        db,
        scope,
        project_id,
        action="PROFILE_COMPUTE",
        allowed_roles={"ANALYST"},
        require_active=True,
        correlation_id=correlation_id,
    )
    validated = _profile_options(options)
    snapshot = _load_snapshot(db, scope, project_id, snapshot_id)
    manifest = snapshot["manifest"] or {}
    selected_objects = list(snapshot["selected_objects"] or [])
    target_object = object_name or (selected_objects[0] if selected_objects else None)
    if not target_object:
        raise ApiError(404, "SNAPSHOT_OBJECT_NOT_FOUND", "Snapshot object was not found.")

    manifest_object = next(
        (
            item
            for item in manifest.get("objects") or []
            if item.get("name") == target_object
        ),
        None,
    )
    if manifest_object is None:
        raise ApiError(404, "SNAPSHOT_OBJECT_NOT_FOUND", "Snapshot object was not found.")

    schema_snapshot = normalize_snapshot_schema(
        db,
        scope,
        project_id,
        snapshot_id,
        correlation_id=correlation_id,
    )
    normalized_objects = (schema_snapshot.get("normalized_schema") or {}).get("objects") or []
    normalized_object = next(
        (item for item in normalized_objects if item.get("name") == target_object),
        None,
    )
    if normalized_object is None:
        raise ApiError(
            404, "SCHEMA_OBJECT_NOT_FOUND", "The normalized schema has no such object."
        )
    normalized_columns = list(normalized_object.get("columns") or [])

    stored_count = db.execute(
        """
        SELECT count(*) AS total FROM snapshot_rows
        WHERE tenant_id = %s AND project_id = %s AND snapshot_id = %s
          AND object_name = %s
        """,
        (scope.tenant_id, project_id, snapshot_id, target_object),
    ).fetchone()["total"]
    manifest_row_count = int(manifest_object.get("row_count") or 0)

    if stored_count == 0:
        # Legacy snapshot without retained complete rows: use the bounded
        # preview, explicitly labelled as a sample and never exhaustive.
        preview_rows = list(manifest_object.get("preview") or [])
        total_rows = max(manifest_row_count, len(preview_rows))
        mode = "SAMPLED"
        sampling = {
            "requested": False,
            "method": "manifest_preview_only",
            "total_rows": total_rows,
            "sample_size": len(preview_rows),
            "note": "Complete dataset rows are unavailable; manifest preview used as a labelled sample.",
            "dataset_source": "MANIFEST_PREVIEW",
        }
        evaluated_rows = preview_rows
    else:
        if manifest_row_count and stored_count != manifest_row_count:
            raise ApiError(
                409,
                "SNAPSHOT_DATASET_MISMATCH",
                "Retained snapshot rows do not match the immutable manifest row count.",
            )
        total_rows = int(stored_count)
        evaluated_rows, mode, sampling = _fetch_snapshot_rows(
            db,
            scope,
            project_id,
            snapshot_id,
            target_object,
            sample_rows=validated["sample_rows"],
            total_rows=total_rows,
        )

    profile = build_profile(
        snapshot_id=str(snapshot["id"]),
        schema_hash=schema_snapshot["schema_hash"],
        object_name=target_object,
        normalized_columns=normalized_columns,
        rows=evaluated_rows,
        total_rows=total_rows,
        profile_mode=mode,
        sampling=sampling,
    )
    result_hash = profile_result_hash(profile)

    inserted = db.execute(
        f"""
        INSERT INTO profile_results (
            tenant_id, project_id, snapshot_id, schema_snapshot_id, object_name,
            algorithm_version, profile_mode, row_count, evaluated_rows,
            sample_size, result_hash, profile, created_by_membership_id
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (
            tenant_id, project_id, snapshot_id, object_name,
            algorithm_version, profile_mode, result_hash
        ) DO NOTHING
        RETURNING {PROFILE_COLUMNS}
        """,
        (
            scope.tenant_id,
            project_id,
            snapshot_id,
            UUID(schema_snapshot["id"]),
            target_object,
            ALGORITHM_VERSION,
            mode,
            total_rows,
            len(evaluated_rows),
            len(evaluated_rows) if mode == "SAMPLED" else None,
            result_hash,
            Jsonb(profile),
            scope.membership_id,
        ),
    ).fetchone()
    replayed = inserted is None
    if inserted is None:
        inserted = db.execute(
            f"""
            SELECT {PROFILE_COLUMNS}
            FROM profile_results
            WHERE tenant_id = %s AND project_id = %s AND snapshot_id = %s
              AND object_name = %s AND algorithm_version = %s
              AND profile_mode = %s AND result_hash = %s
            """,
            (
                scope.tenant_id,
                project_id,
                snapshot_id,
                target_object,
                ALGORITHM_VERSION,
                mode,
                result_hash,
            ),
        ).fetchone()

    _audit(
        db,
        scope,
        project_id,
        action="PROFILE_COMPLETED",
        entity_type="PROFILE_RESULT",
        entity_id=inserted["id"],
        correlation_id=correlation_id,
        metadata={
            "profile_id": inserted["id"],
            "snapshot_id": snapshot_id,
            "snapshot_version": snapshot["version"],
            "schema_snapshot_id": schema_snapshot["id"],
            "schema_hash": schema_snapshot["schema_hash"],
            "object_name": target_object,
            "algorithm_version": ALGORITHM_VERSION,
            "profile_mode": mode,
            "row_count": total_rows,
            "evaluated_rows": len(evaluated_rows),
            "result_hash": result_hash,
            "inferred_key_count": len(profile.get("inferred_keys") or []),
            "replayed": replayed,
        },
    )
    return _profile_dict(inserted)


def list_profiles(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    snapshot_id: UUID | None = None,
    correlation_id: str | None = None,
) -> list[dict[str, Any]]:
    require_project_access(
        db,
        scope,
        project_id,
        action="PROFILE_LIST",
        correlation_id=correlation_id,
    )
    if snapshot_id is None:
        rows = db.execute(
            f"""
            SELECT {PROFILE_COLUMNS} FROM profile_results
            WHERE tenant_id = %s AND project_id = %s
            ORDER BY created_at DESC, id DESC
            LIMIT 200
            """,
            (scope.tenant_id, project_id),
        ).fetchall()
    else:
        rows = db.execute(
            f"""
            SELECT {PROFILE_COLUMNS} FROM profile_results
            WHERE tenant_id = %s AND project_id = %s AND snapshot_id = %s
            ORDER BY created_at DESC, id DESC
            LIMIT 200
            """,
            (scope.tenant_id, project_id, snapshot_id),
        ).fetchall()
    return [_profile_dict(row) for row in rows]


def get_profile(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    profile_id: UUID,
    *,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    require_project_access(
        db,
        scope,
        project_id,
        action="PROFILE_READ",
        correlation_id=correlation_id,
    )
    row = db.execute(
        f"""
        SELECT {PROFILE_COLUMNS} FROM profile_results
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, profile_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "PROFILE_NOT_FOUND", "Profile result was not found.")
    return _profile_dict(row)


def _stale_markers_for_diff(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    schema_diff_id: UUID,
) -> list[dict[str, Any]]:
    rows = db.execute(
        f"""
        SELECT {MARKER_COLUMNS} FROM drift_stale_markers
        WHERE tenant_id = %s AND project_id = %s AND schema_diff_id = %s
        ORDER BY created_at, id
        """,
        (scope.tenant_id, project_id, schema_diff_id),
    ).fetchall()
    return [_marker_dict(row) for row in rows]


def compare_schema_versions(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    base_schema_snapshot_id: UUID,
    target_schema_snapshot_id: UUID,
    *,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """P03-W03: compare schema versions, persist diff and stale markers."""
    require_project_access(
        db,
        scope,
        project_id,
        action="SCHEMA_DIFF_CREATE",
        allowed_roles={"ANALYST"},
        require_active=True,
        correlation_id=correlation_id,
    )
    if base_schema_snapshot_id == target_schema_snapshot_id:
        raise ApiError(
            422,
            "SCHEMA_DIFF_INVALID",
            "Base and target schema snapshots must be different versions.",
        )
    base = _load_schema_snapshot(db, scope, project_id, base_schema_snapshot_id)
    target = _load_schema_snapshot(db, scope, project_id, target_schema_snapshot_id)
    diff = diff_schemas(
        base["normalized_schema"] or {},
        target["normalized_schema"] or {},
        base_hash=base["schema_hash"],
        target_hash=target["schema_hash"],
    )
    row = db.execute(
        f"""
        INSERT INTO schema_diffs (
            tenant_id, project_id, base_schema_snapshot_id, target_schema_snapshot_id,
            base_schema_hash, target_schema_hash, material_drift, diff,
            created_by_membership_id
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING {DIFF_COLUMNS}
        """,
        (
            scope.tenant_id,
            project_id,
            base_schema_snapshot_id,
            target_schema_snapshot_id,
            base["schema_hash"],
            target["schema_hash"],
            bool(diff["material_drift"]),
            Jsonb(diff),
            scope.membership_id,
        ),
    ).fetchone()

    if diff["material_drift"]:
        marker_detail = {
            "base_schema_hash": base["schema_hash"],
            "target_schema_hash": target["schema_hash"],
            "drift_categories": diff["drift_categories"],
            "summary": diff["summary"],
        }

        def add_marker(artifact_type: str, artifact_id: Any) -> None:
            db.execute(
                """
                INSERT INTO drift_stale_markers (
                    tenant_id, project_id, schema_diff_id, artifact_type,
                    artifact_id, stale_reason, detail
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (
                    tenant_id, project_id, schema_diff_id, artifact_type, artifact_id
                ) DO NOTHING
                """,
                (
                    scope.tenant_id,
                    project_id,
                    row["id"],
                    artifact_type,
                    artifact_id,
                    "SCHEMA_DRIFT_MATERIAL",
                    Jsonb(marker_detail),
                ),
            )

        add_marker("SCHEMA_SNAPSHOT", base_schema_snapshot_id)
        if base["snapshot_id"] is not None:
            profiles = db.execute(
                """
                SELECT id FROM profile_results
                WHERE tenant_id = %s AND project_id = %s AND snapshot_id = %s
                """,
                (scope.tenant_id, project_id, base["snapshot_id"]),
            ).fetchall()
            for profile in profiles:
                add_marker("PROFILE_RESULT", profile["id"])
        drafts = db.execute(
            """
            SELECT id FROM mapping_drafts
            WHERE tenant_id = %s AND project_id = %s
            """,
            (scope.tenant_id, project_id),
        ).fetchall()
        for draft in drafts:
            add_marker("MAPPING_DRAFT", draft["id"])

    _audit(
        db,
        scope,
        project_id,
        action="SCHEMA_DRIFT_DETECTED",
        entity_type="SCHEMA_DIFF",
        entity_id=row["id"],
        correlation_id=correlation_id,
        metadata={
            "schema_diff_id": row["id"],
            "base_schema_snapshot_id": base_schema_snapshot_id,
            "target_schema_snapshot_id": target_schema_snapshot_id,
            "base_schema_hash": base["schema_hash"],
            "target_schema_hash": target["schema_hash"],
            "material_drift": bool(diff["material_drift"]),
            "drift_categories": diff["drift_categories"],
            "summary": diff["summary"],
        },
    )
    markers = _stale_markers_for_diff(db, scope, project_id, row["id"])
    return _diff_dict(row, markers)


def list_schema_diffs(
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
        action="SCHEMA_DIFF_LIST",
        correlation_id=correlation_id,
    )
    rows = db.execute(
        f"""
        SELECT {DIFF_COLUMNS} FROM schema_diffs
        WHERE tenant_id = %s AND project_id = %s
        ORDER BY created_at DESC, id DESC
        LIMIT 200
        """,
        (scope.tenant_id, project_id),
    ).fetchall()
    return [
        _diff_dict(row, _stale_markers_for_diff(db, scope, project_id, row["id"]))
        for row in rows
    ]


def get_schema_diff(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    diff_id: UUID,
    *,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    require_project_access(
        db,
        scope,
        project_id,
        action="SCHEMA_DIFF_READ",
        correlation_id=correlation_id,
    )
    row = db.execute(
        f"""
        SELECT {DIFF_COLUMNS} FROM schema_diffs
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, diff_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "SCHEMA_DIFF_NOT_FOUND", "Schema diff was not found.")
    return _diff_dict(row, _stale_markers_for_diff(db, scope, project_id, row["id"]))


def list_stale_markers(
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
        action="STALE_MARKER_LIST",
        correlation_id=correlation_id,
    )
    rows = db.execute(
        f"""
        SELECT {MARKER_COLUMNS} FROM drift_stale_markers
        WHERE tenant_id = %s AND project_id = %s
        ORDER BY created_at DESC, id DESC
        LIMIT 500
        """,
        (scope.tenant_id, project_id),
    ).fetchall()
    return [_marker_dict(row) for row in rows]


def read_masked_preview(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    snapshot_id: UUID,
    *,
    object_name: str | None = None,
    cursor: int = 0,
    limit: int = 10,
    unmask: bool = False,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """P03-W04: masked preview by default; explicit unmask is role-controlled."""
    access = require_project_access(
        db,
        scope,
        project_id,
        action="DISCOVERY_PREVIEW",
        correlation_id=correlation_id,
    )
    snapshot = _load_snapshot(db, scope, project_id, snapshot_id)
    manifest = snapshot["manifest"] or {}
    selected_objects = list(snapshot["selected_objects"] or [])
    target_object = object_name or (selected_objects[0] if selected_objects else None)
    if not target_object:
        raise ApiError(404, "SNAPSHOT_OBJECT_NOT_FOUND", "Snapshot object was not found.")

    if unmask and not can_unmask(scope.role, access.project_status == "ACTIVE"):
        _record_audit(
            db,
            scope,
            project_id,
            action="MASKED_PREVIEW_ACCESS_DENIED",
            entity_type="CONNECTOR_SNAPSHOT",
            entity_id=snapshot_id,
            correlation_id=correlation_id,
            metadata={
                "snapshot_id": snapshot_id,
                "object_name": target_object,
                "requested_unmask": True,
                "role": scope.role,
                "reason_code": "MASKING_PERMISSION_DENIED",
            },
        )
        raise ApiError(
            403,
            "MASKED_VALUE_ACCESS_DENIED",
            "Only an ANALYST on an active project can view unmasked values.",
        )
    if unmask:
        _record_audit(
            db,
            scope,
            project_id,
            action="MASKED_PREVIEW_UNMASKED_ACCESSED",
            entity_type="CONNECTOR_SNAPSHOT",
            entity_id=snapshot_id,
            correlation_id=correlation_id,
            metadata={
                "snapshot_id": snapshot_id,
                "version": snapshot["version"],
                "object_name": target_object,
                "role": scope.role,
                "requested_unmask": True,
            },
        )

    manifest_object = next(
        (
            item
            for item in manifest.get("objects") or []
            if item.get("name") == target_object
        ),
        None,
    )
    if manifest_object is None:
        raise ApiError(404, "SNAPSHOT_OBJECT_NOT_FOUND", "Snapshot object was not found.")
    columns = [
        str(column.get("name"))
        for column in (manifest_object.get("columns") or [])
        if column.get("name") is not None
    ]
    limits = load_limits()
    bounded_limit = max(1, min(int(limit), limits.max_page_size))
    bounded_cursor = max(0, int(cursor))

    stored_count = db.execute(
        """
        SELECT count(*) AS total FROM snapshot_rows
        WHERE tenant_id = %s AND project_id = %s AND snapshot_id = %s
          AND object_name = %s
        """,
        (scope.tenant_id, project_id, snapshot_id, target_object),
    ).fetchone()["total"]
    if stored_count > 0:
        rows_raw = db.execute(
            """
            SELECT row_data FROM snapshot_rows
            WHERE tenant_id = %s AND project_id = %s AND snapshot_id = %s
              AND object_name = %s
            ORDER BY row_index
            LIMIT %s OFFSET %s
            """,
            (
                scope.tenant_id,
                project_id,
                snapshot_id,
                target_object,
                bounded_limit,
                bounded_cursor,
            ),
        ).fetchall()
        rows = [row["row_data"] for row in rows_raw]
        total_rows = int(stored_count)
        dataset_source = "SNAPSHOT_DATASET"
    else:
        preview = list(manifest_object.get("preview") or [])
        rows = preview[bounded_cursor : bounded_cursor + bounded_limit]
        total_rows = len(preview)
        dataset_source = "MANIFEST_PREVIEW"

    next_cursor = (
        bounded_cursor + len(rows)
        if bounded_cursor + len(rows) < total_rows
        else None
    )
    response: dict[str, Any] = {
        "snapshot_id": str(snapshot["id"]),
        "version": snapshot["version"],
        "object": target_object,
        "columns": columns,
        "cursor": bounded_cursor,
        "limit": bounded_limit,
        "next_cursor": next_cursor,
        "total_rows": total_rows,
        "dataset_source": dataset_source,
        "sample_kind": "MASKED_SAMPLE" if not unmask else "UNMASKED_AUTHORIZED",
        "masking_applied": not unmask,
    }
    if unmask:
        response["rows"] = rows
        response["masked_columns"] = {}
        response["unmasked_authorized"] = True
    else:
        masked_rows, rules = mask_rows(columns, rows)
        response["rows"] = masked_rows
        response["masked_columns"] = rules
        response["unmasked_authorized"] = False
    return response


def read_snapshot_dataset_page(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    snapshot_id: UUID,
    *,
    object_name: str | None = None,
    cursor: int = 0,
    limit: int = 100,
) -> dict[str, Any]:
    """Internal bounded reader for retained complete snapshot rows (RF-P02-03).

    Callers must perform authorization first. This reader returns raw rows for
    tests and internal evidence only; it is not exposed as an API route.
    """
    snapshot = _load_snapshot(db, scope, project_id, snapshot_id)
    target_object = object_name or (snapshot["selected_objects"] or [None])[0]
    if not target_object:
        raise ApiError(404, "SNAPSHOT_OBJECT_NOT_FOUND", "Snapshot object was not found.")
    total = db.execute(
        """
        SELECT count(*) AS total FROM snapshot_rows
        WHERE tenant_id = %s AND project_id = %s AND snapshot_id = %s
          AND object_name = %s
        """,
        (scope.tenant_id, project_id, snapshot_id, target_object),
    ).fetchone()["total"]
    rows = db.execute(
        """
        SELECT row_index, row_data FROM snapshot_rows
        WHERE tenant_id = %s AND project_id = %s AND snapshot_id = %s
          AND object_name = %s
        ORDER BY row_index
        LIMIT %s OFFSET %s
        """,
        (scope.tenant_id, project_id, snapshot_id, target_object, limit, cursor),
    ).fetchall()
    return {
        "snapshot_id": str(snapshot["id"]),
        "version": snapshot["version"],
        "object": target_object,
        "total_rows": int(total),
        "cursor": cursor,
        "limit": limit,
        "rows": [row["row_data"] for row in rows],
        "row_indices": [row["row_index"] for row in rows],
    }
