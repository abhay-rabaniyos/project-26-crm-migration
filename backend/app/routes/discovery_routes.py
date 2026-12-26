from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import Settings
from app.db.connection import open_connection
from app.dependencies import require_project_scope
from app.scope.context import ScopeContext
from app.services import discovery as discovery_service

router = APIRouter(prefix="/api/v1", tags=["P03 discovery and profiling"])


class SchemaNormalizeRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    options: dict[str, Any] = Field(default_factory=dict)


class ProfileRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    object_name: str | None = Field(default=None, max_length=300)
    options: dict[str, Any] = Field(default_factory=dict)

    @field_validator("object_name")
    @classmethod
    def validate_object_name(cls, value: str | None) -> str | None:
        if value is not None and any(ord(character) < 32 for character in value):
            raise ValueError("Control characters are not allowed")
        return value


class SchemaDiffRequest(BaseModel):
    base_schema_snapshot_id: UUID
    target_schema_snapshot_id: UUID


def _connection(settings: Settings) -> psycopg.Connection:
    assert settings.database_url is not None
    return open_connection(settings.database_url)


def _correlation_id(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None)


@router.post(
    "/projects/{project_id}/connections/{connection_id}/schema-snapshots",
    status_code=201,
)
def normalize_connection_schema(
    project_id: UUID,
    connection_id: UUID,
    request: Request,
    payload: SchemaNormalizeRequest | None = None,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return discovery_service.normalize_connection_schema(
            db,
            scope,
            project_id,
            connection_id,
            options=payload.options if payload else {},
            correlation_id=_correlation_id(request),
        )


@router.post(
    "/projects/{project_id}/snapshots/{snapshot_id}/schema-snapshot",
    status_code=201,
)
def normalize_snapshot_schema(
    project_id: UUID,
    snapshot_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return discovery_service.normalize_snapshot_schema(
            db,
            scope,
            project_id,
            snapshot_id,
            correlation_id=_correlation_id(request),
        )


@router.get("/projects/{project_id}/schema-snapshots")
def list_schema_snapshots(
    project_id: UUID,
    request: Request,
    connection_id: UUID | None = Query(default=None),
    snapshot_id: UUID | None = Query(default=None),
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        items = discovery_service.list_schema_snapshots(
            db,
            scope,
            project_id,
            connection_id=connection_id,
            snapshot_id=snapshot_id,
            correlation_id=_correlation_id(request),
        )
    return {"items": items, "total": len(items)}


@router.get("/projects/{project_id}/schema-snapshots/{schema_snapshot_id}")
def get_schema_snapshot(
    project_id: UUID,
    schema_snapshot_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return discovery_service.get_schema_snapshot(
            db,
            scope,
            project_id,
            schema_snapshot_id,
            correlation_id=_correlation_id(request),
        )


@router.post("/projects/{project_id}/snapshots/{snapshot_id}/profiles", status_code=201)
def profile_snapshot(
    project_id: UUID,
    snapshot_id: UUID,
    request: Request,
    payload: ProfileRequest | None = None,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return discovery_service.profile_snapshot(
            db,
            scope,
            project_id,
            snapshot_id,
            object_name=payload.object_name if payload else None,
            options=payload.options if payload else {},
            correlation_id=_correlation_id(request),
        )


@router.get("/projects/{project_id}/profiles")
def list_profiles(
    project_id: UUID,
    request: Request,
    snapshot_id: UUID | None = Query(default=None),
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        items = discovery_service.list_profiles(
            db,
            scope,
            project_id,
            snapshot_id=snapshot_id,
            correlation_id=_correlation_id(request),
        )
    return {"items": items, "total": len(items)}


@router.get("/projects/{project_id}/profiles/{profile_id}")
def get_profile(
    project_id: UUID,
    profile_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return discovery_service.get_profile(
            db,
            scope,
            project_id,
            profile_id,
            correlation_id=_correlation_id(request),
        )


@router.post("/projects/{project_id}/schema-diffs", status_code=201)
def compare_schema_versions(
    project_id: UUID,
    payload: SchemaDiffRequest,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return discovery_service.compare_schema_versions(
            db,
            scope,
            project_id,
            payload.base_schema_snapshot_id,
            payload.target_schema_snapshot_id,
            correlation_id=_correlation_id(request),
        )


@router.get("/projects/{project_id}/schema-diffs")
def list_schema_diffs(
    project_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        items = discovery_service.list_schema_diffs(
            db,
            scope,
            project_id,
            correlation_id=_correlation_id(request),
        )
    return {"items": items, "total": len(items)}


@router.get("/projects/{project_id}/schema-diffs/{diff_id}")
def get_schema_diff(
    project_id: UUID,
    diff_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return discovery_service.get_schema_diff(
            db,
            scope,
            project_id,
            diff_id,
            correlation_id=_correlation_id(request),
        )


@router.get("/projects/{project_id}/stale-markers")
def list_stale_markers(
    project_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        items = discovery_service.list_stale_markers(
            db,
            scope,
            project_id,
            correlation_id=_correlation_id(request),
        )
    return {"items": items, "total": len(items)}


@router.get("/projects/{project_id}/snapshots/{snapshot_id}/masked-preview")
def read_masked_preview(
    project_id: UUID,
    snapshot_id: UUID,
    request: Request,
    object_name: str | None = Query(default=None),
    cursor: int = Query(default=0, ge=0),
    limit: int = Query(default=10, ge=1, le=50),
    unmask: bool = Query(default=False),
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return discovery_service.read_masked_preview(
            db,
            scope,
            project_id,
            snapshot_id,
            object_name=object_name,
            cursor=cursor,
            limit=limit,
            unmask=unmask,
            correlation_id=_correlation_id(request),
        )
