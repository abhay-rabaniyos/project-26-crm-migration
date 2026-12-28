"""P05 semantic suggestion review and immutable mapping approval service.

Suggestions are advisory only. They never change a mapping version, coverage,
validation or readiness. Approval is a separate maker-checker contract bound to
one immutable mapping version, its artifact digest, schema snapshots and policy
versions. Any later change makes the approval stale.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from app.ai.semantic import (
    SEMANTIC_POLICY_VERSION,
    SemanticAdapter,
    SemanticInputRejected,
    SemanticTrace,
    Transport,
    minimize_metadata,
)
from app.errors import ApiError
from app.repositories.audit import insert_audit_event, record_audit_event
from app.scope.context import ScopeContext
from app.services.project_access import require_project_access

VERSION_COLUMNS = """
    id, tenant_id, project_id, mapping_set_id, version, parent_version_id,
    source_connection_id, target_connection_id, source_schema_snapshot_id,
    target_schema_snapshot_id, source_schema_hash, target_schema_hash,
    rules_version, engine_version, score_version, artifact_sha256, artifact,
    created_by_membership_id, created_at
"""

RUN_COLUMNS = """
    id, tenant_id, project_id, mapping_version_id, artifact_sha256, provider,
    model, status, validation_status, fallback_used, duration_ms,
    prompt_sha256, response_sha256, policy_version, provider_version,
    suggestion_count, rejected_count, metadata, created_by_membership_id,
    created_at
"""

SUGGESTION_COLUMNS = """
    id, tenant_id, project_id, run_id, mapping_version_id, target_field,
    source_field, transform, reason, status, decided_by_membership_id,
    decided_by_user_id, decided_at, decision_reason, created_at
"""

APPROVAL_COLUMNS = """
    id, tenant_id, project_id, mapping_set_id, mapping_version_id,
    mapping_version, decision, reason, artifact_sha256,
    source_schema_snapshot_id, target_schema_snapshot_id, source_schema_hash,
    target_schema_hash, rules_version, engine_version, score_version,
    policy_version, author_membership_id, author_user_id,
    reviewer_membership_id, reviewer_user_id, created_at
"""

SUGGESTION_DECISIONS = ("ADOPTED", "REJECTED", "RETURNED")
APPROVAL_DECISIONS = ("APPROVED", "RETURNED")


def _iso(value: Any) -> Any:
    return value.isoformat() if hasattr(value, "isoformat") else value


def _audit(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    *,
    action: str,
    entity_type: str,
    entity_id: UUID | None,
    correlation_id: str | None,
    metadata: dict[str, Any] | None = None,
) -> None:
    insert_audit_event(
        db,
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


def _load_version(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    version_id: UUID,
) -> dict[str, Any]:
    row = db.execute(
        f"""
        SELECT {VERSION_COLUMNS} FROM mapping_versions
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, version_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "MAPPING_VERSION_NOT_FOUND", "Mapping version was not found.")
    return row


def _latest_version_id(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    mapping_set_id: UUID,
) -> UUID:
    row = db.execute(
        """
        SELECT id FROM mapping_versions
        WHERE tenant_id = %s AND project_id = %s AND mapping_set_id = %s
        ORDER BY version DESC
        LIMIT 1
        """,
        (scope.tenant_id, project_id, mapping_set_id),
    ).fetchone()
    return row["id"]


def _author_user_id(
    db: psycopg.Connection,
    scope: ScopeContext,
    membership_id: UUID,
) -> UUID:
    row = db.execute(
        "SELECT user_id FROM memberships WHERE tenant_id = %s AND id = %s",
        (scope.tenant_id, membership_id),
    ).fetchone()
    if row is None:
        raise ApiError(403, "MEMBERSHIP_DISABLED", "The membership is disabled.")
    return row["user_id"]


def _run_dict(row: dict[str, Any], suggestions: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "mapping_version_id": str(row["mapping_version_id"]),
        "artifact_sha256": row["artifact_sha256"],
        "provider": row["provider"],
        "model": row["model"],
        "status": row["status"],
        "validation_status": row["validation_status"],
        "fallback_used": row["fallback_used"],
        "duration_ms": row["duration_ms"],
        "prompt_sha256": row["prompt_sha256"],
        "response_sha256": row["response_sha256"],
        "policy_version": row["policy_version"],
        "provider_version": row["provider_version"],
        "suggestion_count": row["suggestion_count"],
        "rejected_count": row["rejected_count"],
        "metadata": row["metadata"] or {},
        "created_by_membership_id": str(row["created_by_membership_id"]),
        "created_at": _iso(row["created_at"]),
        "advisory_only": True,
        "suggestions": suggestions,
    }


def _suggestion_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "run_id": str(row["run_id"]),
        "mapping_version_id": str(row["mapping_version_id"]),
        "target_field": row["target_field"],
        "source_field": row["source_field"],
        "transform": row["transform"],
        "reason": row["reason"],
        "status": row["status"],
        "decided_by_membership_id": (
            str(row["decided_by_membership_id"])
            if row["decided_by_membership_id"]
            else None
        ),
        "decided_by_user_id": (
            str(row["decided_by_user_id"]) if row["decided_by_user_id"] else None
        ),
        "decided_at": _iso(row["decided_at"]),
        "decision_reason": row["decision_reason"],
        "created_at": _iso(row["created_at"]),
        "advisory_only": True,
    }


def _approval_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "mapping_set_id": str(row["mapping_set_id"]),
        "mapping_version_id": str(row["mapping_version_id"]),
        "mapping_version": row["mapping_version"],
        "decision": row["decision"],
        "reason": row["reason"],
        "artifact_sha256": row["artifact_sha256"],
        "source_schema_snapshot_id": str(row["source_schema_snapshot_id"]),
        "target_schema_snapshot_id": str(row["target_schema_snapshot_id"]),
        "source_schema_hash": row["source_schema_hash"],
        "target_schema_hash": row["target_schema_hash"],
        "rules_version": row["rules_version"],
        "engine_version": row["engine_version"],
        "score_version": row["score_version"],
        "policy_version": row["policy_version"],
        "author_membership_id": str(row["author_membership_id"]),
        "author_user_id": str(row["author_user_id"]),
        "reviewer_membership_id": str(row["reviewer_membership_id"]),
        "reviewer_user_id": str(row["reviewer_user_id"]),
        "created_at": _iso(row["created_at"]),
    }


# ------------------------------------------------------- P05-W01 / R05-01


def generate_semantic_suggestions(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    version_id: UUID,
    *,
    transport: Transport | None = None,
    adapter: SemanticAdapter | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """P05-W01: request bounded semantic suggestions for unresolved fields only."""
    require_project_access(
        db,
        scope,
        project_id,
        action="SEMANTIC_SUGGESTION_CREATE",
        allowed_roles={"ANALYST"},
        require_active=True,
        correlation_id=correlation_id,
    )
    version = _load_version(db, scope, project_id, version_id)
    if str(_latest_version_id(db, scope, project_id, version["mapping_set_id"])) != str(
        version["id"]
    ):
        raise ApiError(
            409,
            "SEMANTIC_VERSION_NOT_LATEST",
            "Semantic suggestions are only generated for the latest mapping version.",
        )
    artifact = version["artifact"] or {}
    try:
        payload = minimize_metadata(artifact)
    except SemanticInputRejected as exc:
        record_audit_event(
            db,
            tenant_id=scope.tenant_id,
            project_id=project_id,
            actor_user_id=scope.user_id,
            actor_membership_id=scope.membership_id,
            action="SEMANTIC_INPUT_REJECTED",
            entity_type="MAPPING_VERSION",
            entity_id=version_id,
            correlation_id=correlation_id,
            metadata={"reason_code": exc.code, "mapping_version_id": version_id},
        )
        raise ApiError(422, exc.code, exc.message) from exc

    active_adapter = adapter or SemanticAdapter()
    suggestions, trace = active_adapter.request(payload, transport=transport)
    trace_dict = trace.as_dict()
    with db.transaction():
        run_row = db.execute(
            f"""
            INSERT INTO semantic_suggestion_runs (
                tenant_id, project_id, mapping_version_id, artifact_sha256,
                provider, model, status, validation_status, fallback_used,
                duration_ms, prompt_sha256, response_sha256, policy_version,
                provider_version, suggestion_count, rejected_count, metadata,
                created_by_membership_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {RUN_COLUMNS}
            """,
            (
                scope.tenant_id,
                project_id,
                version["id"],
                version["artifact_sha256"],
                trace.provider,
                trace.model,
                trace.status,
                trace.validation_status,
                trace.fallback_used,
                trace.duration_ms,
                trace.prompt_sha256,
                trace.response_sha256,
                trace.policy_version,
                trace.provider_version,
                len(suggestions),
                trace.rejected_count,
                Jsonb(trace_dict["metadata"]),
                scope.membership_id,
            ),
        ).fetchone()
        stored: list[dict[str, Any]] = []
        for item in suggestions:
            suggestion_row = db.execute(
                f"""
                INSERT INTO semantic_suggestions (
                    tenant_id, project_id, run_id, mapping_version_id,
                    target_field, source_field, transform, reason
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING {SUGGESTION_COLUMNS}
                """,
                (
                    scope.tenant_id,
                    project_id,
                    run_row["id"],
                    version["id"],
                    item["target_id"],
                    item["source_id"],
                    item["transform"],
                    item["reason"],
                ),
            ).fetchone()
            stored.append(_suggestion_dict(suggestion_row))
        _audit(
            db,
            scope,
            project_id,
            action="SEMANTIC_SUGGESTION_RUN",
            entity_type="SEMANTIC_SUGGESTION_RUN",
            entity_id=run_row["id"],
            correlation_id=correlation_id,
            metadata={
                "mapping_version_id": version["id"],
                "artifact_sha256": version["artifact_sha256"],
                "provider": trace.provider,
                "model": trace.model,
                "status": trace.status,
                "validation_status": trace.validation_status,
                "fallback_used": trace.fallback_used,
                "duration_ms": trace.duration_ms,
                "prompt_sha256": trace.prompt_sha256,
                "suggestion_count": len(suggestions),
                "rejected_count": trace.rejected_count,
                "policy_version": trace.policy_version,
                "advisory_only": True,
            },
        )
    return _run_dict(run_row, stored)


def list_semantic_runs(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    version_id: UUID,
    *,
    correlation_id: str | None = None,
) -> list[dict[str, Any]]:
    require_project_access(
        db,
        scope,
        project_id,
        action="SEMANTIC_SUGGESTION_READ",
        correlation_id=correlation_id,
    )
    _load_version(db, scope, project_id, version_id)
    runs = db.execute(
        f"""
        SELECT {RUN_COLUMNS} FROM semantic_suggestion_runs
        WHERE tenant_id = %s AND project_id = %s AND mapping_version_id = %s
        ORDER BY created_at DESC, id DESC
        LIMIT 50
        """,
        (scope.tenant_id, project_id, version_id),
    ).fetchall()
    result: list[dict[str, Any]] = []
    for run in runs:
        suggestions = db.execute(
            f"""
            SELECT {SUGGESTION_COLUMNS} FROM semantic_suggestions
            WHERE tenant_id = %s AND project_id = %s AND run_id = %s
            ORDER BY created_at, id
            """,
            (scope.tenant_id, project_id, run["id"]),
        ).fetchall()
        result.append(_run_dict(run, [_suggestion_dict(row) for row in suggestions]))
    return result


def decide_semantic_suggestion(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    suggestion_id: UUID,
    *,
    decision: str,
    reason: str | None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """P05-W02: an independent reviewer adopts, rejects or returns a proposal."""
    require_project_access(
        db,
        scope,
        project_id,
        action="SEMANTIC_SUGGESTION_DECIDE",
        allowed_roles={"REVIEWER"},
        require_active=True,
        correlation_id=correlation_id,
    )
    if decision not in SUGGESTION_DECISIONS:
        raise ApiError(
            422,
            "SUGGESTION_DECISION_INVALID",
            "Suggestion decision must be ADOPTED, REJECTED or RETURNED.",
        )
    clean_reason = (reason or "").strip()
    if decision in {"REJECTED", "RETURNED"} and not clean_reason:
        raise ApiError(
            422,
            "SUGGESTION_REASON_REQUIRED",
            "Rejecting or returning a suggestion requires a reason.",
        )
    if len(clean_reason) > 500 or any(ord(ch) < 32 for ch in clean_reason):
        raise ApiError(
            422,
            "SUGGESTION_REASON_INVALID",
            "Reason must be at most 500 characters without control characters.",
        )
    row = db.execute(
        f"""
        SELECT {SUGGESTION_COLUMNS} FROM semantic_suggestions
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, suggestion_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "SEMANTIC_SUGGESTION_NOT_FOUND", "Suggestion was not found.")
    run = db.execute(
        """
        SELECT created_by_membership_id FROM semantic_suggestion_runs
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, row["run_id"]),
    ).fetchone()
    author_user_id = _author_user_id(db, scope, run["created_by_membership_id"])
    if author_user_id == scope.user_id:
        raise ApiError(
            403,
            "SELF_REVIEW_NOT_ALLOWED",
            "The suggestion author cannot decide their own proposal.",
        )
    if row["status"] != "PROPOSED":
        raise ApiError(
            409,
            "SUGGESTION_ALREADY_DECIDED",
            "This suggestion already has a final decision.",
        )
    with db.transaction():
        updated = db.execute(
            f"""
            UPDATE semantic_suggestions
            SET status = %s,
                decided_by_membership_id = %s,
                decided_by_user_id = %s,
                decided_at = now(),
                decision_reason = %s
            WHERE tenant_id = %s AND project_id = %s AND id = %s
              AND status = 'PROPOSED'
            RETURNING {SUGGESTION_COLUMNS}
            """,
            (
                decision,
                scope.membership_id,
                scope.user_id,
                clean_reason or None,
                scope.tenant_id,
                project_id,
                suggestion_id,
            ),
        ).fetchone()
        if updated is None:
            raise ApiError(
                409,
                "SUGGESTION_ALREADY_DECIDED",
                "This suggestion already has a final decision.",
            )
        _audit(
            db,
            scope,
            project_id,
            action="SEMANTIC_SUGGESTION_DECIDED",
            entity_type="SEMANTIC_SUGGESTION",
            entity_id=suggestion_id,
            correlation_id=correlation_id,
            metadata={
                "mapping_version_id": row["mapping_version_id"],
                "decision": decision,
                "target_field": row["target_field"],
                "source_field": row["source_field"],
                "advisory_only": True,
            },
        )
    return _suggestion_dict(updated)


# ------------------------------------------------------- P05-W02/W03


def _approval_stale_reasons(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    version: dict[str, Any],
    approval: dict[str, Any],
    *,
    latest_version_id: UUID,
) -> list[str]:
    reasons: list[str] = []
    if approval["decision"] != "APPROVED":
        reasons.append("APPROVAL_NOT_APPROVED")
    if approval["artifact_sha256"] != version["artifact_sha256"]:
        reasons.append("APPROVAL_ARTIFACT_MISMATCH")
    if (
        str(approval["source_schema_snapshot_id"]) != str(version["source_schema_snapshot_id"])
        or str(approval["target_schema_snapshot_id"]) != str(version["target_schema_snapshot_id"])
        or approval["source_schema_hash"] != version["source_schema_hash"]
        or approval["target_schema_hash"] != version["target_schema_hash"]
    ):
        reasons.append("APPROVAL_SCHEMA_MISMATCH")
    if (
        approval["rules_version"] != version["rules_version"]
        or approval["engine_version"] != version["engine_version"]
        or approval["score_version"] != version["score_version"]
        or approval["policy_version"] != SEMANTIC_POLICY_VERSION
    ):
        reasons.append("APPROVAL_POLICY_MISMATCH")
    if str(approval["mapping_version_id"]) != str(latest_version_id):
        reasons.append("APPROVAL_SUPERSEDED_BY_NEW_VERSION")
    snapshots = db.execute(
        """
        SELECT id, schema_hash FROM schema_snapshots
        WHERE tenant_id = %s AND project_id = %s AND id = ANY(%s)
        """,
        (
            scope.tenant_id,
            project_id,
            [
                version["source_schema_snapshot_id"],
                version["target_schema_snapshot_id"],
            ],
        ),
    ).fetchall()
    hashes = {str(row["id"]): row["schema_hash"] for row in snapshots}
    if (
        hashes.get(str(version["source_schema_snapshot_id"])) != approval["source_schema_hash"]
        or hashes.get(str(version["target_schema_snapshot_id"])) != approval["target_schema_hash"]
    ):
        reasons.append("APPROVAL_SCHEMA_STALE")
    drift = db.execute(
        """
        SELECT COUNT(*) AS count FROM drift_stale_markers
        WHERE tenant_id = %s AND project_id = %s
          AND artifact_type = 'SCHEMA_SNAPSHOT'
          AND artifact_id = ANY(%s)
        """,
        (
            scope.tenant_id,
            project_id,
            [
                version["source_schema_snapshot_id"],
                version["target_schema_snapshot_id"],
            ],
        ),
    ).fetchone()
    if drift and int(drift["count"]) > 0:
        reasons.append("APPROVAL_SCHEMA_DRIFT")
    return reasons


def _schema_binding_reasons(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    version: dict[str, Any],
) -> list[str]:
    """Reasons why the schema snapshots bound to a version are already invalid."""
    reasons: list[str] = []
    snapshots = db.execute(
        """
        SELECT id, schema_hash FROM schema_snapshots
        WHERE tenant_id = %s AND project_id = %s AND id = ANY(%s)
        """,
        (
            scope.tenant_id,
            project_id,
            [
                version["source_schema_snapshot_id"],
                version["target_schema_snapshot_id"],
            ],
        ),
    ).fetchall()
    hashes = {str(row["id"]): row["schema_hash"] for row in snapshots}
    if (
        hashes.get(str(version["source_schema_snapshot_id"]))
        != version["source_schema_hash"]
        or hashes.get(str(version["target_schema_snapshot_id"]))
        != version["target_schema_hash"]
    ):
        reasons.append("APPROVAL_SCHEMA_STALE")
    drift = db.execute(
        """
        SELECT COUNT(*) AS count FROM drift_stale_markers
        WHERE tenant_id = %s AND project_id = %s
          AND artifact_type = 'SCHEMA_SNAPSHOT'
          AND artifact_id = ANY(%s)
        """,
        (
            scope.tenant_id,
            project_id,
            [
                version["source_schema_snapshot_id"],
                version["target_schema_snapshot_id"],
            ],
        ),
    ).fetchone()
    if drift and int(drift["count"]) > 0:
        reasons.append("APPROVAL_SCHEMA_DRIFT")
    return reasons


def approval_state(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    version_id: UUID,
    *,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """P05-W03: compute approval state and stale reasons from current source."""
    require_project_access(
        db,
        scope,
        project_id,
        action="MAPPING_APPROVAL_READ",
        correlation_id=correlation_id,
    )
    version = _load_version(db, scope, project_id, version_id)
    latest_id = _latest_version_id(db, scope, project_id, version["mapping_set_id"])
    rows = db.execute(
        f"""
        SELECT {APPROVAL_COLUMNS} FROM mapping_approvals
        WHERE tenant_id = %s AND project_id = %s AND mapping_version_id = %s
        ORDER BY created_at DESC, id DESC
        """,
        (scope.tenant_id, project_id, version_id),
    ).fetchall()
    history: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    current_reasons: list[str] = []
    for row in rows:
        reasons = _approval_stale_reasons(
            db, scope, project_id, version, row, latest_version_id=latest_id
        )
        entry = _approval_dict(row)
        entry["valid"] = not reasons
        entry["stale_reasons"] = reasons
        history.append(entry)
    # The newest recorded decision is authoritative. One decision per version is
    # enforced by the database, so a later RETURNED row would override an earlier
    # APPROVED row and the version would no longer report APPROVED_VALID.
    if rows and rows[0]["decision"] == "APPROVED":
        current = history[0]
        current_reasons = history[0]["stale_reasons"]
    coverage = (version["artifact"] or {}).get("coverage") or {}
    unresolved = list(coverage.get("uncovered_required_fields") or [])
    if current is None:
        status = "NOT_APPROVED"
    elif current_reasons:
        status = "APPROVED_STALE"
    else:
        status = "APPROVED_VALID"
    return {
        "mapping_version_id": str(version["id"]),
        "mapping_set_id": str(version["mapping_set_id"]),
        "version": version["version"],
        "artifact_sha256": version["artifact_sha256"],
        "is_latest_version": str(version["id"]) == str(latest_id),
        "approval_status": status,
        "valid_approval_id": current["id"] if current and not current_reasons else None,
        "stale_reasons": current_reasons if current else [],
        "current_approval": current,
        "history": history,
        "unresolved_required_fields": unresolved,
        "can_approve": not unresolved and str(version["id"]) == str(latest_id),
        "policy_version": SEMANTIC_POLICY_VERSION,
        "note": (
            "Approval is bound to the exact mapping version, artifact digest, "
            "schema snapshots and policy versions. Approval is not migration "
            "readiness and grants no execution or destination write."
        ),
    }


def create_mapping_approval(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    version_id: UUID,
    *,
    decision: str,
    reason: str | None,
    expected_artifact_sha256: str,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """P05-W02: independent reviewer approves or returns the exact version."""
    require_project_access(
        db,
        scope,
        project_id,
        action="MAPPING_APPROVAL_DECIDE",
        allowed_roles={"REVIEWER"},
        require_active=True,
        correlation_id=correlation_id,
    )
    if decision not in APPROVAL_DECISIONS:
        raise ApiError(
            422,
            "APPROVAL_DECISION_INVALID",
            "Approval decision must be APPROVED or RETURNED.",
        )
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise ApiError(
            422,
            "APPROVAL_REASON_REQUIRED",
            "An approval or return decision requires a reason.",
        )
    if len(clean_reason) > 500 or any(ord(ch) < 32 for ch in clean_reason):
        raise ApiError(
            422,
            "APPROVAL_REASON_INVALID",
            "Reason must be at most 500 characters without control characters.",
        )
    version = _load_version(db, scope, project_id, version_id)
    latest_id = _latest_version_id(db, scope, project_id, version["mapping_set_id"])
    if str(version["id"]) != str(latest_id):
        raise ApiError(
            409,
            "APPROVAL_VERSION_SUPERSEDED",
            "Only the latest mapping version can be approved or returned.",
        )
    if expected_artifact_sha256 != version["artifact_sha256"]:
        raise ApiError(
            409,
            "STALE_MAPPING_ARTIFACT",
            "The mapping version changed since it was loaded. Reload and retry.",
        )
    author_user_id = _author_user_id(db, scope, version["created_by_membership_id"])
    if author_user_id == scope.user_id:
        raise ApiError(
            403,
            "SELF_APPROVAL_NOT_ALLOWED",
            "The mapping author cannot approve or return their own version.",
        )
    coverage = (version["artifact"] or {}).get("coverage") or {}
    unresolved = list(coverage.get("uncovered_required_fields") or [])
    if decision == "APPROVED" and unresolved:
        record_audit_event(
            db,
            tenant_id=scope.tenant_id,
            project_id=project_id,
            actor_user_id=scope.user_id,
            actor_membership_id=scope.membership_id,
            action="MAPPING_APPROVAL_BLOCKED",
            entity_type="MAPPING_VERSION",
            entity_id=version_id,
            correlation_id=correlation_id,
            metadata={
                "reason_code": "APPROVAL_BLOCKED_UNRESOLVED",
                "mapping_version_id": version_id,
                "unresolved_count": len(unresolved),
            },
        )
        raise ApiError(
            422,
            "APPROVAL_BLOCKED_UNRESOLVED",
            "Required unresolved mapping items block approval: "
            + ", ".join(unresolved[:10]),
        )
    schema_reasons = _schema_binding_reasons(
        db, scope, project_id, version
    )
    if schema_reasons:
        record_audit_event(
            db,
            tenant_id=scope.tenant_id,
            project_id=project_id,
            actor_user_id=scope.user_id,
            actor_membership_id=scope.membership_id,
            action="MAPPING_APPROVAL_BLOCKED",
            entity_type="MAPPING_VERSION",
            entity_id=version_id,
            correlation_id=correlation_id,
            metadata={
                "reason_code": schema_reasons[0],
                "stale_reasons": schema_reasons,
                "mapping_version_id": version_id,
            },
        )
        raise ApiError(
            409,
            schema_reasons[0],
            "The schema snapshots bound to this mapping version are stale or "
            "have material drift. Saving a new mapping version is required "
            "before a governance decision can be recorded.",
        )
    try:
        with db.transaction():
            # Lock in the same order as P04 create_mapping_version: mapping set
            # first, then the latest version. This serialises approval against
            # a concurrent edit so a newer version cannot slip in unseen.
            locked_set = db.execute(
                """
                SELECT id FROM mapping_sets
                WHERE tenant_id = %s AND project_id = %s AND id = %s
                FOR UPDATE
                """,
                (scope.tenant_id, project_id, version["mapping_set_id"]),
            ).fetchone()
            if locked_set is None:
                raise ApiError(
                    404, "MAPPING_SET_NOT_FOUND", "Mapping set was not found."
                )
            latest = db.execute(
                f"""
                SELECT {VERSION_COLUMNS} FROM mapping_versions
                WHERE tenant_id = %s AND project_id = %s AND mapping_set_id = %s
                ORDER BY version DESC
                LIMIT 1
                FOR UPDATE
                """,
                (scope.tenant_id, project_id, version["mapping_set_id"]),
            ).fetchone()
            locked_version = db.execute(
                f"""
                SELECT {VERSION_COLUMNS} FROM mapping_versions
                WHERE tenant_id = %s AND project_id = %s AND id = %s
                """,
                (scope.tenant_id, project_id, version_id),
            ).fetchone()
            if locked_version is None:
                raise ApiError(
                    404, "MAPPING_VERSION_NOT_FOUND", "Mapping version was not found."
                )
            if latest is None or str(locked_version["id"]) != str(latest["id"]):
                raise ApiError(
                    409,
                    "APPROVAL_VERSION_SUPERSEDED",
                    "A newer mapping version exists. Reload the latest version before deciding.",
                )
            if expected_artifact_sha256 != locked_version["artifact_sha256"]:
                raise ApiError(
                    409,
                    "STALE_MAPPING_ARTIFACT",
                    "The mapping version changed since it was loaded. Reload and retry.",
                )
            locked_author_user_id = _author_user_id(
                db, scope, locked_version["created_by_membership_id"]
            )
            if locked_author_user_id == scope.user_id:
                raise ApiError(
                    403,
                    "SELF_APPROVAL_NOT_ALLOWED",
                    "The mapping author cannot approve or return their own version.",
                )
            locked_coverage = (locked_version["artifact"] or {}).get("coverage") or {}
            locked_unresolved = list(
                locked_coverage.get("uncovered_required_fields") or []
            )
            if decision == "APPROVED" and locked_unresolved:
                raise ApiError(
                    422,
                    "APPROVAL_BLOCKED_UNRESOLVED",
                    "Required unresolved mapping items block approval: "
                    + ", ".join(locked_unresolved[:10]),
                )
            locked_schema_reasons = _schema_binding_reasons(
                db, scope, project_id, locked_version
            )
            if locked_schema_reasons:
                raise ApiError(
                    409,
                    locked_schema_reasons[0],
                    "The schema snapshots bound to this mapping version are stale "
                    "or have material drift. Saving a new mapping version is "
                    "required before a governance decision can be recorded.",
                )
            existing_rows = db.execute(
                """
                SELECT decision FROM mapping_approvals
                WHERE tenant_id = %s AND project_id = %s AND mapping_version_id = %s
                """,
                (scope.tenant_id, project_id, version_id),
            ).fetchall()
            if any(item["decision"] == "APPROVED" for item in existing_rows):
                if decision == "APPROVED":
                    raise ApiError(
                        409,
                        "APPROVAL_EXISTS",
                        "This mapping version already has an approval decision.",
                    )
                raise ApiError(
                    409,
                    "APPROVAL_ALREADY_DECIDED",
                    "An approved mapping version cannot be returned. Create a new "
                    "mapping version for further revisions.",
                )
            if existing_rows:
                raise ApiError(
                    409,
                    "APPROVAL_ALREADY_DECIDED",
                    "This mapping version already has a recorded decision. Create a "
                    "new mapping version for further revisions.",
                )
            row = db.execute(
                f"""
                INSERT INTO mapping_approvals (
                    tenant_id, project_id, mapping_set_id, mapping_version_id,
                    mapping_version, decision, reason, artifact_sha256,
                    source_schema_snapshot_id, target_schema_snapshot_id,
                    source_schema_hash, target_schema_hash, rules_version,
                    engine_version, score_version, policy_version,
                    author_membership_id, author_user_id,
                    reviewer_membership_id, reviewer_user_id
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING {APPROVAL_COLUMNS}
                """,
                (
                    scope.tenant_id,
                    project_id,
                    locked_version["mapping_set_id"],
                    locked_version["id"],
                    locked_version["version"],
                    decision,
                    clean_reason,
                    locked_version["artifact_sha256"],
                    locked_version["source_schema_snapshot_id"],
                    locked_version["target_schema_snapshot_id"],
                    locked_version["source_schema_hash"],
                    locked_version["target_schema_hash"],
                    locked_version["rules_version"],
                    locked_version["engine_version"],
                    locked_version["score_version"],
                    SEMANTIC_POLICY_VERSION,
                    locked_version["created_by_membership_id"],
                    locked_author_user_id,
                    scope.membership_id,
                    scope.user_id,
                ),
            ).fetchone()
            _audit(
                db,
                scope,
                project_id,
                action="MAPPING_APPROVAL_RECORDED",
                entity_type="MAPPING_APPROVAL",
                entity_id=row["id"],
                correlation_id=correlation_id,
                metadata={
                    "mapping_version_id": locked_version["id"],
                    "mapping_version": locked_version["version"],
                    "decision": decision,
                    "artifact_sha256": locked_version["artifact_sha256"],
                    "source_schema_hash": locked_version["source_schema_hash"],
                    "target_schema_hash": locked_version["target_schema_hash"],
                    "policy_version": SEMANTIC_POLICY_VERSION,
                    "independent_reviewer": True,
                },
            )
    except psycopg.errors.UniqueViolation as exc:
        existing = db.execute(
            """
            SELECT id FROM mapping_approvals
            WHERE tenant_id = %s AND project_id = %s AND mapping_version_id = %s
              AND decision = 'APPROVED'
            """,
            (scope.tenant_id, project_id, version_id),
        ).fetchone()
        if existing is not None:
            raise ApiError(
                409,
                "APPROVAL_EXISTS",
                "This mapping version already has an approval decision.",
            ) from exc
        raise ApiError(
            409,
            "APPROVAL_ALREADY_DECIDED",
            "This mapping version already has a recorded decision. Create a new "
            "mapping version for further revisions.",
        ) from exc
    state = approval_state(db, scope, project_id, version_id, correlation_id=correlation_id)
    state["recorded_decision"] = _approval_dict(row)
    return state


def require_valid_mapping_approval(
    db: psycopg.Connection,
    scope: ScopeContext,
    project_id: UUID,
    version_id: UUID,
    *,
    entry_point: str = "server",
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """Single approval gate for any server or future worker entry point.

    P05 has no worker process. This function is the shared choke point so a
    later worker must call it before any execution step. It never authorizes
    a destination write in P05.
    """
    state = approval_state(
        db, scope, project_id, version_id, correlation_id=correlation_id
    )
    if state["approval_status"] == "APPROVED_VALID":
        return state
    code = (
        "APPROVAL_REQUIRED"
        if state["approval_status"] == "NOT_APPROVED"
        else "APPROVAL_INVALID"
    )
    record_audit_event(
        db,
        tenant_id=scope.tenant_id,
        project_id=project_id,
        actor_user_id=scope.user_id,
        actor_membership_id=scope.membership_id,
        action="MAPPING_APPROVAL_GATE_DENIED",
        entity_type="MAPPING_VERSION",
        entity_id=version_id,
        correlation_id=correlation_id,
        metadata={
            "reason_code": code,
            "entry_point": entry_point,
            "mapping_version_id": version_id,
            "stale_reasons": state["stale_reasons"],
        },
    )
    raise ApiError(
        409,
        code,
        "A valid independent approval for this exact mapping version is required.",
    )
