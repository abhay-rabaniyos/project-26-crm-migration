"""P03-W01 normalized schema registry and P03-W03 schema drift comparison.

Native types are preserved as text. Normalization is additive only: unknown or
unsupported types are flagged and never coerced. Declared database constraints
are distinguished from inferred candidate keys and explicit UNKNOWN evidence.
"""

from __future__ import annotations

import re
from typing import Any

from app.connectors.base import sha256_hex

REGISTRY_VERSION = "p03-schema-v1"

_SUPPORTED_TYPES: dict[str, tuple[str, str]] = {
    "text": ("text", "string"),
    "character varying": ("text", "string"),
    "varchar": ("text", "string"),
    "character": ("text", "string"),
    "char": ("text", "string"),
    "bpchar": ("text", "string"),
    "citext": ("text", "string"),
    "name": ("text", "string"),
    "smallint": ("integer", "integer"),
    "integer": ("integer", "integer"),
    "int": ("integer", "integer"),
    "int2": ("integer", "integer"),
    "int4": ("integer", "integer"),
    "int8": ("integer", "integer"),
    "bigint": ("integer", "integer"),
    "numeric": ("numeric", "numeric"),
    "decimal": ("numeric", "numeric"),
    "real": ("numeric", "numeric"),
    "float4": ("numeric", "numeric"),
    "float8": ("numeric", "numeric"),
    "double precision": ("numeric", "numeric"),
    "money": ("numeric", "numeric"),
    "boolean": ("boolean", "boolean"),
    "bool": ("boolean", "boolean"),
    "date": ("date", "date"),
    "timestamp": ("timestamp", "timestamp"),
    "time": ("time", "time"),
    "uuid": ("uuid", "uuid"),
    "json": ("json", "json"),
    "jsonb": ("json", "json"),
    "bytea": ("binary", "binary"),
}

_LENGTH_BASES = {"character varying", "varchar", "character", "char", "bpchar"}
_NUMERIC_BASES = {"numeric", "decimal"}


def _parse_native_type(native_type: str) -> dict[str, Any]:
    raw = (native_type or "").strip()
    lowered = raw.lower()
    array = lowered.endswith("[]")
    if array:
        lowered = lowered[:-2].strip()

    timezone: bool | None = None
    if lowered.endswith(" with time zone"):
        timezone = True
        lowered = lowered[: -len(" with time zone")].strip()
    elif lowered.endswith(" without time zone"):
        timezone = False
        lowered = lowered[: -len(" without time zone")].strip()

    args: str | None = None
    match = re.match(r"^(?P<base>[a-z][a-z0-9_ ]*?)\s*\((?P<args>[^)]*)\)\s*$", lowered)
    base = lowered
    if match:
        base = match.group("base").strip()
        args = match.group("args").strip()
    base = re.sub(r"\s+", " ", base)

    precision: int | None = None
    scale: int | None = None
    length: int | None = None
    time_precision: int | None = None
    if args:
        parts = [part.strip() for part in args.split(",")]
        try:
            if base in _NUMERIC_BASES:
                precision = int(parts[0])
                scale = int(parts[1]) if len(parts) > 1 else 0
            elif base in _LENGTH_BASES:
                length = int(parts[0])
            elif base in {"timestamp", "time"}:
                time_precision = int(parts[0])
        except (ValueError, IndexError):
            precision = scale = length = time_precision = None

    return {
        "raw": raw,
        "base": base,
        "array": array,
        "timezone": timezone,
        "precision": precision,
        "scale": scale,
        "length": length,
        "time_precision": time_precision,
    }


def _case_sensitivity(base: str, normalized_type: str, collation: str | None) -> str | bool | None:
    if normalized_type != "text":
        return None
    if base == "citext":
        return False
    if collation:
        lowered = collation.lower()
        if lowered.endswith("_ci"):
            return False
        if lowered.endswith("_cs") or lowered in {"c", "posix", "ucs_basic"}:
            return True
    return "UNKNOWN"


def normalize_column(
    column: dict[str, Any],
    *,
    connector_type: str,
    ordinal: int,
    declared_primary: list[str],
    unique_keys: list[dict[str, Any]],
    foreign_keys: list[dict[str, Any]],
    check_constraints: list[dict[str, Any]],
    table_fks: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    name = str(column.get("name"))
    native_type = str(column.get("type") or column.get("native_type") or "text")
    parsed = _parse_native_type(native_type)
    base = parsed["base"]
    supported = base in _SUPPORTED_TYPES and not parsed["array"]
    if supported:
        normalized_type, type_family = _SUPPORTED_TYPES[base]
    else:
        normalized_type, type_family = "unsupported", "unsupported"

    if connector_type in {"CSV", "XLSX"}:
        constraint_status = "UNKNOWN"
        nullable: bool | None = None
        primary_key: bool | None = None
        unique: bool | None = None
        foreign_key: dict[str, Any] | None = None
        nullability_evidence = "UNKNOWN"
        key_evidence = "UNKNOWN"
        collation = None
        generated = False
        identity = None
        checks: list[dict[str, Any]] = []
    else:
        constraint_status = "DECLARED"
        nullable = bool(column.get("nullable")) if "nullable" in column else None
        primary_key = bool(name in declared_primary) or bool(column.get("primary_key"))
        unique_matches = [
            key for key in unique_keys if list(key.get("columns") or []) == [name]
        ]
        unique = bool(unique_matches) or bool(column.get("unique"))
        foreign_key = table_fks.get(name) or column.get("foreign_key")
        nullability_evidence = "DECLARED" if nullable is not None else "UNKNOWN"
        key_evidence = "DECLARED"
        collation = column.get("collation")
        generated = bool(column.get("generated"))
        identity = column.get("identity")
        checks = [
            item
            for item in check_constraints
            if re.search(rf"\b{re.escape(name)}\b", str(item.get("definition") or ""))
        ] or list(column.get("checks") or [])

    case_sensitive = _case_sensitivity(base, normalized_type, collation)

    return {
        "ordinal": ordinal,
        "name": name,
        "native_type": native_type,
        "normalized_type": normalized_type,
        "type_family": type_family,
        "precision": parsed["precision"],
        "scale": parsed["scale"],
        "length": parsed["length"],
        "time_precision": parsed["time_precision"],
        "timezone": parsed["timezone"] if normalized_type in {"timestamp", "time"} else None,
        "case_sensitive": case_sensitive,
        "collation": collation,
        "nullable": nullable,
        "nullability_evidence": nullability_evidence,
        "primary_key": primary_key,
        "unique": unique,
        "foreign_key": foreign_key,
        "key_constraints": {
            "primary_key": primary_key,
            "unique": unique,
            "foreign_key": foreign_key,
            "checks": checks,
            "evidence": key_evidence,
        },
        "constraint_status": constraint_status,
        "generated": generated,
        "identity": identity,
        "unsupported_type": not supported,
        "unsupported_reason": (
            None
            if supported
            else (
                "Array native types are preserved but not normalized in P03; no coercion applied."
                if parsed["array"]
                else f"Native type '{native_type}' is not in the P03 normalized type map; no coercion applied."
            )
        ),
    }


def normalize_discovered_schema(
    discovered: dict[str, Any],
    *,
    connector_type: str,
    direction: str,
) -> dict[str, Any]:
    """Normalize discovered schema evidence without coercing native types."""
    raw_objects = discovered.get("objects") or []
    objects: list[dict[str, Any]] = []
    unknown_constraints: list[str] = []
    unsupported_types: list[dict[str, str]] = []

    for item in raw_objects:
        name = str(item.get("name"))
        declared_primary = list(item.get("primary_key") or [])
        unique_keys = list(item.get("unique_keys") or [])
        foreign_keys = list(item.get("foreign_keys") or [])
        check_constraints = list(item.get("check_constraints") or [])
        if connector_type == "POSTGRESQL":
            # Snapshot manifests retain per-column constraint evidence; rebuild
            # object-level declared keys when only column evidence is present.
            embedded_columns = list(item.get("columns") or [])
            if not declared_primary:
                declared_primary = [
                    str(col.get("name"))
                    for col in embedded_columns
                    if col.get("primary_key")
                ]
            if not unique_keys:
                unique_keys = [
                    {"name": f"unique_{col.get('name')}", "columns": [str(col.get("name"))]}
                    for col in embedded_columns
                    if col.get("unique")
                ]
            if not foreign_keys:
                seen_fk: set[str] = set()
                for col in embedded_columns:
                    fk = col.get("foreign_key")
                    if fk and str(fk.get("name")) not in seen_fk:
                        seen_fk.add(str(fk.get("name")))
                        foreign_keys.append(fk)
            if not check_constraints:
                seen_checks: set[str] = set()
                for col in embedded_columns:
                    for check in col.get("checks") or []:
                        key_name = str(check.get("name"))
                        if key_name not in seen_checks:
                            seen_checks.add(key_name)
                            check_constraints.append(check)
        table_fks: dict[str, dict[str, Any]] = {}
        for fk in foreign_keys:
            for column in fk.get("columns") or []:
                table_fks.setdefault(str(column), fk)
        columns = []
        for ordinal, column in enumerate(item.get("columns") or [], start=1):
            normalized_column = normalize_column(
                column,
                connector_type=connector_type,
                ordinal=ordinal,
                declared_primary=declared_primary,
                unique_keys=unique_keys,
                foreign_keys=foreign_keys,
                check_constraints=check_constraints,
                table_fks=table_fks,
            )
            if normalized_column["unsupported_type"]:
                unsupported_types.append(
                    {
                        "object": name,
                        "column": normalized_column["name"],
                        "native_type": normalized_column["native_type"],
                        "reason": str(normalized_column["unsupported_reason"]),
                    }
                )
            columns.append(normalized_column)
        file_source = connector_type in {"CSV", "XLSX"}
        constraint_status = "UNKNOWN" if file_source else "DECLARED"
        if file_source:
            unknown_constraints.append(
                f"{name}: file source has no declared constraints; nullability, PK, FK, unique and check constraints are UNKNOWN."
            )
        elif not declared_primary:
            unknown_constraints.append(
                f"{name}: no primary key declared in the database catalog."
            )
        objects.append(
            {
                "name": name,
                "schema": item.get("schema"),
                "table": item.get("table") or name,
                "columns": columns,
                "primary_key": None if file_source else declared_primary,
                "primary_key_status": constraint_status,
                "unique_keys": None if file_source else unique_keys,
                "foreign_keys": None if file_source else foreign_keys,
                "check_constraints": None if file_source else check_constraints,
                "constraint_status": constraint_status,
                "constraints": {
                    "status": constraint_status,
                    "evidence_source": "adapter_discover",
                },
            }
        )

    return {
        "registry_version": REGISTRY_VERSION,
        "connector_type": connector_type,
        "direction": direction,
        "objects": objects,
        "unknown_constraints": unknown_constraints,
        "unsupported_types": unsupported_types,
        "inferred_keys": [],
    }


def normalized_schema_hash(normalized_schema: dict[str, Any]) -> str:
    """Stable schema hash over normalized objects, columns and declared keys."""
    return sha256_hex({"registry_version": REGISTRY_VERSION, "objects": normalized_schema.get("objects") or []})


_FIELD_LABELS = (
    "native_type",
    "normalized_type",
    "type_family",
    "precision",
    "scale",
    "length",
    "time_precision",
    "timezone",
    "case_sensitive",
    "collation",
    "nullable",
    "nullability_evidence",
    "primary_key",
    "unique",
    "foreign_key",
    "constraint_status",
    "unsupported_type",
    "unsupported_reason",
)


def diff_schemas(
    base_normalized: dict[str, Any],
    target_normalized: dict[str, Any],
    *,
    base_hash: str,
    target_hash: str,
) -> dict[str, Any]:
    """Compute a deterministic schema diff and material drift flag."""
    base_objects = {obj["name"]: obj for obj in base_normalized.get("objects") or []}
    target_objects = {obj["name"]: obj for obj in target_normalized.get("objects") or []}

    objects_added = sorted(set(target_objects) - set(base_objects))
    objects_removed = sorted(set(base_objects) - set(target_objects))
    objects_changed: list[dict[str, Any]] = []
    drift_categories: list[str] = []

    for name in sorted(set(base_objects) & set(target_objects)):
        base_obj = base_objects[name]
        target_obj = target_objects[name]
        base_cols = {col["name"]: col for col in base_obj.get("columns") or []}
        target_cols = {col["name"]: col for col in target_obj.get("columns") or []}
        columns_added = sorted(set(target_cols) - set(base_cols))
        columns_removed = sorted(set(base_cols) - set(target_cols))
        columns_changed: list[dict[str, Any]] = []
        for column_name in sorted(set(base_cols) & set(target_cols)):
            before = base_cols[column_name]
            after = target_cols[column_name]
            changes: dict[str, dict[str, Any]] = {}
            for field in _FIELD_LABELS:
                if before.get(field) != after.get(field):
                    changes[field] = {"before": before.get(field), "after": after.get(field)}
            if changes:
                columns_changed.append({"column": column_name, "changes": changes})
        object_changes: dict[str, dict[str, Any]] = {}
        for field in ("primary_key", "unique_keys", "foreign_keys", "check_constraints", "constraint_status"):
            if base_obj.get(field) != target_obj.get(field):
                object_changes[field] = {
                    "before": base_obj.get(field),
                    "after": target_obj.get(field),
                }
        if columns_added or columns_removed or columns_changed or object_changes:
            objects_changed.append(
                {
                    "object": name,
                    "columns_added": columns_added,
                    "columns_removed": columns_removed,
                    "columns_changed": columns_changed,
                    "object_changes": object_changes,
                }
            )
            if columns_added:
                drift_categories.append("COLUMN_ADDED")
            if columns_removed:
                drift_categories.append("COLUMN_REMOVED")
            if columns_changed:
                if any("primary_key" in item["changes"] or "unique" in item["changes"] or "foreign_key" in item["changes"] for item in columns_changed):
                    drift_categories.append("KEY_CHANGED")
                if any("normalized_type" in item["changes"] or "native_type" in item["changes"] or "precision" in item["changes"] or "scale" in item["changes"] or "length" in item["changes"] or "timezone" in item["changes"] for item in columns_changed):
                    drift_categories.append("TYPE_CHANGED")
                if any("nullable" in item["changes"] for item in columns_changed):
                    drift_categories.append("NULLABILITY_CHANGED")
                if any("unsupported_type" in item["changes"] for item in columns_changed):
                    drift_categories.append("SUPPORT_CHANGED")
            if object_changes:
                drift_categories.append("KEY_CHANGED")

    if objects_added:
        drift_categories.append("OBJECT_ADDED")
    if objects_removed:
        drift_categories.append("OBJECT_REMOVED")

    categories = sorted(set(drift_categories))
    hashes_differ = base_hash != target_hash
    material_drift = bool(hashes_differ or categories)
    return {
        "base_schema_hash": base_hash,
        "target_schema_hash": target_hash,
        "hashes_differ": hashes_differ,
        "material_drift": material_drift,
        "objects_added": objects_added,
        "objects_removed": objects_removed,
        "objects_changed": objects_changed,
        "drift_categories": categories,
        "summary": {
            "objects_added": len(objects_added),
            "objects_removed": len(objects_removed),
            "objects_changed": len(objects_changed),
            "columns_added": sum(len(item["columns_added"]) for item in objects_changed),
            "columns_removed": sum(len(item["columns_removed"]) for item in objects_changed),
            "columns_changed": sum(len(item["columns_changed"]) for item in objects_changed),
        },
    }
