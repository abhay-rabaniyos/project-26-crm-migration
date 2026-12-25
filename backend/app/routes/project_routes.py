from __future__ import annotations

from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import Settings
from app.db.connection import open_connection
from app.dependencies import require_project_scope
from app.errors import ApiError, ProjectExternalIdConflict
from app.repositories.projects import Project, ProjectRepository
from app.scope.context import ScopeContext

router = APIRouter(prefix="/api/v1", tags=["Scoped projects"])


class ProjectCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    external_id: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=200)

    @field_validator("external_id", "name")
    @classmethod
    def reject_control_characters(cls, value: str) -> str:
        if any(ord(character) < 32 for character in value):
            raise ValueError("Control characters are not allowed")
        return value


class ProjectResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    external_id: str
    name: str
    status: str
    version: int
    created_by_membership_id: UUID | None
    created_at: str
    updated_at: str

    @classmethod
    def from_project(cls, project: Project) -> "ProjectResponse":
        return cls(
            id=project.id,
            tenant_id=project.tenant_id,
            external_id=project.external_id,
            name=project.name,
            status=project.status,
            version=project.version,
            created_by_membership_id=project.created_by_membership_id,
            created_at=project.created_at.isoformat(),
            updated_at=project.updated_at.isoformat(),
        )


class ProjectListResponse(BaseModel):
    items: list[ProjectResponse]
    total: int
    limit: int
    offset: int


def _open_project_connection(settings: Settings) -> psycopg.Connection:
    assert settings.database_url is not None
    return open_connection(settings.database_url)


@router.get("/projects", response_model=ProjectListResponse)
def list_projects(
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> ProjectListResponse:
    scope, settings = context
    with _open_project_connection(settings) as connection:
        projects, total = ProjectRepository(connection).list_for_scope(
            scope,
            limit=limit,
            offset=offset,
        )
    return ProjectListResponse(
        items=[ProjectResponse.from_project(project) for project in projects],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/projects", response_model=ProjectResponse, status_code=201)
def create_project(
    payload: ProjectCreateRequest,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> ProjectResponse:
    scope, settings = context
    try:
        with _open_project_connection(settings) as connection:
            project = ProjectRepository(connection).create(
                scope,
                external_id=payload.external_id,
                name=payload.name,
            )
    except ProjectExternalIdConflict as exc:
        raise ApiError(
            409,
            "PROJECT_EXTERNAL_ID_CONFLICT",
            "A project with this external ID already exists in the tenant.",
        ) from exc
    return ProjectResponse.from_project(project)


@router.get("/projects/{project_id}", response_model=ProjectResponse)
def get_project(
    project_id: UUID,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> ProjectResponse:
    scope, settings = context
    with _open_project_connection(settings) as connection:
        project = ProjectRepository(connection).get_for_scope(scope, project_id)
    if project is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "Project was not found.")
    return ProjectResponse.from_project(project)
