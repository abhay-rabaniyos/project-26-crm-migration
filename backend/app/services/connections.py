"""P02 connector connection, capability and snapshot acquisition service."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from app.connectors.base import (
    object_to_manifest,
    read_page_from_manifest,
    sha256_hex,
)
from app.connectors.registry import (
    build_adapter,
    validate_connection_config,
    validate_options,
)
from app.connectors.safety import (
    ConnectorError,
    limits_summary,
    load_limits,
    sanitize_error_message,
)
from app.errors import ApiError
from app.repositories.audit import insert_audit_event, record_audit_event, redact_text
from app.scope.context import ScopeContext
from app.services.project_access import require_project_access

CONNECTION_COLUMNS = """
    id,
    tenant_id,
    project_id,
    name,
    connector_type,
    direction,
    config,
    secret_ref,
    status,
    created_by_membership_id,
    created_at,
    updated_at
"""

SNAPSHOT_COLUMNS = """
    id,
    tenant_id,
    project_id,
    connection_id,
    version,
    connector_type,
    direction,
    source_identity,
    selected_objects,
    captured_at,
    manifest,
    schema_hash,
    content_hash,
    manifest_sha256,
    row_count,
    created_by_membership_id,
    created_at
"""

JOB_COLUMNS = """
    id,
    tenant_id,
    project_id,
    connection_id,
    status,
    requested_options,
    progress_total,
    progress_processed,
    cancel_requested,
    error_code,
    error_message,
    snapshot_id,
    started_at,
    finished_at,
    created_by_membership_id,
    created_at
"""


@dataclass(frozen=True)
class ConnectionRecord:
    id: UUID
    tenant_id: UUID
    project_id: UUID
    name: str
    connector_type: str
    direction: str
    config: dict[str, Any]
    secret_ref: str | None
    status: str
    created_by_membership_id: UUID
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_row(cls, row: dict) -> "ConnectionRecord":
        return cls(
            id=row["id"],
            tenant_id=row["tenant_id"],
            project_id=row["project_id"],
            name=row["name"],
            connector_type=row["connector_type"],
            direction=row["direction"],
            config=row["config"] or {},
            secret_ref=row["secret_ref"],
            status=row["status"],
            created_by_membership_id=row["created_by_membership_id"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )


@dataclass(frozen=True)
class SnapshotRecord:
    id: UUID
    tenant_id: UUID
    project_id: UUID
    connection_id: UUID
    version: int
    connector_type: str
    direction: str
    source_identity: dict[str, Any]
    selected_objects: list[str]
    captured_at: datetime
    manifest: dict[str, Any]
    schema_hash: str
    content_hash: str
    manifest_sha256: str
    row_count: int
    created_by_membership_id: UUID
    created_at: datetime

    @classmethod
    def from_row(cls, row: dict) -> "SnapshotRecord":
        return cls(
            id=row["id"],
            tenant_id=row["tenant_id"],
            project_id=row["project_id"],
            connection_id=row["connection_id"],
            version=row["version"],
            connector_type=row["connector_type"],
            direction=row["direction"],
            source_identity=row["source_identity"] or {},
            selected_objects=row["selected_objects"] or [],
            captured_at=row["captured_at"],
            manifest=row["manifest"] or {},
            schema_hash=row["schema_hash"],
            content_hash=row["content_hash"],
            manifest_sha256=row["manifest_sha256"],
            row_count=row["row_count"],
            created_by_membership_id=row["created_by_membership_id"],
            created_at=row["created_at"],
        )


@dataclass(frozen=True)
class AcquisitionJobRecord:
    id: UUID
    tenant_id: UUID
    project_id: UUID
    connection_id: UUID
    status: str
    requested_options: dict[str, Any]
    progress_total: int
    progress_processed: int
    cancel_requested: bool
    error_code: str | None
    error_message: str | None
    snapshot_id: UUID | None
    started_at: datetime | None
    finished_at: datetime | None
    created_by_membership_id: UUID
    created_at: datetime

    @classmethod
    def from_row(cls, row: dict) -> "AcquisitionJobRecord":
        return cls(
            id=row["id"],
            tenant_id=row["tenant_id"],
            project_id=row["project_id"],
            connection_id=row["connection_id"],
            status=row["status"],
            requested_options=row["requested_options"] or {},
            progress_total=row["progress_total"],
            progress_processed=row["progress_processed"],
            cancel_requested=row["cancel_requested"],
            error_code=row["error_code"],
            error_message=row["error_message"],
            snapshot_id=row["snapshot_id"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            created_by_membership_id=row["created_by_membership_id"],
            created_at=row["created_at"],
        )


def _api_error(exc: ConnectorError) -> ApiError:
    return ApiError(exc.status_code, exc.code, sanitize_error_message(exc.message))


def _endpoint_label(connector_type: str, config: dict[str, Any]) -> str:
    if connector_type in {"CSV", "XLSX"}:
        return f"fixture:{config.get('fixture')}"
    return f"{config.get('host')}:{config.get('port')}/{config.get('database')}"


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


def _load_connection(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    connection_id: UUID,
) -> ConnectionRecord:
    row = db.execute(
        f"""
        SELECT {CONNECTION_COLUMNS}
        FROM connector_connections
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, connection_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "CONNECTION_NOT_FOUND", "Connection was not found.")
    return ConnectionRecord.from_row(row)


def create_connection(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    name: str,
    connector_type: str,
    direction: str,
    config: dict[str, Any],
    secret_ref: str | None,
    correlation_id: str | None = None,
) -> ConnectionRecord:
    require_project_access(
        db,
        scope,
        project_id,
        action="CONNECTION_CREATE",
        allowed_roles={"ANALYST"},
        require_active=True,
        correlation_id=correlation_id,
    )
    try:
        normalized = validate_connection_config(
            connector_type, direction, config, secret_ref
        )
    except ConnectorError as exc:
        raise _api_error(exc) from exc
    try:
        row = db.execute(
            f"""
            INSERT INTO connector_connections (
                tenant_id, project_id, name, connector_type, direction,
                config, secret_ref, created_by_membership_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {CONNECTION_COLUMNS}
            """,
            (
                scope.tenant_id,
                project_id,
                name,
                connector_type,
                direction,
                Jsonb(normalized),
                secret_ref,
                scope.membership_id,
            ),
        ).fetchone()
    except psycopg.errors.UniqueViolation as exc:
        if exc.diag.constraint_name == "connector_connections_tenant_project_name_key":
            raise ApiError(
                409,
                "CONNECTION_NAME_CONFLICT",
                "A connection with this name already exists in the project.",
            ) from exc
        raise
    record = ConnectionRecord.from_row(row)
    _record_audit(
        db,
        scope,
        project_id,
        action="CONNECTION_CREATED",
        entity_type="CONNECTOR_CONNECTION",
        entity_id=record.id,
        correlation_id=correlation_id,
        metadata={
            "connection_id": record.id,
            "connector_type": record.connector_type,
            "direction": record.direction,
            "endpoint_label": _endpoint_label(record.connector_type, normalized),
            "credential_reference_configured": bool(secret_ref),
        },
    )
    return record


def list_connections(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    correlation_id: str | None = None,
) -> list[ConnectionRecord]:
    require_project_access(
        db,
        scope,
        project_id,
        action="CONNECTION_LIST",
        correlation_id=correlation_id,
    )
    rows = db.execute(
        f"""
        SELECT {CONNECTION_COLUMNS}
        FROM connector_connections
        WHERE tenant_id = %s AND project_id = %s
        ORDER BY created_at, id
        """,
        (scope.tenant_id, project_id),
    ).fetchall()
    return [ConnectionRecord.from_row(row) for row in rows]


def get_connection(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    connection_id: UUID,
    *,
    correlation_id: str | None = None,
) -> ConnectionRecord:
    require_project_access(
        db,
        scope,
        project_id,
        action="CONNECTION_READ",
        correlation_id=correlation_id,
    )
    return _load_connection(db, scope, project_id, connection_id)


def test_connection(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    connection_id: UUID,
    *,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    require_project_access(
        db,
        scope,
        project_id,
        action="CONNECTION_TEST",
        allowed_roles={"ANALYST"},
        require_active=True,
        correlation_id=correlation_id,
    )
    record = _load_connection(db, scope, project_id, connection_id)
    if record.status != "ACTIVE":
        raise ApiError(409, "CONNECTION_DISABLED", "The connection is disabled.")
    adapter = None
    try:
        adapter = build_adapter(record.connector_type, record.config, record.secret_ref)
        health = adapter.test_connection()
    except ConnectorError as exc:
        safe_message = sanitize_error_message(exc.message)
        _record_audit(
            db,
            scope,
            project_id,
            action="CONNECTION_TEST_FAILED",
            entity_type="CONNECTOR_CONNECTION",
            entity_id=record.id,
            correlation_id=correlation_id,
            metadata={
                "connection_id": record.id,
                "connector_type": record.connector_type,
                "reason_code": exc.code,
                "message": safe_message,
            },
        )
        raise ApiError(exc.status_code, exc.code, safe_message) from exc
    finally:
        if adapter is not None:
            adapter.close()
    safe_health = {
        "connector_type": health.get("connector_type"),
        "status": health.get("status"),
        "read_only": bool(health.get("read_only")),
        "endpoint_label": redact_text(str(health.get("endpoint_label") or "")),
        "tls_mode": health.get("tls_mode"),
        "detail": redact_text(str(health.get("detail") or ""))[:300],
    }
    for optional_key in ("worksheets", "column_count", "database_role", "tls_in_use"):
        if optional_key in health:
            safe_health[optional_key] = health[optional_key]
    _record_audit(
        db,
        scope,
        project_id,
        action="CONNECTION_TESTED",
        entity_type="CONNECTOR_CONNECTION",
        entity_id=record.id,
        correlation_id=correlation_id,
        metadata={
            "connection_id": record.id,
            "connector_type": record.connector_type,
            "status": "ok",
            "read_only": True,
        },
    )
    return safe_health


def discover_schema(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    connection_id: UUID,
    *,
    options: dict[str, Any] | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    require_project_access(
        db,
        scope,
        project_id,
        action="SCHEMA_DISCOVER",
        allowed_roles={"ANALYST"},
        require_active=True,
        correlation_id=correlation_id,
    )
    record = _load_connection(db, scope, project_id, connection_id)
    if record.status != "ACTIVE":
        raise ApiError(409, "CONNECTION_DISABLED", "The connection is disabled.")
    try:
        validated = validate_options(
            record.connector_type, record.direction, "discover", options
        )
        adapter = build_adapter(record.connector_type, record.config, record.secret_ref)
        try:
            discovered = adapter.discover(validated.get("objects"))
        finally:
            adapter.close()
    except ConnectorError as exc:
        safe_message = sanitize_error_message(exc.message)
        _record_audit(
            db,
            scope,
            project_id,
            action="SCHEMA_DISCOVERY_FAILED",
            entity_type="CONNECTOR_CONNECTION",
            entity_id=record.id,
            correlation_id=correlation_id,
            metadata={
                "connection_id": record.id,
                "connector_type": record.connector_type,
                "reason_code": exc.code,
            },
        )
        raise ApiError(exc.status_code, exc.code, safe_message) from exc
    _record_audit(
        db,
        scope,
        project_id,
        action="SCHEMA_DISCOVERED",
        entity_type="CONNECTOR_CONNECTION",
        entity_id=record.id,
        correlation_id=correlation_id,
        metadata={
            "connection_id": record.id,
            "connector_type": record.connector_type,
            "object_count": discovered.get("discovered_object_count", 0),
            "schema_hash": discovered.get("schema_hash"),
        },
    )
    return discovered


def _load_job(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    job_id: UUID,
) -> dict:
    row = db.execute(
        f"""
        SELECT {JOB_COLUMNS}
        FROM acquisition_jobs
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, job_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "ACQUISITION_NOT_FOUND", "Acquisition job was not found.")
    return row


def create_acquisition(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    connection_id: UUID,
    *,
    options: dict[str, Any] | None = None,
    correlation_id: str | None = None,
) -> AcquisitionJobRecord:
    require_project_access(
        db,
        scope,
        project_id,
        action="SNAPSHOT_ACQUIRE",
        allowed_roles={"ANALYST"},
        require_active=True,
        correlation_id=correlation_id,
    )
    record = _load_connection(db, scope, project_id, connection_id)
    if record.status != "ACTIVE":
        raise ApiError(409, "CONNECTION_DISABLED", "The connection is disabled.")
    try:
        validated = validate_options(
            record.connector_type, record.direction, "snapshot", options
        )
    except ConnectorError as exc:
        raise _api_error(exc) from exc
    row = db.execute(
        f"""
        INSERT INTO acquisition_jobs (
            tenant_id, project_id, connection_id, requested_options,
            created_by_membership_id
        )
        VALUES (%s, %s, %s, %s, %s)
        RETURNING {JOB_COLUMNS}
        """,
        (
            scope.tenant_id,
            project_id,
            connection_id,
            Jsonb(validated),
            scope.membership_id,
        ),
    ).fetchone()
    return AcquisitionJobRecord.from_row(row)


def cancel_acquisition(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    job_id: UUID,
    *,
    correlation_id: str | None = None,
) -> AcquisitionJobRecord:
    require_project_access(
        db,
        scope,
        project_id,
        action="SNAPSHOT_CANCEL",
        allowed_roles={"ANALYST"},
        require_active=False,
        correlation_id=correlation_id,
    )
    row = db.execute(
        f"""
        UPDATE acquisition_jobs
        SET cancel_requested = true
        WHERE tenant_id = %s AND project_id = %s AND id = %s
          AND status IN ('PENDING', 'RUNNING')
        RETURNING {JOB_COLUMNS}
        """,
        (scope.tenant_id, project_id, job_id),
    ).fetchone()
    if row is None:
        _load_job(db, scope, project_id, job_id)
        raise ApiError(
            409,
            "ACQUISITION_ALREADY_FINISHED",
            "The acquisition job is already finished.",
        )
    _record_audit(
        db,
        scope,
        project_id,
        action="ACQUISITION_CANCEL_REQUESTED",
        entity_type="ACQUISITION_JOB",
        entity_id=job_id,
        correlation_id=correlation_id,
        metadata={"job_id": job_id, "reason_code": "CANCEL_REQUESTED"},
    )
    return AcquisitionJobRecord.from_row(row)


def run_acquisition(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    job_id: UUID,
    *,
    correlation_id: str | None = None,
) -> AcquisitionJobRecord:
    require_project_access(
        db,
        scope,
        project_id,
        action="SNAPSHOT_ACQUIRE",
        allowed_roles={"ANALYST"},
        require_active=True,
        correlation_id=correlation_id,
    )
    _load_job(db, scope, project_id, job_id)
    started = db.execute(
        f"""
        UPDATE acquisition_jobs
        SET status = 'RUNNING', started_at = now()
        WHERE tenant_id = %s AND project_id = %s AND id = %s
          AND status = 'PENDING'
        RETURNING {JOB_COLUMNS}
        """,
        (scope.tenant_id, project_id, job_id),
    ).fetchone()
    if started is None:
        raise ApiError(
            409,
            "ACQUISITION_NOT_PENDING",
            "Only a pending acquisition job can run.",
        )
    job = AcquisitionJobRecord.from_row(started)
    connection_record = _load_connection(db, scope, project_id, job.connection_id)
    if connection_record.status != "ACTIVE":
        message = "The connection is disabled."
        db.execute(
            """
            UPDATE acquisition_jobs
            SET status = 'FAILED', error_code = 'CONNECTION_DISABLED',
                error_message = %s, finished_at = now()
            WHERE tenant_id = %s AND project_id = %s AND id = %s
            """,
            (message, scope.tenant_id, project_id, job_id),
        )
        raise ApiError(409, "CONNECTION_DISABLED", message)
    try:
        validated = validate_options(
            connection_record.connector_type,
            connection_record.direction,
            "snapshot",
            job.requested_options,
        )
    except ConnectorError as exc:
        message = sanitize_error_message(exc.message)
        db.execute(
            """
            UPDATE acquisition_jobs
            SET status = 'FAILED', error_code = %s, error_message = %s,
                finished_at = now()
            WHERE tenant_id = %s AND project_id = %s AND id = %s
            """,
            (exc.code, message, scope.tenant_id, project_id, job_id),
        )
        raise ApiError(exc.status_code, exc.code, message) from exc

    last_processed = 0

    def check_cancelled() -> bool:
        flag = db.execute(
            """
            SELECT cancel_requested
            FROM acquisition_jobs
            WHERE tenant_id = %s AND project_id = %s AND id = %s
            """,
            (scope.tenant_id, project_id, job_id),
        ).fetchone()
        return bool(flag and flag["cancel_requested"])

    def progress(processed: int) -> None:
        nonlocal last_processed
        last_processed = processed
        db.execute(
            """
            UPDATE acquisition_jobs
            SET progress_processed = %s
            WHERE tenant_id = %s AND project_id = %s AND id = %s
            """,
            (processed, scope.tenant_id, project_id, job_id),
        )
        if check_cancelled():
            raise ConnectorError(
                "ACQUISITION_CANCELLED",
                "The acquisition was cancelled at a safe chunk boundary.",
                409,
            )

    if check_cancelled():
        cancelled = db.execute(
            f"""
            UPDATE acquisition_jobs
            SET status = 'CANCELLED', finished_at = now()
            WHERE tenant_id = %s AND project_id = %s AND id = %s
            RETURNING {JOB_COLUMNS}
            """,
            (scope.tenant_id, project_id, job_id),
        ).fetchone()
        return AcquisitionJobRecord.from_row(cancelled)

    row_buffer: list[tuple[Any, ...]] = []

    def flush_staging() -> None:
        if not row_buffer:
            return
        with db.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO snapshot_row_staging (
                    job_id, tenant_id, project_id, object_name, row_index, row_data
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                row_buffer,
            )
        row_buffer.clear()

    def row_sink(object_name: str, row_index: int, row: dict[str, Any]) -> None:
        row_buffer.append(
            (
                job_id,
                scope.tenant_id,
                project_id,
                object_name,
                row_index,
                Jsonb(row),
            )
        )
        if len(row_buffer) >= 500:
            flush_staging()

    def clear_staging() -> None:
        row_buffer.clear()
        db.execute(
            """
            DELETE FROM snapshot_row_staging
            WHERE tenant_id = %s AND project_id = %s AND job_id = %s
            """,
            (scope.tenant_id, project_id, job_id),
        )

    adapter = None
    try:
        adapter = build_adapter(
            connection_record.connector_type,
            connection_record.config,
            connection_record.secret_ref,
        )
        capture = adapter.snapshot(validated, progress, row_sink=row_sink)
        flush_staging()
    except ConnectorError as exc:
        clear_staging()
        if exc.code == "ACQUISITION_CANCELLED":
            cancelled = db.execute(
                f"""
                UPDATE acquisition_jobs
                SET status = 'CANCELLED', progress_total = greatest(progress_processed, %s),
                    finished_at = now()
                WHERE tenant_id = %s AND project_id = %s AND id = %s
                RETURNING {JOB_COLUMNS}
                """,
                (last_processed, scope.tenant_id, project_id, job_id),
            ).fetchone()
            _record_audit(
                db,
                scope,
                project_id,
                action="SNAPSHOT_ACQUISITION_CANCELLED",
                entity_type="ACQUISITION_JOB",
                entity_id=job_id,
                correlation_id=correlation_id,
                metadata={
                    "job_id": job_id,
                    "connection_id": connection_record.id,
                    "processed_rows": last_processed,
                },
            )
            return AcquisitionJobRecord.from_row(cancelled)
        safe_message = sanitize_error_message(exc.message)
        db.execute(
            """
            UPDATE acquisition_jobs
            SET status = 'FAILED', error_code = %s, error_message = %s,
                finished_at = now()
            WHERE tenant_id = %s AND project_id = %s AND id = %s
            """,
            (exc.code, safe_message, scope.tenant_id, project_id, job_id),
        )
        _record_audit(
            db,
            scope,
            project_id,
            action="SNAPSHOT_ACQUISITION_FAILED",
            entity_type="ACQUISITION_JOB",
            entity_id=job_id,
            correlation_id=correlation_id,
            metadata={
                "job_id": job_id,
                "connection_id": connection_record.id,
                "connector_type": connection_record.connector_type,
                "reason_code": exc.code,
                "message": safe_message,
            },
        )
        raise ApiError(exc.status_code, exc.code, safe_message) from exc
    except Exception:
        clear_staging()
        raise
    finally:
        if adapter is not None:
            adapter.close()

    captured_at = datetime.now(timezone.utc)
    manifest = {
        "manifest_version": "1.0",
        "connector_type": connection_record.connector_type,
        "direction": connection_record.direction,
        "connection_id": str(connection_record.id),
        "source_identity": capture.source_identity,
        "selected_objects": capture.selected_objects,
        "captured_at": captured_at.isoformat(),
        "objects": [object_to_manifest(item) for item in capture.objects],
        "schema_hash": capture.schema_hash,
        "content_hash": capture.content_hash,
        "row_count": capture.row_count,
        "consistency": capture.consistency,
        "limits": limits_summary(load_limits()),
    }
    manifest_sha256 = sha256_hex(manifest)
    with db.transaction():
        db.execute(
            """
            SELECT id FROM connector_connections
            WHERE tenant_id = %s AND project_id = %s AND id = %s
            FOR UPDATE
            """,
            (scope.tenant_id, project_id, connection_record.id),
        )
        next_version = db.execute(
            """
            SELECT COALESCE(MAX(version), 0) + 1 AS next_version
            FROM connector_snapshots
            WHERE tenant_id = %s AND project_id = %s AND connection_id = %s
            """,
            (scope.tenant_id, project_id, connection_record.id),
        ).fetchone()["next_version"]
        snapshot = SnapshotRecord.from_row(
            db.execute(
                f"""
                INSERT INTO connector_snapshots (
                    tenant_id, project_id, connection_id, version,
                    connector_type, direction, source_identity,
                    selected_objects, captured_at, manifest, schema_hash,
                    content_hash, manifest_sha256, row_count,
                    created_by_membership_id
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING {SNAPSHOT_COLUMNS}
                """,
                (
                    scope.tenant_id,
                    project_id,
                    connection_record.id,
                    next_version,
                    connection_record.connector_type,
                    connection_record.direction,
                    Jsonb(capture.source_identity),
                    Jsonb(capture.selected_objects),
                    captured_at,
                    Jsonb(manifest),
                    capture.schema_hash,
                    capture.content_hash,
                    manifest_sha256,
                    capture.row_count,
                    scope.membership_id,
                ),
            ).fetchone()
        )
        # RF-P02-03: retain the complete acquired dataset for this immutable
        # snapshot version, then clear the transient staging rows.
        db.execute(
            """
            INSERT INTO snapshot_rows (
                tenant_id, project_id, snapshot_id, object_name, row_index, row_data
            )
            SELECT tenant_id, project_id, %s, object_name, row_index, row_data
            FROM snapshot_row_staging
            WHERE tenant_id = %s AND project_id = %s AND job_id = %s
            ORDER BY object_name, row_index
            """,
            (snapshot.id, scope.tenant_id, project_id, job_id),
        )
        db.execute(
            """
            DELETE FROM snapshot_row_staging
            WHERE tenant_id = %s AND project_id = %s AND job_id = %s
            """,
            (scope.tenant_id, project_id, job_id),
        )
        completed = db.execute(
            f"""
            UPDATE acquisition_jobs
            SET status = 'COMPLETED', progress_total = %s, progress_processed = %s,
                snapshot_id = %s, finished_at = now()
            WHERE tenant_id = %s AND project_id = %s AND id = %s
            RETURNING {JOB_COLUMNS}
            """,
            (
                capture.row_count,
                capture.row_count,
                snapshot.id,
                scope.tenant_id,
                project_id,
                job_id,
            ),
        ).fetchone()
        _audit(
            db,
            scope,
            project_id,
            action="SNAPSHOT_ACQUIRED",
            entity_type="CONNECTOR_SNAPSHOT",
            entity_id=snapshot.id,
            correlation_id=correlation_id,
            metadata={
                "snapshot_id": snapshot.id,
                "connection_id": connection_record.id,
                "version": snapshot.version,
                "connector_type": connection_record.connector_type,
                "object_count": len(capture.objects),
                "row_count": capture.row_count,
                "schema_hash": snapshot.schema_hash,
                "content_hash": snapshot.content_hash,
                "manifest_sha256": snapshot.manifest_sha256,
            },
        )
    return AcquisitionJobRecord.from_row(completed)


def get_acquisition(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    job_id: UUID,
    *,
    correlation_id: str | None = None,
) -> AcquisitionJobRecord:
    require_project_access(
        db,
        scope,
        project_id,
        action="ACQUISITION_READ",
        correlation_id=correlation_id,
    )
    return AcquisitionJobRecord.from_row(_load_job(db, scope, project_id, job_id))


def list_acquisitions(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    connection_id: UUID | None = None,
    correlation_id: str | None = None,
) -> list[AcquisitionJobRecord]:
    require_project_access(
        db,
        scope,
        project_id,
        action="ACQUISITION_LIST",
        correlation_id=correlation_id,
    )
    if connection_id is None:
        rows = db.execute(
            f"""
            SELECT {JOB_COLUMNS}
            FROM acquisition_jobs
            WHERE tenant_id = %s AND project_id = %s
            ORDER BY created_at DESC, id DESC
            LIMIT 100
            """,
            (scope.tenant_id, project_id),
        ).fetchall()
    else:
        rows = db.execute(
            f"""
            SELECT {JOB_COLUMNS}
            FROM acquisition_jobs
            WHERE tenant_id = %s AND project_id = %s AND connection_id = %s
            ORDER BY created_at DESC, id DESC
            LIMIT 100
            """,
            (scope.tenant_id, project_id, connection_id),
        ).fetchall()
    return [AcquisitionJobRecord.from_row(row) for row in rows]


def list_snapshots(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    connection_id: UUID | None = None,
    correlation_id: str | None = None,
) -> list[SnapshotRecord]:
    require_project_access(
        db,
        scope,
        project_id,
        action="SNAPSHOT_LIST",
        correlation_id=correlation_id,
    )
    if connection_id is None:
        rows = db.execute(
            f"""
            SELECT {SNAPSHOT_COLUMNS}
            FROM connector_snapshots
            WHERE tenant_id = %s AND project_id = %s
            ORDER BY created_at DESC, id DESC
            LIMIT 100
            """,
            (scope.tenant_id, project_id),
        ).fetchall()
    else:
        rows = db.execute(
            f"""
            SELECT {SNAPSHOT_COLUMNS}
            FROM connector_snapshots
            WHERE tenant_id = %s AND project_id = %s AND connection_id = %s
            ORDER BY version DESC
            LIMIT 100
            """,
            (scope.tenant_id, project_id, connection_id),
        ).fetchall()
    return [SnapshotRecord.from_row(row) for row in rows]


def get_snapshot(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    snapshot_id: UUID,
    *,
    correlation_id: str | None = None,
) -> SnapshotRecord:
    require_project_access(
        db,
        scope,
        project_id,
        action="SNAPSHOT_READ",
        correlation_id=correlation_id,
    )
    row = db.execute(
        f"""
        SELECT {SNAPSHOT_COLUMNS}
        FROM connector_snapshots
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, snapshot_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "SNAPSHOT_NOT_FOUND", "Snapshot was not found.")
    return SnapshotRecord.from_row(row)


def read_snapshot_preview(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    snapshot_id: UUID,
    *,
    object_name: str | None,
    cursor: int,
    limit: int,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    snapshot = get_snapshot(
        db,
        scope,
        project_id,
        snapshot_id,
        correlation_id=correlation_id,
    )
    limits = load_limits()
    try:
        page = read_page_from_manifest(
            snapshot.manifest,
            object_name=object_name,
            cursor=cursor,
            limit=limit,
            max_page_size=limits.max_page_size,
        )
    except ConnectorError as exc:
        raise _api_error(exc) from exc
    page["snapshot_id"] = str(snapshot.id)
    page["version"] = snapshot.version
    return page
