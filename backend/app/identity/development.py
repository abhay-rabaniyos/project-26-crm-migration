from __future__ import annotations

import psycopg
from psycopg.rows import dict_row

from app.config import Settings, load_settings
from app.errors import ApiError
from app.scope.context import DevelopmentIdentity

DEV_IDENTITY_HEADER = "X-Synthetic-User-Subject"


def ensure_synthetic_identity_mode(
    subject: str | None,
    *,
    settings: Settings | None = None,
) -> None:
    """Fail closed before any database work when identity mode is not allowed."""
    current = settings or load_settings()
    normalized_subject = (subject or "").strip()
    if current.synthetic_identity_enabled:
        return
    if normalized_subject:
        raise ApiError(
            403,
            "SYNTHETIC_IDENTITY_DISABLED",
            "Synthetic development identity is disabled in this environment.",
        )
    raise ApiError(
        401,
        "AUTHENTICATION_REQUIRED",
        "Authentication is required. Production authentication is not implemented.",
    )


def resolve_development_identity(
    connection: psycopg.Connection,
    subject: str | None,
    *,
    settings: Settings | None = None,
) -> DevelopmentIdentity:
    """Resolve an explicitly enabled development-only synthetic identity.

    The caller-supplied header is never accepted as production authentication.
    Outside an explicit development environment the request fails closed.
    """
    current = settings or load_settings()
    normalized_subject = (subject or "").strip()
    ensure_synthetic_identity_mode(normalized_subject, settings=current)

    if not normalized_subject:
        raise ApiError(
            401,
            "AUTHENTICATION_REQUIRED",
            "The development synthetic identity header is required.",
        )

    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            "SELECT id, subject FROM users WHERE subject = %s",
            (normalized_subject,),
        )
        user = cursor.fetchone()
        if user is None:
            raise ApiError(401, "IDENTITY_NOT_FOUND", "Identity was not found.")

        cursor.execute(
            """
            SELECT
                m.id AS membership_id,
                m.tenant_id AS tenant_id,
                m.role AS role,
                m.status AS membership_status,
                t.status AS tenant_status
            FROM memberships m
            JOIN tenants t ON t.id = m.tenant_id
            WHERE m.user_id = %s
            ORDER BY m.created_at, m.id
            """,
            (user["id"],),
        )
        memberships = cursor.fetchall()

    if not memberships:
        raise ApiError(403, "MEMBERSHIP_REQUIRED", "No tenant membership exists.")

    active = [
        row
        for row in memberships
        if row["membership_status"] == "ACTIVE" and row["tenant_status"] == "ACTIVE"
    ]
    if not active:
        if any(row["membership_status"] == "DISABLED" for row in memberships):
            raise ApiError(403, "MEMBERSHIP_DISABLED", "The membership is disabled.")
        raise ApiError(403, "TENANT_DISABLED", "The tenant is disabled.")

    if len(active) > 1:
        raise ApiError(
            403,
            "TENANT_SELECTION_REQUIRED",
            "Multiple active tenant memberships require an explicit selection flow.",
        )

    selected = active[0]
    return DevelopmentIdentity(
        user_id=user["id"],
        subject=user["subject"],
        tenant_id=selected["tenant_id"],
        membership_id=selected["membership_id"],
        role=selected["role"],
    )
