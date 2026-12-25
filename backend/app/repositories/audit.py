from __future__ import annotations

import re
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

SECRET_KEY_MARKERS = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "credential",
    "cookie",
    "private_key",
)

_SECRET_TEXT_PATTERNS = (
    re.compile(
        r"(?i)((?:password|passwd|secret|token|api[_-]?key|authorization|credential)"
        r"\s*[:=]\s*)([^\s,;]+)"
    ),
    re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+"),
)


def _is_secret_key(key: str) -> bool:
    normalized = key.strip().lower().replace("-", "_")
    return any(marker in normalized for marker in SECRET_KEY_MARKERS)


def redact_text(value: str) -> str:
    """Remove common secret forms from free text before audit storage."""
    redacted = value
    for pattern in _SECRET_TEXT_PATTERNS:
        redacted = pattern.sub(
            lambda match: (
                f"{match.group(1)}[REDACTED]"
                if match.lastindex and match.lastindex >= 2
                else "[REDACTED]"
            ),
            redacted,
        )
    return redacted


def sanitize_metadata(value: Any, *, depth: int = 0) -> Any:
    """Recursively remove secret-key values and secret-looking text.

    Audit metadata must contain references, counts and decisions only. This
    defensive pass also protects against accidental caller-supplied values.
    """
    if depth > 6:
        return "[TRUNCATED]"
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)[:200]
            if _is_secret_key(key_text):
                sanitized[key_text] = "[REDACTED]"
            else:
                sanitized[key_text] = sanitize_metadata(item, depth=depth + 1)
        return sanitized
    if isinstance(value, (list, tuple)):
        return [
            sanitize_metadata(item, depth=depth + 1)
            for item in list(value)[:100]
        ]
    if isinstance(value, str):
        return redact_text(value)[:2000]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, UUID):
        return str(value)
    return redact_text(str(value))[:2000]


def insert_audit_event(
    connection: psycopg.Connection,
    *,
    tenant_id: UUID,
    project_id: UUID,
    actor_user_id: UUID,
    actor_membership_id: UUID,
    action: str,
    entity_type: str,
    entity_id: UUID | None = None,
    correlation_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict:
    """Insert one append-only audit event inside the caller's transaction."""
    safe_metadata = sanitize_metadata(metadata or {})
    return connection.execute(
        """
        INSERT INTO audit_events (
            tenant_id,
            project_id,
            actor_user_id,
            actor_membership_id,
            action,
            entity_type,
            entity_id,
            correlation_id,
            metadata
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING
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
        """,
        (
            tenant_id,
            project_id,
            actor_user_id,
            actor_membership_id,
            action,
            entity_type,
            entity_id,
            correlation_id,
            Jsonb(safe_metadata),
        ),
    ).fetchone()


def record_audit_event(
    connection: psycopg.Connection,
    *,
    tenant_id: UUID,
    project_id: UUID,
    actor_user_id: UUID,
    actor_membership_id: UUID,
    action: str,
    entity_type: str,
    entity_id: UUID | None = None,
    correlation_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict:
    """Insert one audit event in its own committed transaction."""
    with connection.transaction():
        return insert_audit_event(
            connection,
            tenant_id=tenant_id,
            project_id=project_id,
            actor_user_id=actor_user_id,
            actor_membership_id=actor_membership_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            correlation_id=correlation_id,
            metadata=metadata,
        )
