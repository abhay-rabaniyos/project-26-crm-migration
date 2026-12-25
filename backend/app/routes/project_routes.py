from __future__ import annotations

from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import Settings
from app.db.connection import open_connection
from app.dependencies import require_project_scope
from app.errors import ApiError, ProjectExternalIdConflict
from app.repositories.audit import record_audit_event
from app.repositories.projects import Project, ProjectGrantRepository, ProjectRepository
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
    archived_at: str | None = None
    archived_by_membership_id: UUID | None = None
    archive_reason: str | None = None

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
            archived_at=(
                project.archived_at.isoformat() if project.archived_at else None
            ),
            archived_by_membership_id=project.archived_by_membership_id,
            archive_reason=project.archive_reason,
        )


class ProjectListResponse(BaseModel):
    items: list[ProjectResponse]
    total: int
    limit: int
    offset: int


class ProjectGrantResponse(BaseModel):
    project_id: UUID
    grant_role: str


class MeResponse(BaseModel):
    user_id: UUID
    subject: str
    display_name: str
    tenant_id: UUID
    tenant_slug: str
    tenant_name: str
    membership_id: UUID
    membership_role: str
    project_grants: list[ProjectGrantResponse]


def _open_project_connection(settings: Settings) -> psycopg.Connection:
    assert settings.database_url is not None
    return open_connection(settings.database_url)


@router.get("/me", response_model=MeResponse)
def get_me(
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> MeResponse:
    scope, settings = context
    with _open_project_connection(settings) as connection:
        profile = connection.execute(
            """
            SELECT
                u.id AS user_id,
                u.subject,
                u.display_name,
                t.id AS tenant_id,
                t.slug AS tenant_slug,
                t.name AS tenant_name,
                m.id AS membership_id,
                m.role AS membership_role
            FROM memberships m
            JOIN users u ON u.id = m.user_id
            JOIN tenants t ON t.id = m.tenant_id
            WHERE m.tenant_id = %s AND m.id = %s AND m.user_id = %s
            """,
            (scope.tenant_id, scope.membership_id, scope.user_id),
        ).fetchone()
        if profile is None:
            raise ApiError(
                403,
                "IDENTITY_MEMBERSHIP_MISMATCH",
                "The resolved identity does not match the supplied membership.",
            )
        grants = ProjectGrantRepository(connection).list_for_membership(scope)
    return MeResponse(
        user_id=profile["user_id"],
        subject=profile["subject"],
        display_name=profile["display_name"],
        tenant_id=profile["tenant_id"],
        tenant_slug=profile["tenant_slug"],
        tenant_name=profile["tenant_name"],
        membership_id=profile["membership_id"],
        membership_role=profile["membership_role"],
        project_grants=[
            ProjectGrantResponse(
                project_id=grant.project_id,
                grant_role=grant.grant_role,
            )
            for grant in grants
        ],
    )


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
    request: Request,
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
            record_audit_event(
                connection,
                tenant_id=scope.tenant_id,
                project_id=project.id,
                actor_user_id=scope.user_id,
                actor_membership_id=scope.membership_id,
                action="PROJECT_CREATED",
                entity_type="PROJECT",
                entity_id=project.id,
                correlation_id=getattr(request.state, "correlation_id", None),
                metadata={
                    "external_id": project.external_id,
                    "status": project.status,
                    "version": project.version,
                },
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
