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
from app.services import identity as identity_service

router = APIRouter(prefix="/api/v1", tags=["P06 identity and dependency intelligence"])


def _reject_control_characters(value: str) -> str:
    if any(ord(character) < 32 for character in value):
        raise ValueError("Control characters are not allowed")
    return value


class KeyPartRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    source_column: str = Field(min_length=1, max_length=200)
    target_column: str = Field(min_length=1, max_length=200)
    type: str = Field(default="text", min_length=1, max_length=20)

    @field_validator("source_column", "target_column")
    @classmethod
    def validate_text(cls, value: str) -> str:
        return _reject_control_characters(value)


class AlternateKeyRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=100)
    parts: list[KeyPartRequest] = Field(min_length=1, max_length=8)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _reject_control_characters(value)


class IdentityRegistryRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    source_snapshot_id: UUID
    source_schema_snapshot_id: UUID
    source_object: str = Field(min_length=1, max_length=200)
    target_schema_snapshot_id: UUID
    target_entity: str = Field(min_length=1, max_length=200)
    key_definition: list[KeyPartRequest] = Field(min_length=1, max_length=8)
    alternate_keys: list[AlternateKeyRequest] = Field(default_factory=list, max_length=8)

    @field_validator("source_object", "target_entity")
    @classmethod
    def validate_text(cls, value: str) -> str:
        return _reject_control_characters(value)


class RelationshipPlanRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    mapping_version_id: UUID
    identity_registry_ids: list[UUID] = Field(min_length=1, max_length=20)
    cycle_strategy: str = Field(default="REJECT", min_length=1, max_length=60)


def _connection(settings: Settings) -> psycopg.Connection:
    assert settings.database_url is not None
    return open_connection(settings.database_url)


def _correlation_id(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None)


@router.post("/projects/{project_id}/identity-registries", status_code=201)
def create_identity_registry(
    project_id: UUID,
    payload: IdentityRegistryRequest,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return identity_service.create_identity_registry(
            db,
            scope,
            project_id,
            source_snapshot_id=payload.source_snapshot_id,
            source_schema_snapshot_id=payload.source_schema_snapshot_id,
            source_object=payload.source_object,
            target_schema_snapshot_id=payload.target_schema_snapshot_id,
            target_entity=payload.target_entity,
            key_definition=[item.model_dump() for item in payload.key_definition],
            alternate_keys=[
                {"name": item.name, "parts": [part.model_dump() for part in item.parts]}
                for item in payload.alternate_keys
            ],
            correlation_id=_correlation_id(request),
        )


@router.get("/projects/{project_id}/identity-registries")
def list_identity_registries(
    project_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        items = identity_service.list_identity_registries(
            db, scope, project_id, correlation_id=_correlation_id(request)
        )
    return {"items": items, "total": len(items)}


@router.get("/projects/{project_id}/identity-registries/{registry_id}")
def get_identity_registry(
    project_id: UUID,
    registry_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return identity_service.get_identity_registry(
            db, scope, project_id, registry_id, correlation_id=_correlation_id(request)
        )


@router.post("/projects/{project_id}/relationship-plans", status_code=201)
def create_relationship_plan(
    project_id: UUID,
    payload: RelationshipPlanRequest,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return identity_service.create_relationship_plan(
            db,
            scope,
            project_id,
            mapping_version_id=payload.mapping_version_id,
            identity_registry_ids=payload.identity_registry_ids,
            cycle_strategy=payload.cycle_strategy,
            correlation_id=_correlation_id(request),
        )


@router.get("/projects/{project_id}/relationship-plans")
def list_relationship_plans(
    project_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        items = identity_service.list_relationship_plans(
            db, scope, project_id, correlation_id=_correlation_id(request)
        )
    return {"items": items, "total": len(items)}


@router.get("/projects/{project_id}/relationship-plans/{plan_id}")
def get_relationship_plan(
    project_id: UUID,
    plan_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return identity_service.get_relationship_plan(
            db, scope, project_id, plan_id, correlation_id=_correlation_id(request)
        )


@router.get("/projects/{project_id}/identity-exceptions")
def list_identity_exceptions(
    project_id: UUID,
    request: Request,
    source_type: str | None = Query(default=None),
    source_id: UUID | None = Query(default=None),
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        items = identity_service.list_identity_exceptions(
            db,
            scope,
            project_id,
            source_type=source_type,
            source_id=source_id,
            correlation_id=_correlation_id(request),
        )
    return {"items": items, "total": len(items)}
