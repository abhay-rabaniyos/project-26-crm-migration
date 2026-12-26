from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from app.models.schemas import MigrationResult
from app.scope.context import ScopeContext


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


WORKFLOW_RUN_COLUMNS = """
    id,
    tenant_id,
    project_id,
    workflow_id,
    requested_by_membership_id,
    source_schema_name,
    destination_schema_name,
    status,
    route_name,
    result_sha256,
    result,
    created_at
"""

MAPPING_DRAFT_COLUMNS = """
    id,
    tenant_id,
    project_id,
    workflow_run_id,
    author_membership_id,
    author_user_id,
    artifact_sha256,
    status,
    created_at,
    updated_at
"""

APPROVAL_COLUMNS = """
    id,
    tenant_id,
    project_id,
    draft_id,
    artifact_sha256,
    author_user_id,
    approver_membership_id,
    approver_user_id,
    decision,
    reason,
    created_at
"""


@dataclass(frozen=True)
class WorkflowRun:
    id: UUID
    tenant_id: UUID
    project_id: UUID
    workflow_id: str
    requested_by_membership_id: UUID
    source_schema_name: str
    destination_schema_name: str
    status: str
    route_name: str
    result_sha256: str
    result: dict[str, Any]
    created_at: datetime

    @classmethod
    def from_row(cls, row: dict) -> "WorkflowRun":
        return cls(
            id=row["id"],
            tenant_id=row["tenant_id"],
            project_id=row["project_id"],
            workflow_id=row["workflow_id"],
            requested_by_membership_id=row["requested_by_membership_id"],
            source_schema_name=row["source_schema_name"],
            destination_schema_name=row["destination_schema_name"],
            status=row["status"],
            route_name=row["route_name"],
            result_sha256=row["result_sha256"],
            result=row["result"],
            created_at=row["created_at"],
        )


@dataclass(frozen=True)
class MappingDraft:
    id: UUID
    tenant_id: UUID
    project_id: UUID
    workflow_run_id: UUID
    author_membership_id: UUID
    author_user_id: UUID
    artifact_sha256: str
    status: str
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_row(cls, row: dict) -> "MappingDraft":
        return cls(
            id=row["id"],
            tenant_id=row["tenant_id"],
            project_id=row["project_id"],
            workflow_run_id=row["workflow_run_id"],
            author_membership_id=row["author_membership_id"],
            author_user_id=row["author_user_id"],
            artifact_sha256=row["artifact_sha256"],
            status=row["status"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )


@dataclass(frozen=True)
class Approval:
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
    created_at: datetime

    @classmethod
    def from_row(cls, row: dict) -> "Approval":
        return cls(
            id=row["id"],
            tenant_id=row["tenant_id"],
            project_id=row["project_id"],
            draft_id=row["draft_id"],
            artifact_sha256=row["artifact_sha256"],
            author_user_id=row["author_user_id"],
            approver_membership_id=row["approver_membership_id"],
            approver_user_id=row["approver_user_id"],
            decision=row["decision"],
            reason=row["reason"],
            created_at=row["created_at"],
        )


class WorkflowRepository:
    """Tenant- and project-scoped advisory workflow evidence."""

    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection

    def create_run(
        self,
        scope: ScopeContext,
        project_id: UUID,
        result: MigrationResult,
        *,
        source_schema_name: str,
        destination_schema_name: str,
    ) -> WorkflowRun:
        payload = result.model_dump(mode="json")
        result_sha256 = sha256_hex(payload)
        row = self._connection.execute(
            f"""
            INSERT INTO workflow_runs (
                tenant_id,
                project_id,
                workflow_id,
                requested_by_membership_id,
                source_schema_name,
                destination_schema_name,
                status,
                route_name,
                result_sha256,
                result
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {WORKFLOW_RUN_COLUMNS}
            """,
            (
                scope.tenant_id,
                project_id,
                result.workflow_id,
                scope.membership_id,
                source_schema_name,
                destination_schema_name,
                result.status,
                result.route.route_name,
                result_sha256,
                Jsonb(payload),
            ),
        ).fetchone()
        return WorkflowRun.from_row(row)

    def list_runs_for_project(
        self,
        scope: ScopeContext,
        project_id: UUID,
        *,
        limit: int,
        offset: int,
    ) -> tuple[list[WorkflowRun], int]:
        with self._connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT COUNT(*) AS total
                FROM workflow_runs
                WHERE tenant_id = %s AND project_id = %s
                """,
                (scope.tenant_id, project_id),
            )
            total = cursor.fetchone()["total"]
            cursor.execute(
                f"""
                SELECT {WORKFLOW_RUN_COLUMNS}
                FROM workflow_runs
                WHERE tenant_id = %s AND project_id = %s
                ORDER BY created_at, id
                LIMIT %s OFFSET %s
                """,
                (scope.tenant_id, project_id, limit, offset),
            )
            rows = cursor.fetchall()
        return [WorkflowRun.from_row(row) for row in rows], int(total)

    def get_run(
        self,
        scope: ScopeContext,
        project_id: UUID,
        workflow_id: str,
    ) -> WorkflowRun | None:
        with self._connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT {WORKFLOW_RUN_COLUMNS}
                FROM workflow_runs
                WHERE tenant_id = %s AND project_id = %s AND workflow_id = %s
                """,
                (scope.tenant_id, project_id, workflow_id),
            )
            row = cursor.fetchone()
        return WorkflowRun.from_row(row) if row else None

    def create_draft(
        self,
        scope: ScopeContext,
        project_id: UUID,
        run: WorkflowRun,
    ) -> MappingDraft:
        artifact = {
            "workflow_id": run.workflow_id,
            "result_sha256": run.result_sha256,
            "status": run.result.get("status"),
            "mappings": run.result.get("mappings"),
            "transformation_plan": run.result.get("transformation_plan"),
            "validation": run.result.get("validation"),
        }
        artifact_sha256 = sha256_hex(artifact)
        row = self._connection.execute(
            f"""
            INSERT INTO mapping_drafts (
                tenant_id,
                project_id,
                workflow_run_id,
                author_membership_id,
                author_user_id,
                artifact_sha256
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING {MAPPING_DRAFT_COLUMNS}
            """,
            (
                scope.tenant_id,
                project_id,
                run.id,
                scope.membership_id,
                scope.user_id,
                artifact_sha256,
            ),
        ).fetchone()
        return MappingDraft.from_row(row)

    def list_drafts_for_project(
        self,
        scope: ScopeContext,
        project_id: UUID,
        *,
        limit: int,
        offset: int,
    ) -> tuple[list[MappingDraft], int]:
        with self._connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT COUNT(*) AS total
                FROM mapping_drafts
                WHERE tenant_id = %s AND project_id = %s
                """,
                (scope.tenant_id, project_id),
            )
            total = cursor.fetchone()["total"]
            cursor.execute(
                f"""
                SELECT {MAPPING_DRAFT_COLUMNS}
                FROM mapping_drafts
                WHERE tenant_id = %s AND project_id = %s
                ORDER BY created_at, id
                LIMIT %s OFFSET %s
                """,
                (scope.tenant_id, project_id, limit, offset),
            )
            rows = cursor.fetchall()
        return [MappingDraft.from_row(row) for row in rows], int(total)

    def get_draft(
        self,
        scope: ScopeContext,
        project_id: UUID,
        draft_id: UUID,
        *,
        for_update: bool = False,
    ) -> MappingDraft | None:
        lock_clause = " FOR UPDATE" if for_update else ""
        with self._connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT {MAPPING_DRAFT_COLUMNS}
                FROM mapping_drafts
                WHERE tenant_id = %s AND project_id = %s AND id = %s
                {lock_clause}
                """,
                (scope.tenant_id, project_id, draft_id),
            )
            row = cursor.fetchone()
        return MappingDraft.from_row(row) if row else None

    def create_approval(
        self,
        scope: ScopeContext,
        project_id: UUID,
        draft: MappingDraft,
        *,
        decision: str,
        reason: str,
    ) -> Approval:
        row = self._connection.execute(
            f"""
            INSERT INTO approvals (
                tenant_id,
                project_id,
                draft_id,
                artifact_sha256,
                author_user_id,
                approver_membership_id,
                approver_user_id,
                decision,
                reason
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {APPROVAL_COLUMNS}
            """,
            (
                scope.tenant_id,
                project_id,
                draft.id,
                draft.artifact_sha256,
                draft.author_user_id,
                scope.membership_id,
                scope.user_id,
                decision,
                reason,
            ),
        ).fetchone()
        return Approval.from_row(row)

    def set_draft_status(
        self,
        scope: ScopeContext,
        project_id: UUID,
        draft_id: UUID,
        status: str,
    ) -> MappingDraft:
        row = self._connection.execute(
            f"""
            UPDATE mapping_drafts
            SET status = %s, updated_at = now()
            WHERE tenant_id = %s AND project_id = %s AND id = %s
            RETURNING {MAPPING_DRAFT_COLUMNS}
            """,
            (status, scope.tenant_id, project_id, draft_id),
        ).fetchone()
        return MappingDraft.from_row(row)

    def get_approval_for_draft(
        self,
        scope: ScopeContext,
        project_id: UUID,
        draft_id: UUID,
    ) -> Approval | None:
        with self._connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT {APPROVAL_COLUMNS}
                FROM approvals
                WHERE tenant_id = %s AND project_id = %s AND draft_id = %s
                """,
                (scope.tenant_id, project_id, draft_id),
            )
            row = cursor.fetchone()
        return Approval.from_row(row) if row else None


class AuditRepository:
    """Tenant- and project-scoped read access to append-only audit events."""

    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection

    def list_for_project(
        self,
        scope: ScopeContext,
        project_id: UUID,
        *,
        limit: int,
        offset: int,
    ) -> tuple[list[dict], int]:
        with self._connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT COUNT(*) AS total
                FROM audit_events
                WHERE tenant_id = %s AND project_id = %s
                """,
                (scope.tenant_id, project_id),
            )
            total = cursor.fetchone()["total"]
            cursor.execute(
                """
                SELECT
                    id,
                    tenant_id,
                    project_id,
                    actor_user_id,
                    actor_membership_id,
                    action,
                    entity_type,
                    entity_id,
                    correlation_id,
                    metadata,
                    created_at
                FROM audit_events
                WHERE tenant_id = %s AND project_id = %s
                ORDER BY created_at, id
                LIMIT %s OFFSET %s
                """,
                (scope.tenant_id, project_id, limit, offset),
            )
            rows = cursor.fetchall()
        return rows, int(total)


class ProjectSummaryRepository:
    """Scoped counts for the minimal project state summary."""

    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection

    def summary(self, scope: ScopeContext, project_id: UUID) -> dict[str, int]:
        row = self._connection.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM workflow_runs
                 WHERE tenant_id = %s AND project_id = %s) AS workflow_run_count,
                (SELECT COUNT(*) FROM mapping_drafts
                 WHERE tenant_id = %s AND project_id = %s) AS mapping_draft_count,
                (SELECT COUNT(*) FROM mapping_drafts
                 WHERE tenant_id = %s AND project_id = %s
                   AND status IN ('DRAFT', 'IN_REVIEW')) AS pending_draft_count,
                (SELECT COUNT(*) FROM mapping_drafts
                 WHERE tenant_id = %s AND project_id = %s
                   AND status = 'APPROVED') AS approved_draft_count,
                (SELECT COUNT(*) FROM mapping_drafts
                 WHERE tenant_id = %s AND project_id = %s
                   AND status = 'REJECTED') AS rejected_draft_count,
                (SELECT COUNT(*) FROM audit_events
                 WHERE tenant_id = %s AND project_id = %s) AS audit_event_count
            """,
            (
                scope.tenant_id,
                project_id,
                scope.tenant_id,
                project_id,
                scope.tenant_id,
                project_id,
                scope.tenant_id,
                project_id,
                scope.tenant_id,
                project_id,
                scope.tenant_id,
                project_id,
            ),
        ).fetchone()
        return {key: int(value) for key, value in row.items()}
