from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.config import Settings
from app.db.connection import open_connection
from app.dependencies import require_project_scope
from app.scope.context import ScopeContext
from app.services import review as review_service

router = APIRouter(prefix="/api/v1", tags=["P05 semantic review and approval"])


class SemanticRunRequest(BaseModel):
    pass


class SuggestionDecisionRequest(BaseModel):
    decision: str = Field(min_length=1, max_length=20)
    reason: str | None = Field(default=None, max_length=500)


class ApprovalDecisionRequest(BaseModel):
    decision: str = Field(min_length=1, max_length=20)
    reason: str | None = Field(default=None, max_length=500)
    expected_artifact_sha256: str = Field(min_length=64, max_length=64)


def _connection(settings: Settings) -> psycopg.Connection:
    assert settings.database_url is not None
    return open_connection(settings.database_url)


def _correlation_id(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None)


@router.post(
    "/projects/{project_id}/mapping-versions/{version_id}/semantic-suggestions",
    status_code=201,
)
def request_semantic_suggestions(
    project_id: UUID,
    version_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return review_service.generate_semantic_suggestions(
            db,
            scope,
            project_id,
            version_id,
            correlation_id=_correlation_id(request),
        )


@router.get("/projects/{project_id}/mapping-versions/{version_id}/semantic-suggestions")
def list_semantic_suggestions(
    project_id: UUID,
    version_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        items = review_service.list_semantic_runs(
            db,
            scope,
            project_id,
            version_id,
            correlation_id=_correlation_id(request),
        )
    return {"mapping_version_id": str(version_id), "items": items, "total": len(items)}


@router.post(
    "/projects/{project_id}/semantic-suggestions/{suggestion_id}/decision"
)
def decide_semantic_suggestion(
    project_id: UUID,
    suggestion_id: UUID,
    payload: SuggestionDecisionRequest,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return review_service.decide_semantic_suggestion(
            db,
            scope,
            project_id,
            suggestion_id,
            decision=payload.decision,
            reason=payload.reason,
            correlation_id=_correlation_id(request),
        )


@router.get("/projects/{project_id}/mapping-versions/{version_id}/approval")
def get_mapping_approval_state(
    project_id: UUID,
    version_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return review_service.approval_state(
            db,
            scope,
            project_id,
            version_id,
            correlation_id=_correlation_id(request),
        )


@router.post(
    "/projects/{project_id}/mapping-versions/{version_id}/approvals",
    status_code=201,
)
def record_mapping_approval(
    project_id: UUID,
    version_id: UUID,
    payload: ApprovalDecisionRequest,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return review_service.create_mapping_approval(
            db,
            scope,
            project_id,
            version_id,
            decision=payload.decision,
            reason=payload.reason,
            expected_artifact_sha256=payload.expected_artifact_sha256,
            correlation_id=_correlation_id(request),
        )


@router.get("/projects/{project_id}/mapping-versions/{version_id}/approval-gate")
def check_approval_gate(
    project_id: UUID,
    version_id: UUID,
    request: Request,
    context: tuple[ScopeContext, Settings] = Depends(require_project_scope),
) -> dict[str, Any]:
    scope, settings = context
    with _connection(settings) as db:
        return review_service.require_valid_mapping_approval(
            db,
            scope,
            project_id,
            version_id,
            entry_point="server",
            correlation_id=_correlation_id(request),
        )
