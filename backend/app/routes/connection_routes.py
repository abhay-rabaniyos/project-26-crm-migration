from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import Settings
from app.connectors.registry import capability_registry
from app.db.connection import open_connection
from app.dependencies import require_project_scope
from app.errors import ApiError
from app.scope.context import ScopeContext
from app.services import connections as connection_service

router = APIRouter(prefix="/api/v1", tags=["P02 connector workspace"])


def _reject_control_characters(value: str) -> str:
    if any(ord(character) < 32 for character in value):
        raise ValueError("Control characters are not allowed")
    return value


class ConnectionCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    connector_type: Literal["CSV", "XLSX", "POSTGRESQL"]
    direction: Literal["SOURCE", "DESTINATION"]
    config: dict[str, Any] = Field(default_factory=dict)
    secret_ref: str | None = Field(default=None, max_length=200)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _reject_control_characters(value)


class ConnectionResponse(BaseModel):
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
    created_at: str
    updated_at: str

    @classmethod
    def from_record(cls, record: connection_service.ConnectionRecord) -> "ConnectionResponse":
        return cls(
            id=record.id,
            tenant_id=record.tenant_id,
            project_id=record.project_id,
            name=record.name,
            connector_type=record.connector_type,
            direction=record.direction,
            config=record.config,
            secret_ref=record.secret_ref,
            status=record.status,
            created_by_membership_id=record.created_by_membership_id,
            created_at=record.created_at.isoformat(),
            updated_at=record.updated_at.isoformat(),
        )


class ConnectionListResponse(BaseModel):
    items: list[ConnectionResponse]
    total: int


class DiscoverRequest(BaseModel):
    options: dict[str, Any] = Field(default_factory=dict)


class AcquisitionCreateRequest(BaseModel):
    options: dict[str, Any] = Field(default_factory=dict)


class AcquisitionJobResponse(BaseModel):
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
    started_at: str | None
    finished_at: str | None
    created_by_membership_id: UUID
    created_at: str

    @classmethod
    def from_record(
        cls, record: connection_service.AcquisitionJobRecord
    ) -> "AcquisitionJobResponse":
        return cls(
            id=record.id,
            tenant_id=record.tenant_id,
            project_id=record.project_id,
            connection_id=record.connection_id,
            status=record.status,
            requested_options=record.requested_options,
            progress_total=record.progress_total,
            progress_processed=record.progress_processed,
            cancel_requested=record.cancel_requested,
            error_code=record.error_code,
            error_message=record.error_message,
            snapshot_id=record.snapshot_id,
            started_at=record.started_at.isoformat() if record.started_at else None,
            finished_at=record.finished_at.isoformat() if record.finished_at else None,
            created_by_membership_id=record.created_by_membership_id,
            created_at=record.created_at.isoformat(),
        )


class AcquisitionJobListResponse(BaseModel):
    items: list[AcquisitionJobResponse]
    total: int


class SnapshotSummaryResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    project_id: UUID
    connection_id: UUID
    version: int
    connector_type: str
    direction: str
    source_identity: dict[str, Any]
    selected_objects: list[str]
    captured_at: str
    schema_hash: str
    content_hash: str
    manifest_sha256: str
    row_count: int
    created_by_membership_id: UUID
    created_at: str

    @classmethod
    def from_record(
        cls, record: connection_service.SnapshotRecord
    ) -> "SnapshotSummaryResponse":
        return cls(
            id=record.id,
            tenant_id=record.tenant_id,
            project_id=record.project_id,
            connection_id=record.connection_id,
            version=record.version,
            connector_type=record.connector_type,
            direction=record.direction,
            source_identity=record.source_identity,
            selected_objects=record.selected_objects,
            captured_at=record.captured_at.isoformat(),
            schema_hash=record.schema_hash,
            content_hash=record.content_hash,
            manifest_sha256=record.manifest_sha256,
            row_count=record.row_count,
            created_by_membership_id=record.created_by_membership_id,
            created_at=record.created_at.isoformat(),
        )


class SnapshotDetailResponse(SnapshotSummaryResponse):
    manifest: dict[str, Any]

    @classmethod
    def from_record_detail(
        cls, record: connection_service.SnapshotRecord
    ) -> "SnapshotDetailResponse":
        base = SnapshotSummaryResponse.from_record(record)
        return cls(**base.model_dump(), manifest=record.manifest)


class SnapshotListResponse(BaseModel):
    items: list[SnapshotSummaryResponse]
    total: int


def _connection(settings: Settings) -> psycopg.Connection:
    assert settings.database_url is not None
    return open_connection(settings.database_url)


def _correlation_id(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None)


@router.get("/connectors/capabilities")
def get_connector_capabilities(
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    """P02 capability registry; unsupported capabilities fail closed."""
    return capability_registry()


@router.post(
    "/projects/{project_id}/connections",
    response_model=ConnectionResponse,
    status_code=201,
)
def create_connection(
    project_id: UUID,
    payload: ConnectionCreateRequest,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> ConnectionResponse:
    scope, settings = context
    with _connection(settings) as db:
        record = connection_service.create_connection(
            db,
            scope,
            project_id,
            name=payload.name,
            connector_type=payload.connector_type,
            direction=payload.direction,
            config=payload.config,
            secret_ref=payload.secret_ref,
            correlation_id=_correlation_id(request),
        )
    return ConnectionResponse.from_record(record)


@router.get(
    "/projects/{project_id}/connections",
    response_model=ConnectionListResponse,
)
def list_connections(
    project_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> ConnectionListResponse:
    scope, settings = context
    with _connection(settings) as db:
        records = connection_service.list_connections(
            db,
            scope,
            project_id,
            correlation_id=_correlation_id(request),
        )
    return ConnectionListResponse(
        items=[ConnectionResponse.from_record(record) for record in records],
        total=len(records),
    )


@router.get(
    "/projects/{project_id}/connections/{connection_id}",
    response_model=ConnectionResponse,
)
def get_connection(
    project_id: UUID,
    connection_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> ConnectionResponse:
    scope, settings = context
    with _connection(settings) as db:
        record = connection_service.get_connection(
            db,
            scope,
            project_id,
            connection_id,
            correlation_id=_correlation_id(request),
        )
    return ConnectionResponse.from_record(record)


@router.post(
    "/projects/{project_id}/connections/{connection_id}/test",
)
def test_connection(
    project_id: UUID,
    connection_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return connection_service.test_connection(
            db,
            scope,
            project_id,
            connection_id,
            correlation_id=_correlation_id(request),
        )


@router.post(
    "/projects/{project_id}/connections/{connection_id}/discover",
)
def discover_connection_schema(
    project_id: UUID,
    connection_id: UUID,
    request: Request,
    payload: DiscoverRequest | None = None,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return connection_service.discover_schema(
            db,
            scope,
            project_id,
            connection_id,
            options=payload.options if payload else {},
            correlation_id=_correlation_id(request),
        )


@router.post(
    "/projects/{project_id}/connections/{connection_id}/acquisitions",
    response_model=AcquisitionJobResponse,
    status_code=202,
)
def create_acquisition_job(
    project_id: UUID,
    connection_id: UUID,
    request: Request,
    payload: AcquisitionCreateRequest | None = None,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> AcquisitionJobResponse:
    scope, settings = context
    with _connection(settings) as db:
        record = connection_service.create_acquisition(
            db,
            scope,
            project_id,
            connection_id,
            options=payload.options if payload else {},
            correlation_id=_correlation_id(request),
        )
    return AcquisitionJobResponse.from_record(record)


@router.post(
    "/projects/{project_id}/acquisitions/{job_id}/run",
    response_model=AcquisitionJobResponse,
)
def run_acquisition_job(
    project_id: UUID,
    job_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> AcquisitionJobResponse:
    scope, settings = context
    with _connection(settings) as db:
        record = connection_service.run_acquisition(
            db,
            scope,
            project_id,
            job_id,
            correlation_id=_correlation_id(request),
        )
    return AcquisitionJobResponse.from_record(record)


@router.get(
    "/projects/{project_id}/acquisitions/{job_id}",
    response_model=AcquisitionJobResponse,
)
def get_acquisition_job(
    project_id: UUID,
    job_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> AcquisitionJobResponse:
    scope, settings = context
    with _connection(settings) as db:
        record = connection_service.get_acquisition(
            db,
            scope,
            project_id,
            job_id,
            correlation_id=_correlation_id(request),
        )
    return AcquisitionJobResponse.from_record(record)


@router.post(
    "/projects/{project_id}/acquisitions/{job_id}/cancel",
    response_model=AcquisitionJobResponse,
)
def cancel_acquisition_job(
    project_id: UUID,
    job_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> AcquisitionJobResponse:
    scope, settings = context
    with _connection(settings) as db:
        record = connection_service.cancel_acquisition(
            db,
            scope,
            project_id,
            job_id,
            correlation_id=_correlation_id(request),
        )
    return AcquisitionJobResponse.from_record(record)


@router.get(
    "/projects/{project_id}/acquisitions",
    response_model=AcquisitionJobListResponse,
)
def list_acquisition_jobs(
    project_id: UUID,
    request: Request,
    connection_id: UUID | None = Query(default=None),
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> AcquisitionJobListResponse:
    scope, settings = context
    with _connection(settings) as db:
        records = connection_service.list_acquisitions(
            db,
            scope,
            project_id,
            connection_id=connection_id,
            correlation_id=_correlation_id(request),
        )
    return AcquisitionJobListResponse(
        items=[AcquisitionJobResponse.from_record(record) for record in records],
        total=len(records),
    )


@router.get(
    "/projects/{project_id}/snapshots",
    response_model=SnapshotListResponse,
)
def list_snapshots(
    project_id: UUID,
    request: Request,
    connection_id: UUID | None = Query(default=None),
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> SnapshotListResponse:
    scope, settings = context
    with _connection(settings) as db:
        records = connection_service.list_snapshots(
            db,
            scope,
            project_id,
            connection_id=connection_id,
            correlation_id=_correlation_id(request),
        )
    return SnapshotListResponse(
        items=[SnapshotSummaryResponse.from_record(record) for record in records],
        total=len(records),
    )


@router.get(
    "/projects/{project_id}/snapshots/{snapshot_id}",
    response_model=SnapshotDetailResponse,
)
def get_snapshot(
    project_id: UUID,
    snapshot_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> SnapshotDetailResponse:
    scope, settings = context
    with _connection(settings) as db:
        record = connection_service.get_snapshot(
            db,
            scope,
            project_id,
            snapshot_id,
            correlation_id=_correlation_id(request),
        )
    return SnapshotDetailResponse.from_record_detail(record)


@router.get(
    "/projects/{project_id}/snapshots/{snapshot_id}/preview",
)
def read_snapshot_preview(
    project_id: UUID,
    snapshot_id: UUID,
    request: Request,
    object_name: str | None = Query(default=None),
    cursor: int = Query(default=0, ge=0),
    limit: int = Query(default=10, ge=1, le=50),
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return connection_service.read_snapshot_preview(
            db,
            scope,
            project_id,
            snapshot_id,
            object_name=object_name,
            cursor=cursor,
            limit=limit,
            correlation_id=_correlation_id(request),
        )
