from __future__ import annotations

from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from app.errors import ApiError
from app.models.schemas import MigrationRequest, MigrationResult
from app.repositories.audit import insert_audit_event, record_audit_event
from app.repositories.projects import Project, ProjectRepository
from app.repositories.workflows import (
    AuditRepository,
    MappingDraft,
    WorkflowRepository,
    WorkflowRun,
)
from app.scope.context import ScopeContext
from app.services.advisory import run_advisory_analysis
from app.services.project_access import require_project_access


def _audit(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    action: str,
    entity_type: str,
    entity_id: UUID | None,
    correlation_id: str | None,
    metadata: dict | None = None,
) -> None:
    insert_audit_event(
        connection,
        tenant_id=scope.tenant_id,
        project_id=project_id,
        actor_user_id=scope.user_id,
        actor_membership_id=scope.membership_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        correlation_id=correlation_id,
        metadata=metadata or {},
    )


def _audit_denied_after_rollback(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    attempted_action: str,
    reason_code: str,
    correlation_id: str | None,
    entity_type: str = "PROJECT",
    entity_id: UUID | None = None,
) -> None:
    record_audit_event(
        connection,
        tenant_id=scope.tenant_id,
        project_id=project_id,
        actor_user_id=scope.user_id,
        actor_membership_id=scope.membership_id,
        action="PROJECT_ACTION_DENIED",
        entity_type=entity_type,
        entity_id=entity_id or project_id,
        correlation_id=correlation_id,
        metadata={
            "attempted_action": attempted_action,
            "reason_code": reason_code,
        },
    )


def _lock_active_project(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
) -> None:
    """Serialise new work with archive/reopen and reject archived projects."""
    row = connection.execute(
        """
        SELECT status
        FROM projects
        WHERE tenant_id = %s AND id = %s
        FOR SHARE
        """,
        (scope.tenant_id, project_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "Project was not found.")
    if row["status"] != "ACTIVE":
        raise ApiError(
            409,
            "PROJECT_ARCHIVED",
            "The project is archived; new work is blocked.",
        )


def analyze_project_request(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    request: MigrationRequest,
    *,
    correlation_id: str | None = None,
) -> MigrationResult:
    """Run the accepted advisory graph and persist scoped evidence."""
    require_project_access(
        connection,
        scope,
        project_id,
        action="ANALYSIS_CREATE",
        allowed_roles={"ANALYST"},
        require_active=True,
        correlation_id=correlation_id,
    )
    result = run_advisory_analysis(request, record_legacy_audit=False)
    try:
        with connection.transaction():
            _lock_active_project(connection, scope, project_id)
            run = WorkflowRepository(connection).create_run(
                scope,
                project_id,
                result,
                source_schema_name=request.source_schema.name,
                destination_schema_name=request.destination_schema.name,
            )
            _audit(
                connection,
                scope,
                project_id,
                action="ADVISORY_ANALYSIS_RECORDED",
                entity_type="WORKFLOW_RUN",
                entity_id=run.id,
                correlation_id=correlation_id,
                metadata={
                    "workflow_id": result.workflow_id,
                    "status": result.status,
                    "route_name": result.route.route_name,
                    "mapping_count": len(result.mappings),
                    "llm_used": result.llm_trace.llm_used,
                    "llm_status": result.llm_trace.status,
                    "result_sha256": run.result_sha256,
                },
            )
    except ApiError as exc:
        if exc.code == "PROJECT_ARCHIVED":
            _audit_denied_after_rollback(
                connection,
                scope,
                project_id,
                attempted_action="ANALYSIS_CREATE",
                reason_code="PROJECT_ARCHIVED",
                correlation_id=correlation_id,
            )
        raise
    return result


def list_project_runs(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    limit: int,
    offset: int,
    correlation_id: str | None = None,
) -> tuple[list[WorkflowRun], int]:
    require_project_access(
        connection,
        scope,
        project_id,
        action="ANALYSIS_LIST",
        correlation_id=correlation_id,
    )
    return WorkflowRepository(connection).list_runs_for_project(
        scope,
        project_id,
        limit=limit,
        offset=offset,
    )


def get_project_run(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    workflow_id: str,
    *,
    correlation_id: str | None = None,
) -> WorkflowRun:
    require_project_access(
        connection,
        scope,
        project_id,
        action="ANALYSIS_READ",
        correlation_id=correlation_id,
    )
    run = WorkflowRepository(connection).get_run(scope, project_id, workflow_id)
    if run is None:
        raise ApiError(404, "WORKFLOW_RUN_NOT_FOUND", "Workflow run was not found.")
    return run


def create_mapping_draft(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    workflow_id: str,
    *,
    correlation_id: str | None = None,
) -> MappingDraft:
    require_project_access(
        connection,
        scope,
        project_id,
        action="MAPPING_DRAFT_CREATE",
        allowed_roles={"ANALYST"},
        require_active=True,
        correlation_id=correlation_id,
    )
    repository = WorkflowRepository(connection)
    try:
        with connection.transaction():
            _lock_active_project(connection, scope, project_id)
            run = repository.get_run(scope, project_id, workflow_id)
            if run is None:
                raise ApiError(
                    404,
                    "WORKFLOW_RUN_NOT_FOUND",
                    "Workflow run was not found.",
                )
            draft = repository.create_draft(scope, project_id, run)
            _audit(
                connection,
                scope,
                project_id,
                action="MAPPING_DRAFT_CREATED",
                entity_type="MAPPING_DRAFT",
                entity_id=draft.id,
                correlation_id=correlation_id,
                metadata={
                    "workflow_id": workflow_id,
                    "artifact_sha256": draft.artifact_sha256,
                    "status": draft.status,
                },
            )
    except ApiError as exc:
        if exc.code == "PROJECT_ARCHIVED":
            _audit_denied_after_rollback(
                connection,
                scope,
                project_id,
                attempted_action="MAPPING_DRAFT_CREATE",
                reason_code="PROJECT_ARCHIVED",
                correlation_id=correlation_id,
            )
        raise
    return draft


def list_mapping_drafts(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    limit: int,
    offset: int,
    correlation_id: str | None = None,
) -> tuple[list[MappingDraft], int]:
    require_project_access(
        connection,
        scope,
        project_id,
        action="MAPPING_DRAFT_LIST",
        correlation_id=correlation_id,
    )
    return WorkflowRepository(connection).list_drafts_for_project(
        scope,
        project_id,
        limit=limit,
        offset=offset,
    )


def get_mapping_draft(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    draft_id: UUID,
    *,
    correlation_id: str | None = None,
) -> MappingDraft:
    require_project_access(
        connection,
        scope,
        project_id,
        action="MAPPING_DRAFT_READ",
        correlation_id=correlation_id,
    )
    draft = WorkflowRepository(connection).get_draft(scope, project_id, draft_id)
    if draft is None:
        raise ApiError(404, "MAPPING_DRAFT_NOT_FOUND", "Mapping draft was not found.")
    return draft


def submit_mapping_draft(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    draft_id: UUID,
    *,
    correlation_id: str | None = None,
) -> MappingDraft:
    """Author submits their DRAFT mapping draft for independent review."""
    require_project_access(
        connection,
        scope,
        project_id,
        action="MAPPING_DRAFT_SUBMIT",
        allowed_roles={"ANALYST"},
        require_active=True,
        correlation_id=correlation_id,
    )
    repository = WorkflowRepository(connection)
    denied_reason: str | None = None
    try:
        with connection.transaction():
            _lock_active_project(connection, scope, project_id)
            draft = repository.get_draft(
                scope,
                project_id,
                draft_id,
                for_update=True,
            )
            if draft is None:
                raise ApiError(
                    404,
                    "MAPPING_DRAFT_NOT_FOUND",
                    "Mapping draft was not found.",
                )
            if draft.author_user_id != scope.user_id:
                denied_reason = "MAPPING_DRAFT_NOT_AUTHOR"
                raise ApiError(
                    403,
                    "MAPPING_DRAFT_NOT_AUTHOR",
                    "Only the draft author can submit it for review.",
                )
            if draft.status == "IN_REVIEW":
                denied_reason = "MAPPING_ALREADY_SUBMITTED"
                raise ApiError(
                    409,
                    "MAPPING_ALREADY_SUBMITTED",
                    "The mapping draft is already submitted for review.",
                )
            if draft.status in ("APPROVED", "REJECTED"):
                denied_reason = "MAPPING_ALREADY_DECIDED"
                raise ApiError(
                    409,
                    "MAPPING_ALREADY_DECIDED",
                    "The mapping draft already has a final decision.",
                )
            submitted = repository.set_draft_status(
                scope,
                project_id,
                draft_id,
                "IN_REVIEW",
            )
            _audit(
                connection,
                scope,
                project_id,
                action="MAPPING_DRAFT_SUBMITTED",
                entity_type="MAPPING_DRAFT",
                entity_id=draft_id,
                correlation_id=correlation_id,
                metadata={
                    "draft_id": draft_id,
                    "artifact_sha256": submitted.artifact_sha256,
                    "status": submitted.status,
                    "author_user_id": submitted.author_user_id,
                },
            )
            return submitted
    except ApiError as exc:
        if denied_reason is None and exc.code == "PROJECT_ARCHIVED":
            denied_reason = "PROJECT_ARCHIVED"
        if denied_reason is not None:
            record_audit_event(
                connection,
                tenant_id=scope.tenant_id,
                project_id=project_id,
                actor_user_id=scope.user_id,
                actor_membership_id=scope.membership_id,
                action="MAPPING_SUBMISSION_DENIED",
                entity_type="MAPPING_DRAFT",
                entity_id=draft_id,
                correlation_id=correlation_id,
                metadata={"reason_code": denied_reason},
            )
        raise


def decide_mapping_draft(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    draft_id: UUID,
    *,
    decision: str,
    reason: str,
    artifact_sha256: str,
    correlation_id: str | None = None,
):
    """Reviewer decision bound to the exact draft artifact and active project."""
    require_project_access(
        connection,
        scope,
        project_id,
        action="MAPPING_APPROVAL_DECIDE",
        allowed_roles={"REVIEWER"},
        require_active=True,
        correlation_id=correlation_id,
    )
    repository = WorkflowRepository(connection)
    denied_reason: str | None = None
    try:
        with connection.transaction():
            _lock_active_project(connection, scope, project_id)
            draft = repository.get_draft(
                scope,
                project_id,
                draft_id,
                for_update=True,
            )
            if draft is None:
                raise ApiError(
                    404,
                    "MAPPING_DRAFT_NOT_FOUND",
                    "Mapping draft was not found.",
                )
            if draft.author_user_id == scope.user_id:
                denied_reason = "SELF_APPROVAL_FORBIDDEN"
                raise ApiError(
                    403,
                    "SELF_APPROVAL_FORBIDDEN",
                    "A reviewer cannot decide on their own mapping draft.",
                )
            if draft.status == "DRAFT":
                denied_reason = "MAPPING_NOT_IN_REVIEW"
                raise ApiError(
                    409,
                    "MAPPING_NOT_IN_REVIEW",
                    "The mapping draft must be submitted for review before a decision.",
                )
            if draft.status != "IN_REVIEW":
                denied_reason = "MAPPING_ALREADY_DECIDED"
                raise ApiError(
                    409,
                    "MAPPING_ALREADY_DECIDED",
                    "The mapping draft already has a final decision.",
                )
            if draft.artifact_sha256 != artifact_sha256:
                denied_reason = "STALE_MAPPING_ARTIFACT"
                raise ApiError(
                    409,
                    "STALE_MAPPING_ARTIFACT",
                    "The approval must reference the current mapping artifact digest.",
                )

            approval = repository.create_approval(
                scope,
                project_id,
                draft,
                decision=decision,
                reason=reason,
            )
            repository.set_draft_status(
                scope,
                project_id,
                draft_id,
                decision,
            )
            _audit(
                connection,
                scope,
                project_id,
                action=(
                    "MAPPING_APPROVED"
                    if decision == "APPROVED"
                    else "MAPPING_REJECTED"
                ),
                entity_type="APPROVAL",
                entity_id=approval.id,
                correlation_id=correlation_id,
                metadata={
                    "draft_id": draft_id,
                    "decision": decision,
                    "artifact_sha256": approval.artifact_sha256,
                    "reason": reason,
                    "author_user_id": draft.author_user_id,
                    "approver_user_id": scope.user_id,
                },
            )
            return approval
    except ApiError as exc:
        if denied_reason is None and exc.code == "PROJECT_ARCHIVED":
            denied_reason = "PROJECT_ARCHIVED"
        if denied_reason is not None:
            record_audit_event(
                connection,
                tenant_id=scope.tenant_id,
                project_id=project_id,
                actor_user_id=scope.user_id,
                actor_membership_id=scope.membership_id,
                action="MAPPING_APPROVAL_DENIED",
                entity_type="MAPPING_DRAFT",
                entity_id=draft_id,
                correlation_id=correlation_id,
                metadata={"reason_code": denied_reason},
            )
        raise


def list_project_audit(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    limit: int,
    offset: int,
    correlation_id: str | None = None,
) -> tuple[list[dict], int]:
    require_project_access(
        connection,
        scope,
        project_id,
        action="AUDIT_READ",
        correlation_id=correlation_id,
    )
    return AuditRepository(connection).list_for_project(
        scope,
        project_id,
        limit=limit,
        offset=offset,
    )


def project_summary(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    correlation_id: str | None = None,
) -> dict:
    access = require_project_access(
        connection,
        scope,
        project_id,
        action="PROJECT_SUMMARY_READ",
        correlation_id=correlation_id,
    )
    from app.repositories.workflows import ProjectSummaryRepository

    counts = ProjectSummaryRepository(connection).summary(scope, project_id)
    return {
        "project_id": project_id,
        "status": access.project_status,
        **counts,
    }


def _lock_project_status(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
) -> dict | None:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT id, tenant_id, external_id, name, status, version,
                   created_by_membership_id, created_at, updated_at,
                   archived_at, archived_by_membership_id, archive_reason
            FROM projects
            WHERE tenant_id = %s AND id = %s
            FOR UPDATE
            """,
            (scope.tenant_id, project_id),
        )
        return cursor.fetchone()


def _require_tenant_admin_for_grants(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    action: str,
    correlation_id: str | None,
) -> None:
    """Grant administration is a tenant ADMIN membership capability.

    The tenant ADMIN membership can assign project grants without holding a
    grant on the project. Project evidence actions still require an explicit
    project grant and ADMIN never bypasses that rule.
    """
    project = connection.execute(
        """
        SELECT id
        FROM projects
        WHERE tenant_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id),
    ).fetchone()
    if project is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "Project was not found.")
    membership = connection.execute(
        """
        SELECT role, status, user_id
        FROM memberships
        WHERE tenant_id = %s AND id = %s
        """,
        (scope.tenant_id, scope.membership_id),
    ).fetchone()
    if (
        membership is None
        or membership["user_id"] != scope.user_id
        or membership["role"] != scope.role
    ):
        raise ApiError(
            403,
            "IDENTITY_MEMBERSHIP_MISMATCH",
            "The resolved identity does not match the supplied membership.",
        )
    if membership["status"] != "ACTIVE":
        raise ApiError(403, "MEMBERSHIP_DISABLED", "The membership is disabled.")
    if membership["role"] != "ADMIN":
        _audit_denied_after_rollback(
            connection,
            scope,
            project_id,
            attempted_action=action,
            reason_code="ROLE_NOT_ALLOWED",
            correlation_id=correlation_id,
        )
        raise ApiError(
            403,
            "ROLE_NOT_ALLOWED",
            "Only an ADMIN membership can manage project grants.",
        )


def list_project_grants(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    correlation_id: str | None = None,
) -> list[dict]:
    """List tenant memberships and their grant on the project.

    Requires an active ADMIN membership in the project tenant.
    """
    _require_tenant_admin_for_grants(
        connection,
        scope,
        project_id,
        action="PROJECT_GRANT_LIST",
        correlation_id=correlation_id,
    )
    rows = connection.execute(
        """
        SELECT
            m.id AS membership_id,
            m.user_id AS user_id,
            u.subject AS subject,
            u.display_name AS display_name,
            m.role AS membership_role,
            m.status AS membership_status,
            g.grant_role AS grant_role
        FROM memberships m
        JOIN users u ON u.id = m.user_id
        LEFT JOIN project_grants g
            ON g.tenant_id = m.tenant_id
            AND g.project_id = %s
            AND g.membership_id = m.id
        WHERE m.tenant_id = %s
        ORDER BY u.display_name, m.id
        """,
        (project_id, scope.tenant_id),
    ).fetchall()
    return [dict(row) for row in rows]


def assign_project_grant(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    membership_id: UUID,
    *,
    grant_role: str,
    correlation_id: str | None = None,
) -> dict:
    """Create or update explicit project grant for a tenant membership.

    Requires an active ADMIN membership in the project tenant.
    """
    _require_tenant_admin_for_grants(
        connection,
        scope,
        project_id,
        action="PROJECT_GRANT_ASSIGN",
        correlation_id=correlation_id,
    )
    membership = connection.execute(
        """
        SELECT m.id, m.user_id, m.role, m.status, u.subject, u.display_name
        FROM memberships m
        JOIN users u ON u.id = m.user_id
        WHERE m.tenant_id = %s AND m.id = %s
        """,
        (scope.tenant_id, membership_id),
    ).fetchone()
    if membership is None:
        raise ApiError(
            404,
            "MEMBERSHIP_NOT_FOUND",
            "Membership was not found in this tenant.",
        )
    if membership["status"] != "ACTIVE":
        raise ApiError(403, "MEMBERSHIP_DISABLED", "The membership is disabled.")

    with connection.transaction():
        existing = connection.execute(
            """
            SELECT id, grant_role
            FROM project_grants
            WHERE tenant_id = %s AND project_id = %s AND membership_id = %s
            FOR UPDATE
            """,
            (scope.tenant_id, project_id, membership_id),
        ).fetchone()
        if existing is None:
            connection.execute(
                """
                INSERT INTO project_grants (
                    tenant_id, project_id, membership_id, grant_role
                )
                VALUES (%s, %s, %s, %s)
                """,
                (scope.tenant_id, project_id, membership_id, grant_role),
            )
            previous_role = None
            action = "PROJECT_GRANT_ASSIGNED"
        else:
            connection.execute(
                """
                UPDATE project_grants
                SET grant_role = %s, updated_at = now()
                WHERE tenant_id = %s AND project_id = %s AND membership_id = %s
                """,
                (grant_role, scope.tenant_id, project_id, membership_id),
            )
            previous_role = existing["grant_role"]
            action = "PROJECT_GRANT_UPDATED"
        _audit(
            connection,
            scope,
            project_id,
            action=action,
            entity_type="PROJECT_GRANT",
            entity_id=membership_id,
            correlation_id=correlation_id,
            metadata={
                "membership_id": membership_id,
                "user_subject": membership["subject"],
                "membership_role": membership["role"],
                "previous_grant_role": previous_role,
                "grant_role": grant_role,
            },
        )
    return {
        "membership_id": membership["id"],
        "user_id": membership["user_id"],
        "subject": membership["subject"],
        "display_name": membership["display_name"],
        "membership_role": membership["role"],
        "membership_status": membership["status"],
        "grant_role": grant_role,
    }


def archive_project(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    reason: str,
    correlation_id: str | None = None,
) -> Project:
    """Archive requires an explicit ADMIN project assignment and a reason."""
    if not reason.strip():
        raise ApiError(
            422,
            "LIFECYCLE_REASON_REQUIRED",
            "A lifecycle reason is required.",
        )
    require_project_access(
        connection,
        scope,
        project_id,
        action="PROJECT_ARCHIVE",
        allowed_roles={"ADMIN"},
        correlation_id=correlation_id,
    )
    try:
        with connection.transaction():
            row = _lock_project_status(connection, scope, project_id)
            if row is None:
                raise ApiError(404, "PROJECT_NOT_FOUND", "Project was not found.")
            if row["status"] != "ACTIVE":
                raise ApiError(
                    409,
                    "PROJECT_NOT_ACTIVE",
                    "Only an active project can be archived.",
                )
            updated = connection.execute(
                """
                UPDATE projects
                SET status = 'ARCHIVED',
                    archived_at = now(),
                    archived_by_membership_id = %s,
                    archive_reason = %s,
                    updated_at = now(),
                    version = version + 1
                WHERE tenant_id = %s AND id = %s
                RETURNING id, tenant_id, external_id, name, status, version,
                          created_by_membership_id, created_at, updated_at,
                          archived_at, archived_by_membership_id, archive_reason
                """,
                (scope.membership_id, reason, scope.tenant_id, project_id),
            ).fetchone()
            project = Project.from_row(updated)
            _audit(
                connection,
                scope,
                project_id,
                action="PROJECT_ARCHIVED",
                entity_type="PROJECT",
                entity_id=project_id,
                correlation_id=correlation_id,
                metadata={
                    "previous_status": "ACTIVE",
                    "status": "ARCHIVED",
                    "version": project.version,
                    "reason": reason,
                },
            )
            return project
    except psycopg.errors.RaiseException:
        raise
    except ApiError:
        raise


def reopen_project(
    connection: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    reason: str,
    correlation_id: str | None = None,
) -> Project:
    """Reopen requires an explicit ADMIN project assignment and a reason."""
    if not reason.strip():
        raise ApiError(
            422,
            "LIFECYCLE_REASON_REQUIRED",
            "A lifecycle reason is required.",
        )
    require_project_access(
        connection,
        scope,
        project_id,
        action="PROJECT_REOPEN",
        allowed_roles={"ADMIN"},
        correlation_id=correlation_id,
    )
    with connection.transaction():
        row = _lock_project_status(connection, scope, project_id)
        if row is None:
            raise ApiError(404, "PROJECT_NOT_FOUND", "Project was not found.")
        if row["status"] != "ARCHIVED":
            raise ApiError(
                409,
                "PROJECT_NOT_ARCHIVED",
                "Only an archived project can be reopened.",
            )
        updated = connection.execute(
            """
            UPDATE projects
            SET status = 'ACTIVE',
                archived_at = NULL,
                archived_by_membership_id = NULL,
                archive_reason = NULL,
                updated_at = now(),
                version = version + 1
            WHERE tenant_id = %s AND id = %s
            RETURNING id, tenant_id, external_id, name, status, version,
                      created_by_membership_id, created_at, updated_at,
                      archived_at, archived_by_membership_id, archive_reason
            """,
            (scope.tenant_id, project_id),
        ).fetchone()
        project = Project.from_row(updated)
        _audit(
            connection,
            scope,
            project_id,
            action="PROJECT_REOPENED",
            entity_type="PROJECT",
            entity_id=project_id,
            correlation_id=correlation_id,
            metadata={
                "previous_status": "ARCHIVED",
                "status": "ACTIVE",
                "version": project.version,
                "reason": reason,
            },
        )
        return project
