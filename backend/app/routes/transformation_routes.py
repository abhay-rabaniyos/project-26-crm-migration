from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from app.config import Settings
from app.db.connection import open_connection
from app.dependencies import require_project_scope
from app.scope.context import ScopeContext
from app.services import transformation as transformation_service

router = APIRouter(prefix="/api/v1", tags=["P07 transformation and data quality"])


class TransformationRunRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    mapping_version_id: UUID
    source_snapshot_id: UUID
    source_object: str | None = Field(default=None, max_length=200)
    target_object: str | None = Field(default=None, max_length=200)
    transform_parameters: dict[str, Any] = Field(default_factory=dict)
    enum_lookups: dict[str, Any] = Field(default_factory=dict)
    excluded_rows: list[dict[str, Any]] = Field(default_factory=list)


def _connection(settings: Settings) -> psycopg.Connection:
    assert settings.database_url is not None
    return open_connection(settings.database_url)


def _correlation_id(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None)


@router.post("/projects/{project_id}/transformation-runs", status_code=201)
def create_transformation_run(project_id: UUID, payload: TransformationRunRequest, request: Request, context=Depends(require_project_scope)):
    scope, settings = context
    with _connection(settings) as db:
        return transformation_service.create_transformation_run(
            db,
            scope,
            project_id,
            mapping_version_id=payload.mapping_version_id,
            source_snapshot_id=payload.source_snapshot_id,
            source_object=payload.source_object,
            target_object=payload.target_object,
            transform_parameters=payload.transform_parameters,
            enum_lookups=payload.enum_lookups,
            excluded_rows=payload.excluded_rows,
            correlation_id=_correlation_id(request),
        )


@router.get("/projects/{project_id}/transformation-runs")
def list_transformation_runs(project_id: UUID, request: Request, context=Depends(require_project_scope)):
    scope, settings = context
    with _connection(settings) as db:
        items = transformation_service.list_transformation_runs(db, scope, project_id, correlation_id=_correlation_id(request))
    return {"items": items, "total": len(items)}


@router.get("/projects/{project_id}/transformation-runs/{run_id}")
def get_transformation_run(project_id: UUID, run_id: UUID, request: Request, context=Depends(require_project_scope)):
    scope, settings = context
    with _connection(settings) as db:
        return transformation_service.get_transformation_run(db, scope, project_id, run_id, correlation_id=_correlation_id(request))


@router.get("/projects/{project_id}/transformation-exceptions")
def list_transformation_exceptions(project_id: UUID, request: Request, run_id: UUID | None = Query(default=None), context=Depends(require_project_scope)):
    scope, settings = context
    with _connection(settings) as db:
        items = transformation_service.list_transformation_exceptions(db, scope, project_id, run_id=run_id, correlation_id=_correlation_id(request))
    return {"items": items, "total": len(items)}
