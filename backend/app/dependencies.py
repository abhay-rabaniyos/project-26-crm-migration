from __future__ import annotations

import psycopg
from fastapi import Request

from app.config import Settings, load_settings
from app.db.connection import open_connection
from app.errors import ApiError
from app.identity.development import (
    DEV_IDENTITY_HEADER,
    ensure_synthetic_identity_mode,
    resolve_development_identity,
)
from app.scope.context import ScopeContext


def require_legacy_synthetic_demo() -> None:
    settings = load_settings()
    if not settings.legacy_synthetic_demo_enabled:
        raise ApiError(
            403,
            "LEGACY_SYNTHETIC_DEMO_DISABLED",
            "Legacy anonymous demonstration endpoints are disabled.",
        )


def require_project_scope(request: Request) -> tuple[ScopeContext, Settings]:
    settings = load_settings()
    subject = request.headers.get(DEV_IDENTITY_HEADER)
    ensure_synthetic_identity_mode(subject, settings=settings)
    if not settings.database_url:
        raise ApiError(
            503,
            "DATABASE_NOT_CONFIGURED",
            "Database connection is not configured.",
        )
    try:
        with open_connection(settings.database_url) as connection:
            identity = resolve_development_identity(
                connection,
                subject,
                settings=settings,
            )
    except psycopg.OperationalError as exc:
        raise ApiError(
            503,
            "DATABASE_UNAVAILABLE",
            "Database connection is not available.",
        ) from exc
    return ScopeContext.from_identity(identity), settings
