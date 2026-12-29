"""P08 zero-write simulation, readiness gate, signoff and restricted export.

The service composes accepted P07 transformation output with P06 relationship
plans, schema snapshots and mapping approval state. It never opens a
destination connection and never writes to a destination. Readiness and
reviewer signoff are recommendations only and never authorize execution.
"""

from __future__ import annotations

from collections import Counter
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from app.errors import ApiError
from app.scope.context import ScopeContext
from app.services import review as review_service
from app.services import transformation as transformation_service
from app.services.project_access import require_project_access
from app.simulation.engine import (
    KNOWN_LIMITATIONS,
    SIMULATION_ENGINE_VERSION,
    SIMULATION_RULES_VERSION,
    SIMULATION_STATUS_BLOCKED,
    SIMULATION_STATUS_READY,
    SIGN_OFF_APPROVED,
    SIGN_OFF_RETURNED,
    build_manifest,
    canonical_export_hash,
    canonical_package_hash,
    masked_source_row,
    resolve_source_key,
    source_key_sha256,
)
from app.transformation.engine import (
    TRANSFORMATION_ENGINE_VERSION,
    TRANSFORMATION_RULES_VERSION,
    sha256_json,
)

SIM_COLUMNS = """
    id, tenant_id, project_id, mapping_version_id, mapping_artifact_sha256,
    source_connection_id, source_snapshot_id, source_snapshot_version,
    source_snapshot_content_hash, source_snapshot_manifest_sha256,
    source_schema_snapshot_id, source_schema_hash,
    target_connection_id, target_schema_snapshot_id, target_schema_hash,
    relationship_plan_id, relationship_plan_artifact_sha256,
    transformation_run_id, transformation_artifact_sha256,
    engine_version, rules_version, status, package_sha256, package, readiness,
    config, summary, created_by_membership_id, created_at
"""

SIGNOFF_COLUMNS = """
    id, tenant_id, project_id, simulation_id, package_sha256, decision, reason,
    author_membership_id, author_user_id, reviewer_membership_id,
    reviewer_user_id, created_at
"""

EXPORT_COLUMNS = """
    id, tenant_id, project_id, simulation_id, signoff_id, package_sha256,
    export_sha256, row_count, export_manifest, created_by_membership_id,
    created_at
"""

EXCLUSION_APPROVAL_COLUMNS = """
    id, tenant_id, project_id, simulation_id, package_sha256,
    exclusion_set_sha256, decision, reason, exclusions,
    author_membership_id, author_user_id, reviewer_membership_id,
    reviewer_user_id, created_at
"""

EXCLUSION_APPROVAL_APPROVED = "APPROVED"
EXCLUSION_APPROVAL_RETURNED = "RETURNED"

MAPPING_COLUMNS = """
    id, tenant_id, project_id, mapping_set_id, version, source_connection_id,
    target_connection_id, source_schema_snapshot_id, target_schema_snapshot_id,
    source_schema_hash, target_schema_hash, artifact_sha256, artifact, created_at
"""


def _iso(value: Any) -> Any:
    return value.isoformat() if hasattr(value, "isoformat") else value


def _audit(db, scope: ScopeContext, project_id: UUID, **kwargs) -> None:
    from app.repositories.audit import insert_audit_event

    insert_audit_event(
        db,
        tenant_id=scope.tenant_id,
        project_id=project_id,
        actor_user_id=scope.user_id,
        actor_membership_id=scope.membership_id,
        **kwargs,
    )


def _row_exclusion_reason(row: dict[str, Any]) -> str:
    errors = row.get("validation_errors") or []
    if errors and isinstance(errors[0], dict):
        return str(errors[0].get("message") or "")
    return ""


def _canonical_exclusions(exclusions: Any) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for item in exclusions or []:
        if not isinstance(item, dict):
            continue
        normalized.append(
            {
                "source_object": str(item.get("source_object") or ""),
                "source_row_index": int(item.get("source_row_index")),
                "reason": str(item.get("reason") or ""),
            }
        )
    normalized.sort(
        key=lambda entry: (
            entry["source_object"],
            entry["source_row_index"],
            entry["reason"],
        )
    )
    return normalized


def _exclusion_set_sha256(exclusions: Any) -> str:
    return sha256_json(_canonical_exclusions(exclusions))


def _exclusion_approval_state(
    db,
    scope: ScopeContext,
    project_id: UUID,
    simulation_id: UUID | None,
    package_sha256: str | None,
    exclusions: Any,
) -> dict[str, Any]:
    normalized = _canonical_exclusions(exclusions)
    digest = sha256_json(normalized)
    base: dict[str, Any] = {
        "required": bool(normalized),
        "status": "NOT_SUBMITTED",
        "approved": False,
        "valid": False,
        "exclusion_set_sha256": digest,
        "excluded_count": len(normalized),
        "exclusions": normalized,
        "approval": None,
        "reason": None,
        "stale_reasons": [],
        "execution_authorized": False,
    }
    if simulation_id is None or not normalized:
        return base
    row = db.execute(
        f"""
        SELECT {EXCLUSION_APPROVAL_COLUMNS} FROM simulation_exclusion_approvals
        WHERE tenant_id = %s AND project_id = %s AND simulation_id = %s
        ORDER BY created_at DESC, id DESC LIMIT 1
        """,
        (scope.tenant_id, project_id, simulation_id),
    ).fetchone()
    if row is None:
        return base
    stale_reasons: list[str] = []
    if row["package_sha256"] != package_sha256:
        stale_reasons.append("PACKAGE_MISMATCH")
    if row["exclusion_set_sha256"] != digest:
        stale_reasons.append("EXCLUSION_SET_MISMATCH")
    approval = {
        "id": str(row["id"]),
        "simulation_id": str(row["simulation_id"]),
        "package_sha256": row["package_sha256"],
        "exclusion_set_sha256": row["exclusion_set_sha256"],
        "decision": row["decision"],
        "reason": row["reason"],
        "exclusions": row["exclusions"] or [],
        "author_membership_id": str(row["author_membership_id"]),
        "author_user_id": str(row["author_user_id"]),
        "reviewer_membership_id": str(row["reviewer_membership_id"]),
        "reviewer_user_id": str(row["reviewer_user_id"]),
        "created_at": _iso(row["created_at"]),
    }
    if row["decision"] != EXCLUSION_APPROVAL_APPROVED:
        return {
            **base,
            "status": "RETURNED",
            "approval": approval,
            "reason": row["reason"],
            "stale_reasons": stale_reasons,
        }
    if stale_reasons:
        return {
            **base,
            "status": "STALE",
            "approval": approval,
            "reason": row["reason"],
            "stale_reasons": stale_reasons,
        }
    return {
        **base,
        "status": "APPROVED_VALID",
        "approved": True,
        "valid": True,
        "approval": approval,
        "reason": row["reason"],
    }


def _load_mapping(db, scope, project_id, mapping_version_id):
    row = db.execute(
        f"""
        SELECT {MAPPING_COLUMNS} FROM mapping_versions
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, mapping_version_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "MAPPING_VERSION_NOT_FOUND", "Mapping version was not found.")
    return row


def _load_snapshot(db, scope, project_id, snapshot_id):
    row = db.execute(
        """
        SELECT id, tenant_id, project_id, connection_id, version, connector_type,
               direction, source_identity, selected_objects, captured_at, manifest,
               schema_hash, content_hash, manifest_sha256, row_count, created_at
        FROM connector_snapshots
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, snapshot_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "SNAPSHOT_NOT_FOUND", "Snapshot was not found.")
    return row


def _load_schema(db, scope, project_id, schema_snapshot_id):
    row = db.execute(
        """
        SELECT id, tenant_id, project_id, connection_id, direction, schema_hash,
               normalized_schema, created_at
        FROM schema_snapshots
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, schema_snapshot_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "SCHEMA_SNAPSHOT_NOT_FOUND", "Schema snapshot was not found.")
    return row


def _load_plan(db, scope, project_id, plan_id):
    row = db.execute(
        """
        SELECT id, tenant_id, project_id, mapping_version_id,
               source_schema_snapshot_id, target_schema_snapshot_id,
               planner_version, cycle_strategy, status, artifact_sha256,
               artifact, summary, created_at
        FROM relationship_plans
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, plan_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "RELATIONSHIP_PLAN_NOT_FOUND", "Relationship plan was not found.")
    return row


def _load_simulation(db, scope, project_id, simulation_id):
    row = db.execute(
        f"""
        SELECT {SIM_COLUMNS} FROM simulation_runs
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, simulation_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "SIMULATION_NOT_FOUND", "Simulation run was not found.")
    return row


def _load_source_inventory(db, scope, project_id, snapshot_id):
    rows = db.execute(
        """
        SELECT object_name, row_index, row_data FROM snapshot_rows
        WHERE tenant_id = %s AND project_id = %s AND snapshot_id = %s
        ORDER BY object_name, row_index
        """,
        (scope.tenant_id, project_id, snapshot_id),
    ).fetchall()
    inventory: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for row in rows:
        object_name = str(row["object_name"])
        inventory.setdefault(object_name, []).append(
            (int(row["row_index"]), row["row_data"] or {})
        )
    return inventory


def _validate_config(
    *,
    transform_parameters: Any,
    enum_lookups: Any,
    excluded_rows: Any,
) -> dict[str, Any]:
    if not isinstance(transform_parameters, dict):
        raise ApiError(422, "SIMULATION_CONFIG_INVALID", "transform_parameters must be an object.")
    if not isinstance(enum_lookups, dict):
        raise ApiError(422, "SIMULATION_CONFIG_INVALID", "enum_lookups must be an object.")
    if not isinstance(excluded_rows, list):
        raise ApiError(422, "SIMULATION_CONFIG_INVALID", "excluded_rows must be a list.")
    if len(excluded_rows) > 1000:
        raise ApiError(422, "SIMULATION_CONFIG_INVALID", "At most 1000 exclusions are allowed.")
    normalized_exclusions: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for item in excluded_rows:
        if not isinstance(item, dict):
            raise ApiError(422, "SIMULATION_CONFIG_INVALID", "Each exclusion must be an object.")
        source_object = str(item.get("source_object") or item.get("object") or "").strip()
        raw_index = item.get("source_row_index", item.get("row_index"))
        if (
            not source_object
            or len(source_object) > 200
            or any(ord(ch) < 32 for ch in source_object)
        ):
            raise ApiError(
                422,
                "SIMULATION_CONFIG_INVALID",
                "Each exclusion needs a valid source_object name.",
            )
        if isinstance(raw_index, bool) or not isinstance(raw_index, int) or raw_index < 0:
            raise ApiError(
                422,
                "SIMULATION_CONFIG_INVALID",
                "Each exclusion needs a non-negative integer source_row_index.",
            )
        reason = str(item.get("reason") or item.get("justification") or "EXCLUDED_BY_POLICY").strip()
        if not reason or len(reason) > 500 or any(ord(ch) < 32 for ch in reason):
            raise ApiError(
                422,
                "SIMULATION_CONFIG_INVALID",
                "Each exclusion reason must be 1 to 500 characters without control characters.",
            )
        key = (source_object, int(raw_index))
        if key in seen:
            raise ApiError(
                422,
                "SIMULATION_CONFIG_INVALID",
                "Duplicate exclusion for the same source row.",
            )
        seen.add(key)
        normalized_exclusions.append(
            {
                "source_object": source_object,
                "source_row_index": int(raw_index),
                "reason": reason,
            }
        )
    return {
        "transform_parameters": transform_parameters,
        "enum_lookups": enum_lookups,
        "excluded_rows": normalized_exclusions,
    }


def _blocker(code: str, message: str, **detail: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {"code": code, "message": message}
    if detail:
        payload["detail"] = detail
    return payload


def _compute_accounting(
    *,
    inventory: dict[str, list[tuple[int, dict[str, Any]]]],
    artifact: dict[str, Any],
) -> dict[str, Any]:
    selected_keys: set[tuple[str, int]] = set()
    by_source_object: dict[str, dict[str, int]] = {}
    for object_name, rows in inventory.items():
        by_source_object[object_name] = {
            "selected": 0,
            "transformed": 0,
            "held": 0,
            "rejected": 0,
            "excluded": 0,
            "accounted": 0,
            "unexplained": 0,
        }
        for row_index, _row in rows:
            selected_keys.add((object_name, int(row_index)))
            by_source_object[object_name]["selected"] += 1

    artifact_rows = artifact.get("rows") or []
    accounted_entries: list[tuple[str | None, int | None]] = []
    counts = Counter()
    for row in artifact_rows:
        disposition = str(row.get("disposition") or "")
        counts[disposition] += 1
        object_name = row.get("source_object")
        row_index = row.get("source_row_index")
        key = (
            str(object_name) if object_name is not None else None,
            int(row_index) if row_index is not None else None,
        )
        accounted_entries.append(key)
        if object_name is not None and str(object_name) in by_source_object and row_index is not None:
            bucket = by_source_object[str(object_name)]
            bucket["accounted"] += 1
            disposition_key = disposition.lower()
            if disposition_key in bucket:
                bucket[disposition_key] += 1

    duplicate_keys = sorted(
        key for key, count in Counter(accounted_entries).items() if count > 1
    )
    accounted_key_set = {key for key in accounted_entries if key[0] is not None and key[1] is not None}
    unaccounted_keys = sorted(selected_keys - accounted_key_set)
    extra_keys = sorted(accounted_key_set - selected_keys)
    for object_name, bucket in by_source_object.items():
        accounted_for_object = sum(
            1 for key in accounted_key_set if key[0] == object_name
        )
        bucket["unexplained"] = max(bucket["selected"] - accounted_for_object, 0)

    selected_total = len(selected_keys)
    transformed = counts.get("TRANSFORMED", 0)
    held = counts.get("HELD", 0)
    rejected = counts.get("REJECTED", 0)
    excluded = counts.get("EXCLUDED", 0)
    accounted_total = transformed + held + rejected + excluded
    reconciled = (
        selected_total == len(artifact_rows)
        and accounted_total == len(artifact_rows)
        and selected_total == accounted_total
        and not duplicate_keys
        and not unaccounted_keys
        and not extra_keys
    )
    return {
        "selected_source_rows": selected_total,
        "transformed": transformed,
        "held": held,
        "rejected": rejected,
        "excluded": excluded,
        "accounted_total": accounted_total,
        "artifact_row_count": len(artifact_rows),
        "unexplained_rows": len(unaccounted_keys),
        "unaccounted_source_keys": [
            {"source_object": key[0], "source_row_index": key[1]} for key in unaccounted_keys[:100]
        ],
        "extra_source_keys": [
            {"source_object": key[0], "source_row_index": key[1]} for key in extra_keys[:100]
        ],
        "duplicate_source_keys": [
            {"source_object": key[0], "source_row_index": key[1]} for key in duplicate_keys[:100]
        ],
        "reconciled": reconciled,
        "zero_unexplained_rows": len(unaccounted_keys) == 0 and not duplicate_keys and not extra_keys,
        "by_source_object": by_source_object,
    }


def _readiness_blockers(
    db,
    scope: ScopeContext,
    project_id: UUID,
    *,
    bound: dict[str, Any],
    mapping_row: Any,
    source_snapshot: Any,
    source_schema: Any,
    target_schema: Any,
    plan_row: Any,
    accounting: dict[str, Any],
    package_for_rules: dict[str, Any],
    package_integrity_ok: bool,
    transformation_row: Any = True,
    proposed_exclusions: list[dict[str, Any]] | None = None,
    exclusion_approval: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    blockers: list[dict[str, Any]] = []
    if not package_integrity_ok:
        blockers.append(
            _blocker(
                "PACKAGE_CHECKSUM_MISMATCH",
                "The stored simulation package checksum does not match its content.",
            )
        )

    # Mapping binding, latest version, coverage and approval.
    if mapping_row is None or mapping_row["artifact_sha256"] != bound["mapping_artifact_sha256"]:
        blockers.append(
            _blocker(
                "INPUT_CHANGED_MAPPING_VERSION",
                "The mapping version artifact changed after simulation.",
            )
        )
    else:
        latest = db.execute(
            """
            SELECT id FROM mapping_versions
            WHERE tenant_id = %s AND project_id = %s AND mapping_set_id = %s
            ORDER BY version DESC LIMIT 1
            """,
            (scope.tenant_id, project_id, mapping_row["mapping_set_id"]),
        ).fetchone()
        if latest is not None and str(latest["id"]) != str(mapping_row["id"]):
            blockers.append(
                _blocker(
                    "MAPPING_VERSION_SUPERSEDED",
                    "A newer mapping version exists after simulation; re-simulation is required.",
                    latest_mapping_version_id=str(latest["id"]),
                )
            )
        coverage = (mapping_row["artifact"] or {}).get("coverage") or {}
        uncovered = list(coverage.get("uncovered_required_fields") or [])
        if uncovered:
            blockers.append(
                _blocker(
                    "UNRESOLVED_REQUIRED_MAPPING",
                    "Required target fields are unresolved in the mapping version.",
                    fields=uncovered[:50],
                )
            )
        state = review_service.approval_state(
            db, scope, project_id, mapping_row["id"]
        )
        if state["approval_status"] != "APPROVED_VALID":
            blockers.append(
                _blocker(
                    "MAPPING_APPROVAL_REQUIRED",
                    "A valid independent mapping approval is required before readiness.",
                    approval_status=state["approval_status"],
                    stale_reasons=list(state.get("stale_reasons") or []),
                )
            )
    if mapping_row is None:
        blockers.append(
            _blocker(
                "MAPPING_APPROVAL_REQUIRED",
                "The mapping version is not available for approval validation.",
            )
        )

    # Schema binding, drift and newer schema versions on either connection.
    if source_schema is None or source_schema["schema_hash"] != bound["source_schema_hash"]:
        blockers.append(
            _blocker("INPUT_CHANGED_SCHEMA", "The source schema snapshot hash changed.")
        )
    if target_schema is None or target_schema["schema_hash"] != bound["target_schema_hash"]:
        blockers.append(
            _blocker("INPUT_CHANGED_SCHEMA", "The target schema snapshot hash changed.")
        )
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
            [bound["source_schema_snapshot_id"], bound["target_schema_snapshot_id"]],
        ),
    ).fetchone()
    if drift and int(drift["count"]) > 0:
        blockers.append(
            _blocker(
                "STALE_SCHEMA",
                "Schema drift markers exist for a bound schema snapshot.",
                marker_count=int(drift["count"]),
            )
        )
    for schema_row, connection_key in (
        (source_schema, "source_connection_id"),
        (target_schema, "target_connection_id"),
    ):
        if schema_row is None:
            continue
        newer = db.execute(
            """
            SELECT COUNT(*) AS count FROM schema_snapshots
            WHERE tenant_id = %s AND project_id = %s AND connection_id = %s
              AND id <> %s AND created_at > %s
            """,
            (
                scope.tenant_id,
                project_id,
                bound[connection_key],
                schema_row["id"],
                schema_row["created_at"],
            ),
        ).fetchone()
        if newer and int(newer["count"]) > 0:
            blockers.append(
                _blocker(
                    "STALE_SCHEMA",
                    "A newer schema snapshot exists on a bound connection; re-simulation is required.",
                )
            )

    # Source snapshot data version binding.
    if (
        source_snapshot is None
        or source_snapshot["content_hash"] != bound["source_snapshot_content_hash"]
        or source_snapshot["manifest_sha256"] != bound["source_snapshot_manifest_sha256"]
    ):
        blockers.append(
            _blocker(
                "INPUT_CHANGED_SOURCE_SNAPSHOT",
                "The source snapshot content changed after simulation.",
            )
        )
    else:
        newer_snapshot = db.execute(
            """
            SELECT COUNT(*) AS count FROM connector_snapshots
            WHERE tenant_id = %s AND project_id = %s AND connection_id = %s
              AND id <> %s AND created_at > %s
            """,
            (
                scope.tenant_id,
                project_id,
                source_snapshot["connection_id"],
                source_snapshot["id"],
                source_snapshot["created_at"],
            ),
        ).fetchone()
        if newer_snapshot and int(newer_snapshot["count"]) > 0:
            blockers.append(
                _blocker(
                    "INPUT_CHANGED_SOURCE_SNAPSHOT",
                    "A newer source snapshot exists on the bound connection; re-simulation is required.",
                )
            )

    # Relationship plan binding and blocking findings.
    if plan_row is None or plan_row["artifact_sha256"] != bound["relationship_plan_artifact_sha256"]:
        blockers.append(
            _blocker(
                "INPUT_CHANGED_RELATIONSHIP_PLAN",
                "The relationship plan artifact changed after simulation.",
            )
        )
    else:
        plan_artifact = plan_row["artifact"] or {}
        blocking_exceptions = [
            item for item in plan_artifact.get("exceptions") or [] if item.get("blocking", True)
        ]
        if plan_row["status"] != "ORDERED_PLAN_READY" or blocking_exceptions:
            exception_types = sorted(
                {str(item.get("exception_type")) for item in blocking_exceptions}
            )
            blockers.append(
                _blocker(
                    "UNRESOLVED_RELATIONSHIP",
                    "The dependency plan is not ready; unresolved relationships or foreign keys block readiness.",
                    plan_status=plan_row["status"],
                    blocking_exception_count=len(blocking_exceptions),
                    exception_types=exception_types,
                )
            )
        newer_plan = db.execute(
            """
            SELECT COUNT(*) AS count FROM relationship_plans
            WHERE tenant_id = %s AND project_id = %s AND mapping_version_id = %s
              AND id <> %s AND created_at > %s
            """,
            (
                scope.tenant_id,
                project_id,
                bound["mapping_version_id"],
                plan_row["id"],
                plan_row["created_at"],
            ),
        ).fetchone()
        if newer_plan and int(newer_plan["count"]) > 0:
            blockers.append(
                _blocker(
                    "INPUT_CHANGED_RELATIONSHIP_PLAN",
                    "A newer relationship plan exists for this mapping version; re-simulation is required.",
                )
            )

    if transformation_row is None:
        blockers.append(
            _blocker(
                "TRANSFORMATION_RUN_MISSING",
                "The bound transformation run is missing or changed.",
            )
        )
    elif isinstance(transformation_row, dict):
        if transformation_row["artifact_sha256"] != bound["transformation_artifact_sha256"]:
            blockers.append(
                _blocker(
                    "INPUT_CHANGED_TRANSFORMATION_RUN",
                    "The bound transformation run artifact changed after simulation.",
                )
            )

    # Rules and engine version binding.
    if package_for_rules.get("simulation_rules_version") != SIMULATION_RULES_VERSION:
        blockers.append(
            _blocker(
                "RULES_VERSION_CHANGED",
                "Simulation rules version changed after the package was created.",
            )
        )
    if (
        package_for_rules.get("transformation_engine_version") != TRANSFORMATION_ENGINE_VERSION
        or package_for_rules.get("transformation_rules_version") != TRANSFORMATION_RULES_VERSION
    ):
        blockers.append(
            _blocker(
                "RULES_VERSION_CHANGED",
                "Transformation engine or rules version changed after the package was created.",
            )
        )

    # Complete row accounting and invalid-row gate.
    if int(accounting.get("selected_source_rows") or 0) == 0:
        blockers.append(
            _blocker(
                "NO_SELECTED_SOURCE_ROWS",
                "The selected source snapshot has no rows to simulate.",
            )
        )
    if not accounting.get("reconciled"):
        blockers.append(
            _blocker(
                "MISMATCHED_ROW_COUNT",
                "Selected source rows do not reconcile to disjoint dispositions.",
                selected_source_rows=accounting.get("selected_source_rows"),
                accounted_total=accounting.get("accounted_total"),
                unexplained_rows=accounting.get("unexplained_rows"),
            )
        )
    exclusions_for_gate = (
        proposed_exclusions
        if proposed_exclusions is not None
        else package_for_rules.get("exclusions") or []
    )
    if exclusions_for_gate:
        approval = exclusion_approval or {
            "status": "NOT_SUBMITTED",
            "approved": False,
            "valid": False,
            "exclusion_set_sha256": _exclusion_set_sha256(exclusions_for_gate),
            "excluded_count": len(_canonical_exclusions(exclusions_for_gate)),
        }
        if not approval.get("approved"):
            blockers.append(
                _blocker(
                    "EXCLUSION_APPROVAL_REQUIRED",
                    "Proposed exclusions require an independent reviewer approval bound to the exact rows, reasons and package before readiness.",
                    approval_status=approval.get("status"),
                    excluded_count=approval.get("excluded_count"),
                    exclusion_set_sha256=approval.get("exclusion_set_sha256"),
                    stale_reasons=list(approval.get("stale_reasons") or []),
                )
            )
    invalid_rows = int(accounting.get("held") or 0) + int(accounting.get("rejected") or 0)
    if invalid_rows > 0:
        blockers.append(
            _blocker(
                "INVALID_ROWS_WITHOUT_APPROVED_EXCLUSION",
                "Invalid rows remain without an approved exclusion; they block READY_FOR_APPROVAL.",
                held=int(accounting.get("held") or 0),
                rejected=int(accounting.get("rejected") or 0),
            )
        )
    return blockers


def _runtime_readiness(
    db,
    scope: ScopeContext,
    project_id: UUID,
    sim_row: dict[str, Any],
) -> dict[str, Any]:
    package = sim_row["package"] or {}
    recomputed = canonical_package_hash(package)
    package_integrity_ok = (
        recomputed == sim_row["package_sha256"]
        and package.get("package_sha256") == sim_row["package_sha256"]
    )
    bound = {
        "mapping_version_id": str(sim_row["mapping_version_id"]),
        "mapping_artifact_sha256": sim_row["mapping_artifact_sha256"],
        "source_schema_snapshot_id": str(sim_row["source_schema_snapshot_id"]),
        "source_schema_hash": sim_row["source_schema_hash"],
        "target_schema_snapshot_id": str(sim_row["target_schema_snapshot_id"]),
        "target_schema_hash": sim_row["target_schema_hash"],
        "source_connection_id": str(sim_row["source_connection_id"]),
        "target_connection_id": str(sim_row["target_connection_id"]),
        "source_snapshot_content_hash": sim_row["source_snapshot_content_hash"],
        "source_snapshot_manifest_sha256": sim_row["source_snapshot_manifest_sha256"],
        "relationship_plan_artifact_sha256": sim_row["relationship_plan_artifact_sha256"],
        "transformation_artifact_sha256": sim_row["transformation_artifact_sha256"],
    }
    mapping_row = db.execute(
        f"""
        SELECT {MAPPING_COLUMNS} FROM mapping_versions
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, sim_row["mapping_version_id"]),
    ).fetchone()
    source_snapshot = db.execute(
        """
        SELECT id, tenant_id, project_id, connection_id, version, direction,
               content_hash, manifest_sha256, created_at
        FROM connector_snapshots
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, sim_row["source_snapshot_id"]),
    ).fetchone()
    source_schema = db.execute(
        """
        SELECT id, connection_id, direction, schema_hash, created_at
        FROM schema_snapshots
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, sim_row["source_schema_snapshot_id"]),
    ).fetchone()
    target_schema = db.execute(
        """
        SELECT id, connection_id, direction, schema_hash, created_at
        FROM schema_snapshots
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, sim_row["target_schema_snapshot_id"]),
    ).fetchone()
    plan_row = db.execute(
        """
        SELECT id, mapping_version_id, status, artifact_sha256, artifact, created_at
        FROM relationship_plans
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, sim_row["relationship_plan_id"]),
    ).fetchone()
    transformation_row = db.execute(
        """
        SELECT id, artifact_sha256 FROM transformation_runs
        WHERE tenant_id = %s AND project_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, sim_row["transformation_run_id"]),
    ).fetchone()
    accounting = package.get("accounting") or {}
    exclusion_approval = _exclusion_approval_state(
        db,
        scope,
        project_id,
        sim_row["id"],
        sim_row["package_sha256"],
        package.get("exclusions") or [],
    )
    blockers = _readiness_blockers(
        db,
        scope,
        project_id,
        bound=bound,
        mapping_row=mapping_row,
        source_snapshot=source_snapshot,
        source_schema=source_schema,
        target_schema=target_schema,
        plan_row=plan_row,
        accounting=accounting,
        package_for_rules=package,
        package_integrity_ok=package_integrity_ok,
        transformation_row=transformation_row,
        exclusion_approval=exclusion_approval,
    )
    status = SIMULATION_STATUS_READY if not blockers else SIMULATION_STATUS_BLOCKED
    return {
        "status": status,
        "blockers": blockers,
        "blocker_codes": [item["code"] for item in blockers],
        "package_sha256": sim_row["package_sha256"],
        "package_integrity_ok": package_integrity_ok,
        "exclusion_approval": exclusion_approval,
        "stale": any(
            code.startswith("INPUT_CHANGED_")
            or code in {"MAPPING_VERSION_SUPERSEDED", "STALE_SCHEMA", "RULES_VERSION_CHANGED"}
            for code in (item["code"] for item in blockers)
        ),
        "execution_authorized": False,
        "production_authorized": False,
        "note": (
            "Readiness is a recommendation only. It is not execution authorization "
            "and never permits a destination write."
        ),
    }


def create_simulation(
    db,
    scope: ScopeContext,
    project_id: UUID,
    *,
    mapping_version_id: UUID,
    source_snapshot_id: UUID,
    source_schema_snapshot_id: UUID,
    target_schema_snapshot_id: UUID,
    relationship_plan_id: UUID,
    transform_parameters: dict[str, Any] | None = None,
    enum_lookups: dict[str, Any] | None = None,
    excluded_rows: list[dict[str, Any]] | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    require_project_access(
        db,
        scope,
        project_id,
        action="SIMULATION_CREATE",
        allowed_roles={"ANALYST"},
        require_active=True,
        correlation_id=correlation_id,
    )
    config = _validate_config(
        transform_parameters=transform_parameters or {},
        enum_lookups=enum_lookups or {},
        excluded_rows=excluded_rows or [],
    )
    mapping_row = _load_mapping(db, scope, project_id, mapping_version_id)
    source_snapshot = _load_snapshot(db, scope, project_id, source_snapshot_id)
    if source_snapshot["direction"] != "SOURCE":
        raise ApiError(
            422,
            "SIMULATION_SOURCE_DIRECTION_INVALID",
            "Source snapshot must have SOURCE direction.",
        )
    if str(source_snapshot["connection_id"]) != str(mapping_row["source_connection_id"]):
        raise ApiError(
            422,
            "SIMULATION_SOURCE_CONNECTION_MISMATCH",
            "Source snapshot and mapping version must share a source connection.",
        )
    if str(mapping_row["source_schema_snapshot_id"]) != str(source_schema_snapshot_id):
        raise ApiError(
            422,
            "SIMULATION_INPUT_BINDING_MISMATCH",
            "Source schema snapshot must match the mapping version binding.",
        )
    if str(mapping_row["target_schema_snapshot_id"]) != str(target_schema_snapshot_id):
        raise ApiError(
            422,
            "SIMULATION_INPUT_BINDING_MISMATCH",
            "Target schema snapshot must match the mapping version binding.",
        )
    source_schema = _load_schema(db, scope, project_id, source_schema_snapshot_id)
    target_schema = _load_schema(db, scope, project_id, target_schema_snapshot_id)
    if source_schema["direction"] != "SOURCE" or target_schema["direction"] != "DESTINATION":
        raise ApiError(
            422,
            "SIMULATION_SCHEMA_DIRECTION_INVALID",
            "Simulation requires SOURCE source schema and DESTINATION target schema.",
        )
    if source_schema["schema_hash"] != mapping_row["source_schema_hash"]:
        raise ApiError(
            422,
            "SIMULATION_INPUT_BINDING_MISMATCH",
            "Source schema snapshot hash must match the mapping version.",
        )
    if target_schema["schema_hash"] != mapping_row["target_schema_hash"]:
        raise ApiError(
            422,
            "SIMULATION_INPUT_BINDING_MISMATCH",
            "Target schema snapshot hash must match the mapping version.",
        )
    plan_row = _load_plan(db, scope, project_id, relationship_plan_id)
    if str(plan_row["mapping_version_id"]) != str(mapping_row["id"]):
        raise ApiError(
            422,
            "SIMULATION_INPUT_BINDING_MISMATCH",
            "Relationship plan must be bound to the same mapping version.",
        )
    if (
        str(plan_row["source_schema_snapshot_id"]) != str(source_schema_snapshot_id)
        or str(plan_row["target_schema_snapshot_id"]) != str(target_schema_snapshot_id)
    ):
        raise ApiError(
            422,
            "SIMULATION_INPUT_BINDING_MISMATCH",
            "Relationship plan must bind the same source and target schema snapshots.",
        )

    inventory = _load_source_inventory(db, scope, project_id, source_snapshot_id)
    inventory_keys = {
        (str(object_name), int(row_index))
        for object_name, rows in inventory.items()
        for row_index, _row in rows
    }
    for item in config["excluded_rows"]:
        key = (item["source_object"], item["source_row_index"])
        if key not in inventory_keys:
            raise ApiError(
                422,
                "SIMULATION_EXCLUSION_UNKNOWN",
                "An exclusion references a source row that is not in the selected snapshot.",
            )

    run = transformation_service.create_transformation_run(
        db,
        scope,
        project_id,
        mapping_version_id=mapping_version_id,
        source_snapshot_id=source_snapshot_id,
        source_object=None,
        target_object=None,
        transform_parameters=config["transform_parameters"],
        enum_lookups=config["enum_lookups"],
        excluded_rows=config["excluded_rows"],
        relationship_plan=plan_row["artifact"] or {},
        correlation_id=correlation_id,
    )
    artifact = run.get("artifact") or {}
    accounting = _compute_accounting(inventory=inventory, artifact=artifact)

    bound = {
        "mapping_version_id": str(mapping_row["id"]),
        "mapping_artifact_sha256": mapping_row["artifact_sha256"],
        "source_schema_snapshot_id": str(source_schema["id"]),
        "source_schema_hash": source_schema["schema_hash"],
        "target_schema_snapshot_id": str(target_schema["id"]),
        "target_schema_hash": target_schema["schema_hash"],
        "source_connection_id": str(source_snapshot["connection_id"]),
        "target_connection_id": str(mapping_row["target_connection_id"]),
        "source_snapshot_content_hash": source_snapshot["content_hash"],
        "source_snapshot_manifest_sha256": source_snapshot["manifest_sha256"],
        "relationship_plan_artifact_sha256": plan_row["artifact_sha256"],
        "transformation_artifact_sha256": run["artifact_sha256"],
    }
    package_stub = {
        "simulation_rules_version": SIMULATION_RULES_VERSION,
        "transformation_engine_version": TRANSFORMATION_ENGINE_VERSION,
        "transformation_rules_version": TRANSFORMATION_RULES_VERSION,
    }
    proposed_exclusions = [
        {
            "source_object": row.get("source_object"),
            "source_row_index": row.get("source_row_index"),
            "reason": _row_exclusion_reason(row),
        }
        for row in artifact.get("rows") or []
        if row.get("disposition") == "EXCLUDED"
    ]
    blockers = _readiness_blockers(
        db,
        scope,
        project_id,
        bound=bound,
        mapping_row=mapping_row,
        source_snapshot=source_snapshot,
        source_schema=source_schema,
        target_schema=target_schema,
        plan_row=plan_row,
        accounting=accounting,
        package_for_rules=package_stub,
        package_integrity_ok=True,
        proposed_exclusions=proposed_exclusions,
    )
    readiness = {
        "status": SIMULATION_STATUS_READY if not blockers else SIMULATION_STATUS_BLOCKED,
        "blockers": blockers,
        "blocker_codes": [item["code"] for item in blockers],
        "execution_authorized": False,
        "production_authorized": False,
        "note": (
            "Readiness is a recommendation only. It is not execution authorization "
            "and never permits a destination write."
        ),
    }

    mapping_artifact = mapping_row["artifact"] or {}
    target_schema_def = target_schema["normalized_schema"] or {}
    staging_rows: list[dict[str, Any]] = []
    masked_evidence: list[dict[str, Any]] = []
    exclusions: list[dict[str, Any]] = []
    for row in artifact.get("rows") or []:
        source_row = (row.get("source_lineage") or {}).get("source_row") or {}
        destination_row = row.get("destination_row") or {}
        source_key = resolve_source_key(
            source_row=source_row,
            target_object=str(row.get("target_object") or ""),
            mapping_artifact=mapping_artifact,
            target_schema=target_schema_def,
        )
        key_hash = source_key_sha256(source_key)
        masked_evidence.append(
            {
                "source_object": row.get("source_object"),
                "source_row_index": row.get("source_row_index"),
                "target_object": row.get("target_object"),
                "disposition": row.get("disposition"),
                "reason_codes": row.get("reason_codes") or [],
                "validation_errors": row.get("validation_errors") or [],
                "source_key": source_key,
                "source_key_sha256": key_hash,
                "masked_source_row": masked_source_row(source_row),
                "masked_destination_row": masked_source_row(destination_row),
                "row_hash": row.get("row_hash"),
                "source_lineage": {
                    "mapping_version_id": str(mapping_row["id"]),
                    "mapping_artifact_sha256": mapping_row["artifact_sha256"],
                    "source_snapshot_id": str(source_snapshot["id"]),
                    "source_snapshot_version": source_snapshot["version"],
                    "source_snapshot_content_hash": source_snapshot["content_hash"],
                    "target_schema_snapshot_id": str(target_schema["id"]),
                    "target_schema_hash": target_schema["schema_hash"],
                    "relationship_plan_id": str(plan_row["id"]),
                    "relationship_plan_artifact_sha256": plan_row["artifact_sha256"],
                    "transformation_run_id": str(run["id"]),
                    "transformation_artifact_sha256": run["artifact_sha256"],
                    "transformation_engine_version": TRANSFORMATION_ENGINE_VERSION,
                    "transformation_rules_version": TRANSFORMATION_RULES_VERSION,
                    "simulation_engine_version": SIMULATION_ENGINE_VERSION,
                    "simulation_rules_version": SIMULATION_RULES_VERSION,
                },
            }
        )
        if row.get("disposition") == "EXCLUDED":
            exclusions.append(
                {
                    "source_object": row.get("source_object"),
                    "source_row_index": row.get("source_row_index"),
                    "target_object": row.get("target_object"),
                    "reason_codes": row.get("reason_codes") or [],
                    "reason": _row_exclusion_reason(row),
                    "masked_source_row": masked_source_row(source_row),
                }
            )
        if row.get("disposition") != "TRANSFORMED":
            continue
        staging_rows.append(
            {
                "target_object": row.get("target_object"),
                "destination_row": destination_row,
                "source_object": row.get("source_object"),
                "source_row_index": row.get("source_row_index"),
                "source_key": source_key,
                "source_key_sha256": key_hash,
                "row_hash": row.get("row_hash"),
                "mapping_version_id": str(mapping_row["id"]),
                "mapping_artifact_sha256": mapping_row["artifact_sha256"],
                "source_snapshot_id": str(source_snapshot["id"]),
                "source_snapshot_version": source_snapshot["version"],
                "source_snapshot_content_hash": source_snapshot["content_hash"],
                "target_schema_snapshot_id": str(target_schema["id"]),
                "relationship_plan_id": str(plan_row["id"]),
                "relationship_plan_artifact_sha256": plan_row["artifact_sha256"],
                "transformation_run_id": str(run["id"]),
                "transformation_artifact_sha256": run["artifact_sha256"],
                "engine_version": TRANSFORMATION_ENGINE_VERSION,
                "rules_version": TRANSFORMATION_RULES_VERSION,
            }
        )

    domains = list(mapping_artifact.get("domains") or [])
    dependency_plan = {
        "plan_id": str(plan_row["id"]),
        "planner_version": plan_row.get("planner_version"),
        "cycle_strategy": plan_row.get("cycle_strategy"),
        "status": plan_row["status"],
        "artifact_sha256": plan_row["artifact_sha256"],
        "summary": plan_row.get("summary") or {},
        "artifact": plan_row["artifact"] or {},
    }
    package_body: dict[str, Any] = {
        "simulation_engine_version": SIMULATION_ENGINE_VERSION,
        "simulation_rules_version": SIMULATION_RULES_VERSION,
        "transformation_engine_version": TRANSFORMATION_ENGINE_VERSION,
        "transformation_rules_version": TRANSFORMATION_RULES_VERSION,
        "tenant_id": str(scope.tenant_id),
        "project_id": str(project_id),
        "domain": domains[0] if domains else None,
        "domains": domains,
        "inputs": {
            "mapping_version_id": str(mapping_row["id"]),
            "mapping_artifact_sha256": mapping_row["artifact_sha256"],
            "source_snapshot_id": str(source_snapshot["id"]),
            "source_snapshot_version": source_snapshot["version"],
            "source_snapshot_content_hash": source_snapshot["content_hash"],
            "source_snapshot_manifest_sha256": source_snapshot["manifest_sha256"],
            "source_schema_snapshot_id": str(source_schema["id"]),
            "source_schema_hash": source_schema["schema_hash"],
            "target_schema_snapshot_id": str(target_schema["id"]),
            "target_schema_hash": target_schema["schema_hash"],
            "relationship_plan_id": str(plan_row["id"]),
            "relationship_plan_artifact_sha256": plan_row["artifact_sha256"],
            "relationship_plan_status": plan_row["status"],
            "transformation_run_id": str(run["id"]),
            "transformation_artifact_sha256": run["artifact_sha256"],
        },
        "config": config,
        "accounting": accounting,
        "readiness": readiness,
        "staging_rows": staging_rows,
        "masked_row_evidence": masked_evidence,
        "exclusions": exclusions,
        "dependency_plan": dependency_plan,
        "known_limitations": KNOWN_LIMITATIONS,
        "zero_write": {
            "destination_writes_observed": 0,
            "no_destination_write": True,
            "destination_adapter_used": False,
            "destination_connection_touched": False,
        },
        "execution_authorization": {
            "migration_execution_authorized": False,
            "production_authorized": False,
            "note": "Simulation readiness and signoff do not grant execution permission.",
        },
        "migration_execution_authorized": False,
        "production_authorized": False,
    }
    package_body["manifest"] = build_manifest(package_body)
    package_sha256 = canonical_package_hash(package_body)
    package_body["package_sha256"] = package_sha256

    summary = {
        "domain": package_body["domain"],
        "selected_source_rows": accounting["selected_source_rows"],
        "staging_row_count": len(staging_rows),
        "transformed_count": accounting["transformed"],
        "held_count": accounting["held"],
        "rejected_count": accounting["rejected"],
        "excluded_count": accounting["excluded"],
        "unexplained_rows": accounting["unexplained_rows"],
        "reconciled": accounting["reconciled"],
        "readiness_status": readiness["status"],
        "blocker_codes": readiness["blocker_codes"],
        "zero_destination_writes": True,
        "migration_execution_authorized": False,
    }
    with db.transaction():
        row = db.execute(
            f"""
            INSERT INTO simulation_runs (
                tenant_id, project_id, mapping_version_id, mapping_artifact_sha256,
                source_connection_id, source_snapshot_id, source_snapshot_version,
                source_snapshot_content_hash, source_snapshot_manifest_sha256,
                source_schema_snapshot_id, source_schema_hash,
                target_connection_id, target_schema_snapshot_id, target_schema_hash,
                relationship_plan_id, relationship_plan_artifact_sha256,
                transformation_run_id, transformation_artifact_sha256,
                engine_version, rules_version, status, package_sha256, package,
                readiness, config, summary, created_by_membership_id
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            RETURNING {SIM_COLUMNS}
            """,
            (
                scope.tenant_id,
                project_id,
                mapping_row["id"],
                mapping_row["artifact_sha256"],
                source_snapshot["connection_id"],
                source_snapshot["id"],
                source_snapshot["version"],
                source_snapshot["content_hash"],
                source_snapshot["manifest_sha256"],
                source_schema["id"],
                source_schema["schema_hash"],
                mapping_row["target_connection_id"],
                target_schema["id"],
                target_schema["schema_hash"],
                plan_row["id"],
                plan_row["artifact_sha256"],
                run["id"],
                run["artifact_sha256"],
                SIMULATION_ENGINE_VERSION,
                SIMULATION_RULES_VERSION,
                readiness["status"],
                package_sha256,
                Jsonb(package_body),
                Jsonb(readiness),
                Jsonb(config),
                Jsonb(summary),
                scope.membership_id,
            ),
        ).fetchone()
        _audit(
            db,
            scope,
            project_id,
            action="SIMULATION_CREATED",
            entity_type="SIMULATION_RUN",
            entity_id=row["id"],
            correlation_id=correlation_id,
            metadata={
                "simulation_id": row["id"],
                "mapping_version_id": mapping_row["id"],
                "source_snapshot_id": source_snapshot["id"],
                "relationship_plan_id": plan_row["id"],
                "transformation_run_id": run["id"],
                "package_sha256": package_sha256,
                "status": readiness["status"],
                "blocker_codes": readiness["blocker_codes"],
                "summary": summary,
                "zero_write": True,
                "migration_execution_authorized": False,
            },
        )
    return _simulation_dict(db, scope, project_id, row)


def _signoff_state(
    db,
    scope: ScopeContext,
    project_id: UUID,
    sim_row: dict[str, Any],
    readiness: dict[str, Any],
) -> dict[str, Any]:
    row = db.execute(
        f"""
        SELECT {SIGNOFF_COLUMNS} FROM simulation_signoffs
        WHERE tenant_id = %s AND project_id = %s AND simulation_id = %s
        ORDER BY created_at DESC, id DESC LIMIT 1
        """,
        (scope.tenant_id, project_id, sim_row["id"]),
    ).fetchone()
    if row is None:
        return {
            "signoff_status": "NOT_SIGNED_OFF",
            "valid": False,
            "signoff": None,
            "stale_reasons": [],
        }
    stale_reasons: list[str] = []
    if row["package_sha256"] != sim_row["package_sha256"]:
        stale_reasons.append("SIGNOFF_PACKAGE_MISMATCH")
    if row["package_sha256"] != (readiness.get("package_sha256") or ""):
        if "SIGNOFF_PACKAGE_MISMATCH" not in stale_reasons:
            stale_reasons.append("SIGNOFF_PACKAGE_MISMATCH")
    if row["decision"] != SIGN_OFF_APPROVED:
        stale_reasons.append("SIGNOFF_NOT_APPROVED")
    if readiness["status"] != SIMULATION_STATUS_READY:
        stale_reasons.extend(
            code for code in readiness.get("blocker_codes") or [] if code not in stale_reasons
        )
    signoff = {
        "id": str(row["id"]),
        "simulation_id": str(row["simulation_id"]),
        "package_sha256": row["package_sha256"],
        "decision": row["decision"],
        "reason": row["reason"],
        "author_membership_id": str(row["author_membership_id"]),
        "author_user_id": str(row["author_user_id"]),
        "reviewer_membership_id": str(row["reviewer_membership_id"]),
        "reviewer_user_id": str(row["reviewer_user_id"]),
        "created_at": _iso(row["created_at"]),
        "valid": not stale_reasons,
        "stale_reasons": stale_reasons,
    }
    if row["decision"] != SIGN_OFF_APPROVED:
        status = "SIGNED_OFF_RETURNED"
    elif stale_reasons:
        status = "SIGNED_OFF_STALE"
    else:
        status = "SIGNED_OFF_VALID"
    return {
        "signoff_status": status,
        "valid": not stale_reasons,
        "signoff": signoff,
        "stale_reasons": stale_reasons,
    }


def _simulation_dict(
    db,
    scope: ScopeContext,
    project_id: UUID,
    row: dict[str, Any],
) -> dict[str, Any]:
    package = row["package"] or {}
    readiness = _runtime_readiness(db, scope, project_id, row)
    signoff_state = _signoff_state(db, scope, project_id, row, readiness)
    return {
        "id": str(row["id"]),
        "tenant_id": str(row["tenant_id"]),
        "project_id": str(row["project_id"]),
        "mapping_version_id": str(row["mapping_version_id"]),
        "mapping_artifact_sha256": row["mapping_artifact_sha256"],
        "source_snapshot_id": str(row["source_snapshot_id"]),
        "source_snapshot_version": row["source_snapshot_version"],
        "source_schema_snapshot_id": str(row["source_schema_snapshot_id"]),
        "target_schema_snapshot_id": str(row["target_schema_snapshot_id"]),
        "relationship_plan_id": str(row["relationship_plan_id"]),
        "transformation_run_id": str(row["transformation_run_id"]),
        "engine_version": row["engine_version"],
        "rules_version": row["rules_version"],
        "status": readiness["status"],
        "stored_status": row["status"],
        "package_sha256": row["package_sha256"],
        "summary": row["summary"],
        "config": row["config"],
        "accounting": package.get("accounting") or {},
        "manifest": package.get("manifest") or {},
        "masked_row_evidence": package.get("masked_row_evidence") or [],
        "exclusions": package.get("exclusions") or [],
        "exclusion_approval": readiness.get("exclusion_approval")
        or _exclusion_approval_state(
            db,
            scope,
            project_id,
            row["id"],
            row["package_sha256"],
            package.get("exclusions") or [],
        ),
        "dependency_plan": {
            "plan_id": (package.get("dependency_plan") or {}).get("plan_id"),
            "status": (package.get("dependency_plan") or {}).get("status"),
            "artifact_sha256": (package.get("dependency_plan") or {}).get("artifact_sha256"),
            "summary": (package.get("dependency_plan") or {}).get("summary"),
            "artifact": (package.get("dependency_plan") or {}).get("artifact"),
        },
        "known_limitations": package.get("known_limitations") or KNOWN_LIMITATIONS,
        "zero_write": package.get("zero_write") or {},
        "execution_authorization": package.get("execution_authorization") or {},
        "migration_execution_authorized": False,
        "production_authorized": False,
        "readiness": readiness,
        "signoff": signoff_state,
        "created_by_membership_id": str(row["created_by_membership_id"]),
        "created_at": _iso(row["created_at"]),
    }


def list_simulations(db, scope, project_id, *, correlation_id=None):
    require_project_access(
        db, scope, project_id, action="SIMULATION_LIST", correlation_id=correlation_id
    )
    rows = db.execute(
        f"""
        SELECT {SIM_COLUMNS} FROM simulation_runs
        WHERE tenant_id = %s AND project_id = %s
        ORDER BY created_at DESC, id DESC LIMIT 100
        """,
        (scope.tenant_id, project_id),
    ).fetchall()
    return [_simulation_dict(db, scope, project_id, row) for row in rows]


def get_simulation(db, scope, project_id, simulation_id, *, correlation_id=None):
    require_project_access(
        db, scope, project_id, action="SIMULATION_READ", correlation_id=correlation_id
    )
    row = _load_simulation(db, scope, project_id, simulation_id)
    return _simulation_dict(db, scope, project_id, row)


def get_simulation_readiness(db, scope, project_id, simulation_id, *, correlation_id=None):
    require_project_access(
        db, scope, project_id, action="SIMULATION_READINESS_READ", correlation_id=correlation_id
    )
    row = _load_simulation(db, scope, project_id, simulation_id)
    readiness = _runtime_readiness(db, scope, project_id, row)
    readiness["signoff"] = _signoff_state(db, scope, project_id, row, readiness)
    return readiness


def record_signoff(
    db,
    scope: ScopeContext,
    project_id: UUID,
    simulation_id: UUID,
    *,
    decision: str,
    reason: str | None,
    expected_package_sha256: str,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    require_project_access(
        db,
        scope,
        project_id,
        action="SIMULATION_SIGNOFF_CREATE",
        allowed_roles={"REVIEWER"},
        require_active=True,
        correlation_id=correlation_id,
    )
    if decision not in (SIGN_OFF_APPROVED, SIGN_OFF_RETURNED):
        raise ApiError(
            422,
            "SIGN_OFF_DECISION_INVALID",
            "Signoff decision must be APPROVED or RETURNED.",
        )
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise ApiError(422, "SIGN_OFF_REASON_REQUIRED", "A signoff decision requires a reason.")
    if len(clean_reason) > 500 or any(ord(ch) < 32 for ch in clean_reason):
        raise ApiError(
            422,
            "SIGN_OFF_REASON_INVALID",
            "Reason must be at most 500 characters without control characters.",
        )
    row = _load_simulation(db, scope, project_id, simulation_id)
    readiness = _runtime_readiness(db, scope, project_id, row)
    if not readiness["package_integrity_ok"] or expected_package_sha256 != row["package_sha256"]:
        _audit(
            db,
            scope,
            project_id,
            action="SIMULATION_SIGNOFF_BLOCKED",
            entity_type="SIMULATION_RUN",
            entity_id=simulation_id,
            correlation_id=correlation_id,
            metadata={
                "reason_code": "PACKAGE_CHECKSUM_MISMATCH",
                "simulation_id": simulation_id,
                "expected_package_sha256": expected_package_sha256,
                "stored_package_sha256": row["package_sha256"],
            },
        )
        raise ApiError(
            409,
            "PACKAGE_CHECKSUM_MISMATCH",
            "The submitted package checksum does not match the immutable simulation package.",
        )
    if decision == SIGN_OFF_APPROVED and readiness["status"] != SIMULATION_STATUS_READY:
        _audit(
            db,
            scope,
            project_id,
            action="SIMULATION_SIGNOFF_BLOCKED",
            entity_type="SIMULATION_RUN",
            entity_id=simulation_id,
            correlation_id=correlation_id,
            metadata={
                "reason_code": "SIMULATION_NOT_READY",
                "simulation_id": simulation_id,
                "blocker_codes": readiness["blocker_codes"],
            },
        )
        raise ApiError(
            409,
            "SIMULATION_NOT_READY",
            "Blocked simulations cannot be signed off as approved.",
        )
    author_user_id = db.execute(
        "SELECT user_id FROM memberships WHERE tenant_id = %s AND id = %s",
        (scope.tenant_id, row["created_by_membership_id"]),
    ).fetchone()["user_id"]
    if str(author_user_id) == str(scope.user_id):
        raise ApiError(
            403,
            "SELF_APPROVAL_NOT_ALLOWED",
            "The simulation author cannot sign off their own simulation package.",
        )
    try:
        with db.transaction():
            signoff_row = db.execute(
                f"""
                INSERT INTO simulation_signoffs (
                    tenant_id, project_id, simulation_id, package_sha256, decision,
                    reason, author_membership_id, author_user_id,
                    reviewer_membership_id, reviewer_user_id
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING {SIGNOFF_COLUMNS}
                """,
                (
                    scope.tenant_id,
                    project_id,
                    simulation_id,
                    row["package_sha256"],
                    decision,
                    clean_reason,
                    row["created_by_membership_id"],
                    author_user_id,
                    scope.membership_id,
                    scope.user_id,
                ),
            ).fetchone()
            _audit(
                db,
                scope,
                project_id,
                action="SIMULATION_SIGNOFF_RECORDED",
                entity_type="SIMULATION_SIGNOFF",
                entity_id=signoff_row["id"],
                correlation_id=correlation_id,
                metadata={
                    "simulation_id": simulation_id,
                    "signoff_id": signoff_row["id"],
                    "decision": decision,
                    "package_sha256": row["package_sha256"],
                    "readiness_status": readiness["status"],
                    "independent_reviewer": True,
                    "execution_authorized": False,
                },
            )
    except psycopg.errors.UniqueViolation as exc:
        raise ApiError(
            409,
            "SIGNOFF_EXISTS",
            "This simulation package already has a recorded signoff. Create a new simulation for changes.",
        ) from exc
    readiness = _runtime_readiness(db, scope, project_id, row)
    return _signoff_state(db, scope, project_id, row, readiness)


def record_exclusion_approval(
    db,
    scope: ScopeContext,
    project_id: UUID,
    simulation_id: UUID,
    *,
    decision: str,
    reason: str | None,
    expected_package_sha256: str,
    expected_exclusion_set_sha256: str,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    require_project_access(
        db,
        scope,
        project_id,
        action="SIMULATION_EXCLUSION_APPROVAL_CREATE",
        allowed_roles={"REVIEWER"},
        require_active=True,
        correlation_id=correlation_id,
    )
    if decision not in (EXCLUSION_APPROVAL_APPROVED, EXCLUSION_APPROVAL_RETURNED):
        raise ApiError(
            422,
            "EXCLUSION_APPROVAL_DECISION_INVALID",
            "Exclusion approval decision must be APPROVED or RETURNED.",
        )
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise ApiError(
            422,
            "EXCLUSION_APPROVAL_REASON_REQUIRED",
            "An exclusion approval decision requires a reason.",
        )
    if len(clean_reason) > 500 or any(ord(ch) < 32 for ch in clean_reason):
        raise ApiError(
            422,
            "EXCLUSION_APPROVAL_REASON_INVALID",
            "Reason must be at most 500 characters without control characters.",
        )
    row = _load_simulation(db, scope, project_id, simulation_id)
    package = row["package"] or {}
    exclusions = _canonical_exclusions(package.get("exclusions") or [])
    digest = sha256_json(exclusions)
    if not exclusions:
        raise ApiError(
            409,
            "NO_EXCLUSIONS_TO_APPROVE",
            "This simulation package has no proposed exclusions to approve.",
        )
    package_integrity_ok = canonical_package_hash(package) == row["package_sha256"]
    if not package_integrity_ok or expected_package_sha256 != row["package_sha256"]:
        _audit(
            db,
            scope,
            project_id,
            action="SIMULATION_EXCLUSION_APPROVAL_BLOCKED",
            entity_type="SIMULATION_RUN",
            entity_id=simulation_id,
            correlation_id=correlation_id,
            metadata={
                "reason_code": "PACKAGE_CHECKSUM_MISMATCH",
                "simulation_id": simulation_id,
                "expected_package_sha256": expected_package_sha256,
                "stored_package_sha256": row["package_sha256"],
            },
        )
        raise ApiError(
            409,
            "PACKAGE_CHECKSUM_MISMATCH",
            "The submitted package checksum does not match the immutable simulation package.",
        )
    if expected_exclusion_set_sha256 != digest:
        _audit(
            db,
            scope,
            project_id,
            action="SIMULATION_EXCLUSION_APPROVAL_BLOCKED",
            entity_type="SIMULATION_RUN",
            entity_id=simulation_id,
            correlation_id=correlation_id,
            metadata={
                "reason_code": "EXCLUSION_SET_MISMATCH",
                "simulation_id": simulation_id,
                "expected_exclusion_set_sha256": expected_exclusion_set_sha256,
                "actual_exclusion_set_sha256": digest,
            },
        )
        raise ApiError(
            409,
            "EXCLUSION_SET_MISMATCH",
            "The submitted exclusion set checksum does not match the exact proposed exclusion rows and reasons.",
        )
    author_user_id = db.execute(
        "SELECT user_id FROM memberships WHERE tenant_id = %s AND id = %s",
        (scope.tenant_id, row["created_by_membership_id"]),
    ).fetchone()["user_id"]
    if str(author_user_id) == str(scope.user_id):
        raise ApiError(
            403,
            "SELF_APPROVAL_NOT_ALLOWED",
            "The simulation author cannot approve their own proposed exclusions.",
        )
    try:
        with db.transaction():
            approval_row = db.execute(
                f"""
                INSERT INTO simulation_exclusion_approvals (
                    tenant_id, project_id, simulation_id, package_sha256,
                    exclusion_set_sha256, decision, reason, exclusions,
                    author_membership_id, author_user_id,
                    reviewer_membership_id, reviewer_user_id
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING {EXCLUSION_APPROVAL_COLUMNS}
                """,
                (
                    scope.tenant_id,
                    project_id,
                    simulation_id,
                    row["package_sha256"],
                    digest,
                    decision,
                    clean_reason,
                    Jsonb(exclusions),
                    row["created_by_membership_id"],
                    author_user_id,
                    scope.membership_id,
                    scope.user_id,
                ),
            ).fetchone()
            _audit(
                db,
                scope,
                project_id,
                action="SIMULATION_EXCLUSION_APPROVAL_RECORDED",
                entity_type="SIMULATION_EXCLUSION_APPROVAL",
                entity_id=approval_row["id"],
                correlation_id=correlation_id,
                metadata={
                    "simulation_id": simulation_id,
                    "exclusion_approval_id": approval_row["id"],
                    "decision": decision,
                    "package_sha256": row["package_sha256"],
                    "exclusion_set_sha256": digest,
                    "excluded_count": len(exclusions),
                    "independent_reviewer": True,
                    "execution_authorized": False,
                },
            )
    except psycopg.errors.UniqueViolation as exc:
        raise ApiError(
            409,
            "EXCLUSION_APPROVAL_EXISTS",
            "This simulation package already has a recorded exclusion approval. Create a new simulation for changes.",
        ) from exc
    return _exclusion_approval_state(
        db,
        scope,
        project_id,
        simulation_id,
        row["package_sha256"],
        package.get("exclusions") or [],
    )


def _export_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "tenant_id": str(row["tenant_id"]),
        "project_id": str(row["project_id"]),
        "simulation_id": str(row["simulation_id"]),
        "signoff_id": str(row["signoff_id"]),
        "package_sha256": row["package_sha256"],
        "export_sha256": row["export_sha256"],
        "row_count": row["row_count"],
        "export_manifest": row["export_manifest"] or {},
        "created_by_membership_id": str(row["created_by_membership_id"]),
        "created_at": _iso(row["created_at"]),
        "migration_execution_authorized": False,
        "production_authorized": False,
    }


def create_export(
    db,
    scope: ScopeContext,
    project_id: UUID,
    simulation_id: UUID,
    *,
    expected_package_sha256: str,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    require_project_access(
        db,
        scope,
        project_id,
        action="SIMULATION_EXPORT_CREATE",
        allowed_roles={"REVIEWER"},
        require_active=True,
        correlation_id=correlation_id,
    )
    row = _load_simulation(db, scope, project_id, simulation_id)
    package = row["package"] or {}
    readiness = _runtime_readiness(db, scope, project_id, row)
    if not readiness["package_integrity_ok"] or expected_package_sha256 != row["package_sha256"]:
        _audit(
            db,
            scope,
            project_id,
            action="SIMULATION_EXPORT_BLOCKED",
            entity_type="SIMULATION_RUN",
            entity_id=simulation_id,
            correlation_id=correlation_id,
            metadata={
                "reason_code": "PACKAGE_CHECKSUM_MISMATCH",
                "simulation_id": simulation_id,
            },
        )
        raise ApiError(
            409,
            "PACKAGE_CHECKSUM_MISMATCH",
            "The submitted package checksum does not match the immutable simulation package.",
        )
    if readiness["status"] != SIMULATION_STATUS_READY:
        raise ApiError(
            409,
            "SIMULATION_NOT_READY",
            "Only a READY_FOR_APPROVAL package with no blockers can be exported.",
        )
    signoff_state = _signoff_state(db, scope, project_id, row, readiness)
    if not signoff_state["valid"] or not signoff_state["signoff"]:
        raise ApiError(
            409,
            "SIMULATION_SIGNOFF_REQUIRED",
            "A valid independent reviewer signoff for this exact package is required before export.",
        )
    signoff = signoff_state["signoff"]
    staging_rows = list(package.get("staging_rows") or [])
    export_artifact: dict[str, Any] = {
        "export_engine_version": SIMULATION_ENGINE_VERSION,
        "rules_version": SIMULATION_RULES_VERSION,
        "tenant_id": str(scope.tenant_id),
        "project_id": str(project_id),
        "simulation_id": str(simulation_id),
        "package_sha256": row["package_sha256"],
        "signoff_id": signoff["id"],
        "signoff_package_sha256": signoff["package_sha256"],
        "staging_rows": staging_rows,
        "exports_only_transformed_eligible": True,
        "row_count": len(staging_rows),
        "manifest": package.get("manifest") or {},
        "accounting": package.get("accounting") or {},
        "dependency_plan": package.get("dependency_plan") or {},
        "masked_row_evidence": package.get("masked_row_evidence") or [],
        "exclusions": package.get("exclusions") or [],
        "exclusion_approval": readiness.get("exclusion_approval") or {},
        "known_limitations": package.get("known_limitations") or KNOWN_LIMITATIONS,
        "readiness": readiness,
        "zero_write": {
            "destination_writes_observed": 0,
            "no_destination_write": True,
            "destination_adapter_used": False,
            "destination_connection_touched": False,
        },
        "execution_authorization": {
            "migration_execution_authorized": False,
            "production_authorized": False,
            "note": "Export is an evidence package only. It does not authorize or execute migration.",
        },
        "migration_execution_authorized": False,
        "production_authorized": False,
    }
    export_sha256 = canonical_export_hash(export_artifact)
    export_artifact["export_sha256"] = export_sha256
    with db.transaction():
        export_row = db.execute(
            f"""
            INSERT INTO simulation_exports (
                tenant_id, project_id, simulation_id, signoff_id, package_sha256,
                export_sha256, row_count, export_manifest, created_by_membership_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {EXPORT_COLUMNS}
            """,
            (
                scope.tenant_id,
                project_id,
                simulation_id,
                signoff["id"],
                row["package_sha256"],
                export_sha256,
                len(staging_rows),
                Jsonb(export_artifact),
                scope.membership_id,
            ),
        ).fetchone()
        _audit(
            db,
            scope,
            project_id,
            action="SIMULATION_EXPORTED",
            entity_type="SIMULATION_EXPORT",
            entity_id=export_row["id"],
            correlation_id=correlation_id,
            metadata={
                "simulation_id": simulation_id,
                "export_id": export_row["id"],
                "signoff_id": signoff["id"],
                "package_sha256": row["package_sha256"],
                "export_sha256": export_sha256,
                "row_count": len(staging_rows),
                "exports_only_transformed_eligible": True,
                "zero_destination_writes": True,
                "migration_execution_authorized": False,
            },
        )
    return _export_dict(export_row)


def list_exports(db, scope, project_id, simulation_id, *, correlation_id=None):
    require_project_access(
        db,
        scope,
        project_id,
        action="SIMULATION_EXPORT_LIST",
        allowed_roles={"REVIEWER"},
        require_active=True,
        correlation_id=correlation_id,
    )
    _load_simulation(db, scope, project_id, simulation_id)
    rows = db.execute(
        f"""
        SELECT {EXPORT_COLUMNS} FROM simulation_exports
        WHERE tenant_id = %s AND project_id = %s AND simulation_id = %s
        ORDER BY created_at DESC, id DESC LIMIT 100
        """,
        (scope.tenant_id, project_id, simulation_id),
    ).fetchall()
    _audit(
        db,
        scope,
        project_id,
        action="SIMULATION_EXPORT_LISTED",
        entity_type="SIMULATION_RUN",
        entity_id=simulation_id,
        correlation_id=correlation_id,
        metadata={
            "simulation_id": simulation_id,
            "export_count": len(rows),
            "reviewer_only": True,
        },
    )
    return [_export_dict(row) for row in rows]


def get_export(db, scope, project_id, simulation_id, export_id, *, correlation_id=None):
    require_project_access(
        db,
        scope,
        project_id,
        action="SIMULATION_EXPORT_READ",
        allowed_roles={"REVIEWER"},
        require_active=True,
        correlation_id=correlation_id,
    )
    _load_simulation(db, scope, project_id, simulation_id)
    row = db.execute(
        f"""
        SELECT {EXPORT_COLUMNS} FROM simulation_exports
        WHERE tenant_id = %s AND project_id = %s AND simulation_id = %s AND id = %s
        """,
        (scope.tenant_id, project_id, simulation_id, export_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "SIMULATION_EXPORT_NOT_FOUND", "Simulation export was not found.")
    _audit(
        db,
        scope,
        project_id,
        action="SIMULATION_EXPORT_READ",
        entity_type="SIMULATION_EXPORT",
        entity_id=export_id,
        correlation_id=correlation_id,
        metadata={
            "simulation_id": simulation_id,
            "export_id": export_id,
            "package_sha256": row["package_sha256"],
            "export_sha256": row["export_sha256"],
            "reviewer_only": True,
        },
    )
    return _export_dict(row)
