from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import psycopg

from app.errors import ProjectExternalIdConflict
from app.scope.context import ScopeContext

PROJECT_COLUMNS = """
    id,
    tenant_id,
    external_id,
    name,
    status,
    version,
    created_by_membership_id,
    created_at,
    updated_at,
    archived_at,
    archived_by_membership_id,
    archive_reason
"""


@dataclass(frozen=True)
class Project:
    id: UUID
    tenant_id: UUID
    external_id: str
    name: str
    status: str
    version: int
    created_by_membership_id: UUID | None
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None = None
    archived_by_membership_id: UUID | None = None
    archive_reason: str | None = None

    @classmethod
    def from_row(cls, row: dict) -> "Project":
        return cls(
            id=row["id"],
            tenant_id=row["tenant_id"],
            external_id=row["external_id"],
            name=row["name"],
            status=row["status"],
            version=row["version"],
            created_by_membership_id=row["created_by_membership_id"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            archived_at=row.get("archived_at"),
            archived_by_membership_id=row.get("archived_by_membership_id"),
            archive_reason=row.get("archive_reason"),
        )


@dataclass(frozen=True)
class ProjectGrant:
    id: UUID
    tenant_id: UUID
    project_id: UUID
    membership_id: UUID
    grant_role: str
    created_at: datetime
    updated_at: datetime


class ProjectRepository:
    """Tenant-scoped project queries with explicit tenant predicates."""

    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection

    def list_for_scope(
        self,
        scope: ScopeContext,
        *,
        limit: int,
        offset: int,
    ) -> tuple[list[Project], int]:
        with self._connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) AS total FROM projects WHERE tenant_id = %s",
                (scope.tenant_id,),
            )
            total = cursor.fetchone()["total"]
            cursor.execute(
                f"""
                SELECT {PROJECT_COLUMNS}
                FROM projects
                WHERE tenant_id = %s
                ORDER BY created_at, id
                LIMIT %s OFFSET %s
                """,
                (scope.tenant_id, limit, offset),
            )
            rows = cursor.fetchall()
        return [Project.from_row(row) for row in rows], int(total)

    def get_for_scope(
        self,
        scope: ScopeContext,
        project_id: UUID,
    ) -> Project | None:
        with self._connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT {PROJECT_COLUMNS}
                FROM projects
                WHERE tenant_id = %s AND id = %s
                """,
                (scope.tenant_id, project_id),
            )
            row = cursor.fetchone()
        return Project.from_row(row) if row else None

    def create(
        self,
        scope: ScopeContext,
        *,
        external_id: str,
        name: str,
    ) -> Project:
        try:
            with self._connection.transaction():
                row = self._connection.execute(
                    f"""
                    INSERT INTO projects (
                        tenant_id,
                        external_id,
                        name,
                        created_by_membership_id
                    )
                    VALUES (%s, %s, %s, %s)
                    RETURNING {PROJECT_COLUMNS}
                    """,
                    (scope.tenant_id, external_id, name, scope.membership_id),
                ).fetchone()
        except psycopg.errors.UniqueViolation as exc:
            if exc.diag.constraint_name == "projects_tenant_external_id_key":
                raise ProjectExternalIdConflict(
                    "A project with this external ID already exists in the tenant."
                ) from exc
            raise
        return Project.from_row(row)


class ProjectGrantRepository:
    """Project-scoped grant queries with explicit tenant and project predicates."""

    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection

    def list_for_membership(self, scope: ScopeContext) -> list[ProjectGrant]:
        with self._connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    id,
                    tenant_id,
                    project_id,
                    membership_id,
                    grant_role,
                    created_at,
                    updated_at
                FROM project_grants
                WHERE tenant_id = %s AND membership_id = %s
                ORDER BY project_id
                """,
                (scope.tenant_id, scope.membership_id),
            )
            rows = cursor.fetchall()
        return [
            ProjectGrant(
                id=row["id"],
                tenant_id=row["tenant_id"],
                project_id=row["project_id"],
                membership_id=row["membership_id"],
                grant_role=row["grant_role"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    def list_for_project(
        self,
        scope: ScopeContext,
        project_id: UUID,
    ) -> list[ProjectGrant]:
        with self._connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    id,
                    tenant_id,
                    project_id,
                    membership_id,
                    grant_role,
                    created_at,
                    updated_at
                FROM project_grants
                WHERE tenant_id = %s AND project_id = %s
                ORDER BY created_at, id
                """,
                (scope.tenant_id, project_id),
            )
            rows = cursor.fetchall()
        return [
            ProjectGrant(
                id=row["id"],
                tenant_id=row["tenant_id"],
                project_id=row["project_id"],
                membership_id=row["membership_id"],
                grant_role=row["grant_role"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )
            for row in rows
        ]
