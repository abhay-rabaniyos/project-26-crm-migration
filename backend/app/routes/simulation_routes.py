from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.config import Settings
from app.db.connection import open_connection
from app.dependencies import require_project_scope
from app.scope.context import ScopeContext
from app.services import simulation as simulation_service

router = APIRouter(prefix="/api/v1", tags=["P08 zero-write simulation and readiness"])


class SimulationCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    mapping_version_id: UUID
    source_snapshot_id: UUID
    source_schema_snapshot_id: UUID
    target_schema_snapshot_id: UUID
    relationship_plan_id: UUID
    transform_parameters: dict[str, Any] = Field(default_factory=dict)
    enum_lookups: dict[str, Any] = Field(default_factory=dict)
    excluded_rows: list[dict[str, Any]] = Field(default_factory=list)


class SignoffRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    decision: str = Field(min_length=1, max_length=20)
    reason: str | None = Field(default=None, max_length=500)
    expected_package_sha256: str = Field(min_length=64, max_length=64)


class ExclusionApprovalRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    decision: str = Field(min_length=1, max_length=20)
    reason: str | None = Field(default=None, max_length=500)
    expected_package_sha256: str = Field(min_length=64, max_length=64)
    expected_exclusion_set_sha256: str = Field(min_length=64, max_length=64)


class ExportRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    expected_package_sha256: str = Field(min_length=64, max_length=64)


def _connection(settings: Settings) -> psycopg.Connection:
    assert settings.database_url is not None
    return open_connection(settings.database_url)


def _correlation_id(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None)


@router.post("/projects/{project_id}/simulations", status_code=201)
def create_simulation(
    project_id: UUID,
    payload: SimulationCreateRequest,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return simulation_service.create_simulation(
            db,
            scope,
            project_id,
            mapping_version_id=payload.mapping_version_id,
            source_snapshot_id=payload.source_snapshot_id,
            source_schema_snapshot_id=payload.source_schema_snapshot_id,
            target_schema_snapshot_id=payload.target_schema_snapshot_id,
            relationship_plan_id=payload.relationship_plan_id,
            transform_parameters=payload.transform_parameters,
            enum_lookups=payload.enum_lookups,
            excluded_rows=payload.excluded_rows,
            correlation_id=_correlation_id(request),
        )


@router.get("/projects/{project_id}/simulations")
def list_simulations(
    project_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        items = simulation_service.list_simulations(
            db, scope, project_id, correlation_id=_correlation_id(request)
        )
    return {"items": items, "total": len(items)}


@router.get("/projects/{project_id}/simulations/{simulation_id}")
def get_simulation(
    project_id: UUID,
    simulation_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return simulation_service.get_simulation(
            db, scope, project_id, simulation_id, correlation_id=_correlation_id(request)
        )


@router.get("/projects/{project_id}/simulations/{simulation_id}/readiness")
def get_simulation_readiness(
    project_id: UUID,
    simulation_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return simulation_service.get_simulation_readiness(
            db, scope, project_id, simulation_id, correlation_id=_correlation_id(request)
        )


@router.post("/projects/{project_id}/simulations/{simulation_id}/signoffs", status_code=201)
def record_signoff(
    project_id: UUID,
    simulation_id: UUID,
    payload: SignoffRequest,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return simulation_service.record_signoff(
            db,
            scope,
            project_id,
            simulation_id,
            decision=payload.decision,
            reason=payload.reason,
            expected_package_sha256=payload.expected_package_sha256,
            correlation_id=_correlation_id(request),
        )


@router.post(
    "/projects/{project_id}/simulations/{simulation_id}/exclusion-approvals",
    status_code=201,
)
def record_exclusion_approval(
    project_id: UUID,
    simulation_id: UUID,
    payload: ExclusionApprovalRequest,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return simulation_service.record_exclusion_approval(
            db,
            scope,
            project_id,
            simulation_id,
            decision=payload.decision,
            reason=payload.reason,
            expected_package_sha256=payload.expected_package_sha256,
            expected_exclusion_set_sha256=payload.expected_exclusion_set_sha256,
            correlation_id=_correlation_id(request),
        )


@router.post("/projects/{project_id}/simulations/{simulation_id}/exports", status_code=201)
def create_export(
    project_id: UUID,
    simulation_id: UUID,
    payload: ExportRequest,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return simulation_service.create_export(
            db,
            scope,
            project_id,
            simulation_id,
            expected_package_sha256=payload.expected_package_sha256,
            correlation_id=_correlation_id(request),
        )


@router.get("/projects/{project_id}/simulations/{simulation_id}/exports")
def list_exports(
    project_id: UUID,
    simulation_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        items = simulation_service.list_exports(
            db, scope, project_id, simulation_id, correlation_id=_correlation_id(request)
        )
    return {"items": items, "total": len(items)}


@router.get("/projects/{project_id}/simulations/{simulation_id}/exports/{export_id}")
def get_export(
    project_id: UUID,
    simulation_id: UUID,
    export_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return simulation_service.get_export(
            db,
            scope,
            project_id,
            simulation_id,
            export_id,
            correlation_id=_correlation_id(request),
        )
