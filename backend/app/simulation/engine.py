"""P08 deterministic zero-write simulation package helpers.

No destination adapter or write path exists in this package. Packages contain
destination-shaped staging rows, manifests with checksums, masked row evidence
and explicit limitations. Readiness is a recommendation only and never grants
migration execution permission.
"""

from __future__ import annotations

from typing import Any

from app.discovery.masking import classify_columns, mask_value
from app.transformation.engine import canonical_json, sha256_json

SIMULATION_ENGINE_VERSION = "p08-simulation-v1"
SIMULATION_RULES_VERSION = "p08-rules-v1"
SIMULATION_STATUS_READY = "READY_FOR_APPROVAL"
SIMULATION_STATUS_BLOCKED = "BLOCKED"
SIGN_OFF_APPROVED = "APPROVED"
SIGN_OFF_RETURNED = "RETURNED"

KNOWN_LIMITATIONS = [
    "Zero-write simulation only. No destination write or migration execution is authorized.",
    "Readiness is a recommendation for review. Reviewer signoff does not grant execution permission.",
    "Decimal exactness remains registered under GAP-P07-02 and is not qualified by these fixtures.",
    "Destination composite constraints and full constraint coverage remain registered under GAP-P07-05.",
    "Synthetic fixtures only. No real customer data or production qualification is authorized.",
    "Transformation UI/UX remains deferred under GAP-P07-08; P08 introduces backend APIs only.",
    "Performance and scalability qualification is deferred under GAP-P07-09 and GAP-P08-01.",
    "Sensitive transformation evidence masking remains provisional under GAP-P07-10; source-key masking before real customer data is registered under GAP-P08-04.",
    "Proposed exclusions require an independent reviewer approval bound to the exact package, rows and reasons before readiness; unapproved proposals block readiness.",
    "Atomic readiness locking during signoff/export is registered under GAP-P08-03.",
    "Source snapshot row-integrity re-verification before execution is registered under GAP-P08-05.",
    "Simulation engine version invalidation is registered under GAP-P08-06.",
    "Exact approval and identity-registry binding before execution is registered under GAP-P08-07.",
    "Export retention, encryption and distribution policy is registered under GAP-P08-02.",
]


def canonical_package_hash(package: dict[str, Any]) -> str:
    payload = {key: value for key, value in package.items() if key != "package_sha256"}
    return sha256_json(payload)


def canonical_export_hash(export_artifact: dict[str, Any]) -> str:
    payload = {key: value for key, value in export_artifact.items() if key != "export_sha256"}
    return sha256_json(payload)


def masked_source_row(row: dict[str, Any]) -> dict[str, Any]:
    """Return a deterministic masked copy of a source row for reviewer evidence."""
    columns = sorted(str(key) for key in row.keys())
    rules = classify_columns(columns, [row])
    masked: dict[str, Any] = {}
    for column in columns:
        value = row.get(column)
        rule = rules.get(column)
        masked[column] = mask_value(value, rule) if rule else value
    return masked


def target_object_defs(target_schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(obj.get("name") or ""): obj
        for obj in target_schema.get("objects") or []
        if str(obj.get("name") or "")
    }


def resolve_source_key(
    *,
    source_row: dict[str, Any],
    target_object: str,
    mapping_artifact: dict[str, Any],
    target_schema: dict[str, Any],
) -> dict[str, Any]:
    """Derive the source key used for a destination object from its PK mapping."""
    obj = target_object_defs(target_schema).get(target_object) or {}
    primary_key = [str(col) for col in obj.get("primary_key") or []]
    if not primary_key:
        return {}
    fields = mapping_artifact.get("fields") or []
    key_parts: dict[str, Any] = {}
    for column in primary_key:
        matched = None
        for field in fields:
            target_field = str(field.get("target_field") or "")
            if target_field == f"{target_object}.{column}":
                matched = field
                break
        if matched is None or not matched.get("source_field"):
            key_parts[column] = None
            continue
        source_name = str(matched.get("source_field")).rsplit(".", 1)[-1]
        key_parts[column] = source_row.get(source_name)
    return key_parts


def source_key_sha256(source_key: dict[str, Any]) -> str:
    return sha256_json(source_key)


def build_manifest(package_body: dict[str, Any]) -> dict[str, Any]:
    """Build file-style manifest entries with independent SHA-256 checksums."""
    files = []

    def add(path: str, value: Any, row_count: int | None = None) -> None:
        entry = {
            "path": path,
            "sha256": sha256_json(value),
            "bytes": len(canonical_json(value).encode("utf-8")),
        }
        if row_count is not None:
            entry["row_count"] = row_count
        files.append(entry)

    add("staging_rows.json", package_body.get("staging_rows") or [], len(package_body.get("staging_rows") or []))
    add("accounting.json", package_body.get("accounting") or {})
    add("masked_row_evidence.json", package_body.get("masked_row_evidence") or [])
    add("exclusions.json", package_body.get("exclusions") or [])
    add("dependency_plan.json", package_body.get("dependency_plan") or {})
    add("readiness.json", package_body.get("readiness") or {})
    add("limitations.json", package_body.get("known_limitations") or [])
    return {
        "manifest_version": "1.0",
        "row_manifest": [
            {
                "source_object": row.get("source_object"),
                "source_row_index": row.get("source_row_index"),
                "target_object": row.get("target_object"),
                "row_hash": row.get("row_hash"),
                "source_key_sha256": row.get("source_key_sha256"),
            }
            for row in package_body.get("staging_rows") or []
        ],
        "files": files,
    }
