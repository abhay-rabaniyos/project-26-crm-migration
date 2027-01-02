from __future__ import annotations

from typing import Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import Settings
from app.db.connection import open_connection
from app.dependencies import require_project_scope
from app.data.scenarios import SCENARIOS
from app.errors import ApiError
from app.models.schemas import DemoScenario, MigrationRequest, MigrationResult
from app.repositories.projects import Project
from app.routes.project_routes import ProjectResponse
from app.scope.context import ScopeContext
from app.services import workspace

router = APIRouter(prefix="/api/v1", tags=["Scoped project workspace"])


def _reject_control_characters(value: str) -> str:
    if any(ord(character) < 32 for character in value):
        raise ValueError("Control characters are not allowed")
    return value


class MappingDraftCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    workflow_id: str = Field(min_length=1, max_length=100)

    @field_validator("workflow_id")
    @classmethod
    def validate_workflow_id(cls, value: str) -> str:
        return _reject_control_characters(value)


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    decision: Literal["APPROVED", "REJECTED"]
    reason: str = Field(min_length=1, max_length=500)
    artifact_sha256: str = Field(
        min_length=64,
        max_length=64,
        pattern=r"^[0-9a-f]{64}$",
    )

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        return _reject_control_characters(value)


class ProjectLifecycleRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        return _reject_control_characters(value)


class MappingDraftResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    project_id: UUID
    workflow_run_id: UUID
    workflow_id: str | None = None
    author_membership_id: UUID
    author_user_id: UUID
    artifact_sha256: str
    status: str
    created_at: str
    updated_at: str

    @classmethod
    def from_draft(cls, draft) -> "MappingDraftResponse":
        return cls(
            id=draft.id,
            tenant_id=draft.tenant_id,
            project_id=draft.project_id,
            workflow_run_id=draft.workflow_run_id,
            author_membership_id=draft.author_membership_id,
            author_user_id=draft.author_user_id,
            artifact_sha256=draft.artifact_sha256,
            status=draft.status,
            created_at=draft.created_at.isoformat(),
            updated_at=draft.updated_at.isoformat(),
        )


class MappingDraftListResponse(BaseModel):
    items: list[MappingDraftResponse]
    total: int
    limit: int
    offset: int


class ApprovalResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    project_id: UUID
    draft_id: UUID
    artifact_sha256: str
    author_user_id: UUID
    approver_membership_id: UUID
    approver_user_id: UUID
    decision: str
    reason: str
    created_at: str

    @classmethod
    def from_approval(cls, approval) -> "ApprovalResponse":
        return cls(
            id=approval.id,
            tenant_id=approval.tenant_id,
            project_id=approval.project_id,
            draft_id=approval.draft_id,
            artifact_sha256=approval.artifact_sha256,
            author_user_id=approval.author_user_id,
            approver_membership_id=approval.approver_membership_id,
            approver_user_id=approval.approver_user_id,
            decision=approval.decision,
            reason=approval.reason,
            created_at=approval.created_at.isoformat(),
        )


class AuditEventResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    project_id: UUID
    actor_user_id: UUID
    actor_membership_id: UUID
    action: str
    entity_type: str
    entity_id: UUID | None
    correlation_id: str | None
    metadata: dict
    created_at: str


class AuditEventListResponse(BaseModel):
    items: list[AuditEventResponse]
    total: int
    limit: int
    offset: int


class ProjectSummaryResponse(BaseModel):
    project_id: UUID
    status: str
    workflow_run_count: int
    mapping_draft_count: int
    pending_draft_count: int
    approved_draft_count: int
    rejected_draft_count: int
    audit_event_count: int


class ProjectGrantMemberResponse(BaseModel):
    membership_id: UUID
    user_id: UUID
    subject: str
    display_name: str
    membership_role: str
    membership_status: str
    grant_role: str | None = None


class ProjectGrantListResponse(BaseModel):
    items: list[ProjectGrantMemberResponse]
    total: int


class ProjectGrantAssignRequest(BaseModel):
    grant_role: Literal["ADMIN", "ANALYST", "REVIEWER", "OPERATOR"]


class WorkflowRunResponse(BaseModel):
    id: UUID
    workflow_id: str
    status: str
    route_name: str
    result_sha256: str
    result: MigrationResult
    created_at: str


def _connection(settings: Settings) -> psycopg.Connection:
    assert settings.database_url is not None
    return open_connection(settings.database_url)


def _correlation_id(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None)


@router.get("/scenarios", response_model=list[DemoScenario])
def list_scoped_scenarios(
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> list[DemoScenario]:
    """Sample schema inputs for authorized project-scoped analysis runs."""
    return SCENARIOS


@router.post(
    "/projects/{project_id}/analyses",
    response_model=MigrationResult,
    status_code=201,
)
def create_project_analysis(
    project_id: UUID,
    payload: MigrationRequest,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> MigrationResult:
    """Project-scoped advisory entry point with the accepted response shape."""
    scope, settings = context
    with _connection(settings) as connection:
        return workspace.analyze_project_request(
            connection,
            scope,
            project_id,
            payload,
            correlation_id=_correlation_id(request),
        )


@router.get(
    "/projects/{project_id}/analyses",
    response_model=list[WorkflowRunResponse],
)
def list_project_analyses(
    project_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    scope, settings = context
    with _connection(settings) as connection:
        runs, _total = workspace.list_project_runs(
            connection,
            scope,
            project_id,
            limit=limit,
            offset=offset,
            correlation_id=_correlation_id(request),
        )
    return [
        WorkflowRunResponse(
            id=run.id,
            workflow_id=run.workflow_id,
            status=run.status,
            route_name=run.route_name,
            result_sha256=run.result_sha256,
            result=MigrationResult.model_validate(run.result),
            created_at=run.created_at.isoformat(),
        )
        for run in runs
    ]


@router.get(
    "/projects/{project_id}/analyses/{workflow_id}",
    response_model=MigrationResult,
)
def get_project_analysis(
    project_id: UUID,
    workflow_id: str,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> MigrationResult:
    scope, settings = context
    with _connection(settings) as connection:
        run = workspace.get_project_run(
            connection,
            scope,
            project_id,
            workflow_id,
            correlation_id=_correlation_id(request),
        )
    return MigrationResult.model_validate(run.result)


@router.post(
    "/projects/{project_id}/mapping-drafts",
    response_model=MappingDraftResponse,
    status_code=201,
)
def create_mapping_draft(
    project_id: UUID,
    payload: MappingDraftCreateRequest,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> MappingDraftResponse:
    scope, settings = context
    with _connection(settings) as connection:
        draft = workspace.create_mapping_draft(
            connection,
            scope,
            project_id,
            payload.workflow_id,
            correlation_id=_correlation_id(request),
        )
    response = MappingDraftResponse.from_draft(draft)
    response.workflow_id = payload.workflow_id
    return response


@router.get(
    "/projects/{project_id}/mapping-drafts",
    response_model=MappingDraftListResponse,
)
def list_mapping_drafts(
    project_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> MappingDraftListResponse:
    scope, settings = context
    with _connection(settings) as connection:
        drafts, total = workspace.list_mapping_drafts(
            connection,
            scope,
            project_id,
            limit=limit,
            offset=offset,
            correlation_id=_correlation_id(request),
        )
    return MappingDraftListResponse(
        items=[MappingDraftResponse.from_draft(draft) for draft in drafts],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/projects/{project_id}/mapping-drafts/{draft_id}",
    response_model=MappingDraftResponse,
)
def get_mapping_draft(
    project_id: UUID,
    draft_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> MappingDraftResponse:
    scope, settings = context
    with _connection(settings) as connection:
        draft = workspace.get_mapping_draft(
            connection,
            scope,
            project_id,
            draft_id,
            correlation_id=_correlation_id(request),
        )
    return MappingDraftResponse.from_draft(draft)


@router.post(
    "/projects/{project_id}/mapping-drafts/{draft_id}/submit",
    response_model=MappingDraftResponse,
)
def submit_mapping_draft(
    project_id: UUID,
    draft_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> MappingDraftResponse:
    scope, settings = context
    with _connection(settings) as connection:
        draft = workspace.submit_mapping_draft(
            connection,
            scope,
            project_id,
            draft_id,
            correlation_id=_correlation_id(request),
        )
    return MappingDraftResponse.from_draft(draft)


@router.post(
    "/projects/{project_id}/mapping-drafts/{draft_id}/approvals",
    response_model=ApprovalResponse,
    status_code=201,
)
def decide_mapping_draft(
    project_id: UUID,
    draft_id: UUID,
    payload: ApprovalRequest,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> ApprovalResponse:
    scope, settings = context
    with _connection(settings) as connection:
        approval = workspace.decide_mapping_draft(
            connection,
            scope,
            project_id,
            draft_id,
            decision=payload.decision,
            reason=payload.reason,
            artifact_sha256=payload.artifact_sha256,
            correlation_id=_correlation_id(request),
        )
    return ApprovalResponse.from_approval(approval)


@router.get(
    "/projects/{project_id}/audit",
    response_model=AuditEventListResponse,
)
def list_project_audit(
    project_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> AuditEventListResponse:
    scope, settings = context
    with _connection(settings) as connection:
        events, total = workspace.list_project_audit(
            connection,
            scope,
            project_id,
            limit=limit,
            offset=offset,
            correlation_id=_correlation_id(request),
        )
    return AuditEventListResponse(
        items=[
            AuditEventResponse(
                id=event["id"],
                tenant_id=event["tenant_id"],
                project_id=event["project_id"],
                actor_user_id=event["actor_user_id"],
                actor_membership_id=event["actor_membership_id"],
                action=event["action"],
                entity_type=event["entity_type"],
                entity_id=event["entity_id"],
                correlation_id=event["correlation_id"],
                metadata=event["metadata"] or {},
                created_at=event["created_at"].isoformat(),
            )
            for event in events
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/projects/{project_id}/summary",
    response_model=ProjectSummaryResponse,
)
def get_project_summary(
    project_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> ProjectSummaryResponse:
    scope, settings = context
    with _connection(settings) as connection:
        summary = workspace.project_summary(
            connection,
            scope,
            project_id,
            correlation_id=_correlation_id(request),
        )
    return ProjectSummaryResponse(**summary)


@router.get(
    "/projects/{project_id}/grants",
    response_model=ProjectGrantListResponse,
)
def list_project_grants(
    project_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> ProjectGrantListResponse:
    scope, settings = context
    with _connection(settings) as connection:
        rows = workspace.list_project_grants(
            connection,
            scope,
            project_id,
            correlation_id=_correlation_id(request),
        )
    items = [ProjectGrantMemberResponse(**row) for row in rows]
    return ProjectGrantListResponse(items=items, total=len(items))


@router.put(
    "/projects/{project_id}/grants/{membership_id}",
    response_model=ProjectGrantMemberResponse,
)
def assign_project_grant(
    project_id: UUID,
    membership_id: UUID,
    payload: ProjectGrantAssignRequest,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> ProjectGrantMemberResponse:
    scope, settings = context
    with _connection(settings) as connection:
        row = workspace.assign_project_grant(
            connection,
            scope,
            project_id,
            membership_id,
            grant_role=payload.grant_role,
            correlation_id=_correlation_id(request),
        )
    return ProjectGrantMemberResponse(**row)


@router.post(
    "/projects/{project_id}/archive",
    response_model=ProjectResponse,
)
def archive_project(
    project_id: UUID,
    request: Request,
    payload: ProjectLifecycleRequest,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> ProjectResponse:
    scope, settings = context
    with _connection(settings) as connection:
        project = workspace.archive_project(
            connection,
            scope,
            project_id,
            reason=payload.reason,
            correlation_id=_correlation_id(request),
        )
    return ProjectResponse.from_project(project)


@router.post(
    "/projects/{project_id}/reopen",
    response_model=ProjectResponse,
)
def reopen_project(
    project_id: UUID,
    request: Request,
    payload: ProjectLifecycleRequest,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> ProjectResponse:
    scope, settings = context
    with _connection(settings) as connection:
        project = workspace.reopen_project(
            connection,
            scope,
            project_id,
            reason=payload.reason,
            correlation_id=_correlation_id(request),
        )
    return ProjectResponse.from_project(project)
