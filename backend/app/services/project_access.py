from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from app.errors import ApiError
from app.repositories.audit import record_audit_event
from app.scope.context import ScopeContext


@dataclass(frozen=True)
class ProjectAccess:
    project_id: UUID
    tenant_id: UUID
    project_status: str
    membership_role: str
    grant_role: str


def _audit_denied(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    attempted_action: str,
    reason: str,
    correlation_id: str | None,
) -> None:
    record_audit_event(
        connection,
        tenant_id=scope.tenant_id,
        project_id=project_id,
        actor_user_id=scope.user_id,
        actor_membership_id=scope.membership_id,
        action="PROJECT_ACTION_DENIED",
        entity_type="PROJECT",
        entity_id=project_id,
        correlation_id=correlation_id,
        metadata={
            "attempted_action": attempted_action,
            "reason_code": reason,
        },
    )


def require_project_access(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    action: str,
    allowed_roles: set[str] | None = None,
    require_active: bool = False,
    correlation_id: str | None = None,
) -> ProjectAccess:
    """Resolve an explicit project grant before any project action.

    Every project role, including ADMIN, needs an explicit project assignment.
    A missing grant is denied by default. Denied attempts are recorded in the
    append-only audit history when the tenant-scoped project exists.
    """
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT id, status
            FROM projects
            WHERE tenant_id = %s AND id = %s
            """,
            (scope.tenant_id, project_id),
        )
        project = cursor.fetchone()
    if project is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "Project was not found.")

    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT
                m.user_id AS membership_user_id,
                m.role AS membership_role,
                m.status AS membership_status,
                g.grant_role AS grant_role
            FROM memberships m
            LEFT JOIN project_grants g
                ON g.tenant_id = m.tenant_id
                AND g.project_id = %s
                AND g.membership_id = m.id
            WHERE m.tenant_id = %s AND m.id = %s
            """,
            (project_id, scope.tenant_id, scope.membership_id),
        )
        row = cursor.fetchone()

    if row is None:
        raise ApiError(403, "MEMBERSHIP_DISABLED", "The membership is disabled.")

    if (
        row["membership_user_id"] != scope.user_id
        or row["membership_role"] != scope.role
    ):
        raise ApiError(
            403,
            "IDENTITY_MEMBERSHIP_MISMATCH",
            "The resolved identity does not match the supplied membership.",
        )

    if row["membership_status"] != "ACTIVE":
        raise ApiError(403, "MEMBERSHIP_DISABLED", "The membership is disabled.")

    if row["grant_role"] is None:
        _audit_denied(
            connection,
            scope,
            project_id,
            attempted_action=action,
            reason="PROJECT_ASSIGNMENT_REQUIRED",
            correlation_id=correlation_id,
        )
        raise ApiError(
            403,
            "PROJECT_ASSIGNMENT_REQUIRED",
            "An explicit project assignment is required for this action.",
        )

    membership_role = row["membership_role"]
    grant_role = row["grant_role"]
    if allowed_roles is not None and (
        membership_role not in allowed_roles or grant_role not in allowed_roles
    ):
        _audit_denied(
            connection,
            scope,
            project_id,
            attempted_action=action,
            reason="ROLE_NOT_ALLOWED",
            correlation_id=correlation_id,
        )
        raise ApiError(
            403,
            "ROLE_NOT_ALLOWED",
            "The resolved project role is not allowed for this action.",
        )

    if require_active and project["status"] != "ACTIVE":
        _audit_denied(
            connection,
            scope,
            project_id,
            attempted_action=action,
            reason="PROJECT_ARCHIVED",
            correlation_id=correlation_id,
        )
        raise ApiError(
            409,
            "PROJECT_ARCHIVED",
            "The project is archived; new work is blocked.",
        )

    return ProjectAccess(
        project_id=project["id"],
        tenant_id=scope.tenant_id,
        project_status=project["status"],
        membership_role=membership_role,
        grant_role=grant_role,
    )
