from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import Settings
from app.db.connection import open_connection
from app.dependencies import require_project_scope
from app.scope.context import ScopeContext
from app.services import mappings as mapping_service

router = APIRouter(prefix="/api/v1", tags=["P04 deterministic mapping"])


def _reject_control_characters(value: str) -> str:
    if any(ord(character) < 32 for character in value):
        raise ValueError("Control characters are not allowed")
    return value


class MappingGenerateRequest(BaseModel):
    source_schema_snapshot_id: UUID
    target_schema_snapshot_id: UUID


class DispositionItem(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    target_field: str = Field(min_length=1, max_length=300)
    disposition: str = Field(min_length=1, max_length=40)
    source_field: str | None = Field(default=None, max_length=300)
    reason: str | None = Field(default=None, max_length=500)
    default_value: Any = None
    transform: Any = None
    lookup: Any = None

    @field_validator("target_field", "source_field", "reason")
    @classmethod
    def validate_text(cls, value: str | None) -> str | None:
        if value is not None:
            return _reject_control_characters(value)
        return value


class MappingVersionCreateRequest(BaseModel):
    expected_parent_version_id: UUID
    dispositions: list[DispositionItem]


def _connection(settings: Settings) -> psycopg.Connection:
    assert settings.database_url is not None
    return open_connection(settings.database_url)


def _correlation_id(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None)


@router.post("/projects/{project_id}/mapping-sets", status_code=201)
def generate_mapping(
    project_id: UUID,
    payload: MappingGenerateRequest,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return mapping_service.generate_mapping_version(
            db,
            scope,
            project_id,
            source_schema_snapshot_id=payload.source_schema_snapshot_id,
            target_schema_snapshot_id=payload.target_schema_snapshot_id,
            correlation_id=_correlation_id(request),
        )


@router.get("/projects/{project_id}/mapping-sets")
def list_mapping_sets(
    project_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        items = mapping_service.list_mapping_sets(
            db, scope, project_id, correlation_id=_correlation_id(request)
        )
    return {"items": items, "total": len(items)}


@router.get("/projects/{project_id}/mapping-sets/{set_id}")
def get_mapping_set(
    project_id: UUID,
    set_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return mapping_service.get_mapping_set(
            db, scope, project_id, set_id, correlation_id=_correlation_id(request)
        )


@router.post("/projects/{project_id}/mapping-sets/{set_id}/versions", status_code=201)
def create_mapping_version(
    project_id: UUID,
    set_id: UUID,
    payload: MappingVersionCreateRequest,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return mapping_service.create_mapping_version(
            db,
            scope,
            project_id,
            set_id,
            expected_parent_version_id=payload.expected_parent_version_id,
            dispositions=[item.model_dump() for item in payload.dispositions],
            correlation_id=_correlation_id(request),
        )


@router.get("/projects/{project_id}/mapping-versions/{version_id}")
def get_mapping_version(
    project_id: UUID,
    version_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return mapping_service.get_mapping_version(
            db, scope, project_id, version_id, correlation_id=_correlation_id(request)
        )


@router.get("/projects/{project_id}/mapping-versions/{version_id}/coverage")
def get_mapping_coverage(
    project_id: UUID,
    version_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return mapping_service.get_mapping_coverage(
            db, scope, project_id, version_id, correlation_id=_correlation_id(request)
        )
