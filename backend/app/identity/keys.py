"""P06-W01 deterministic composite identity registry engine.

Source keys are namespaced by tenant, project, source connection, source
snapshot and entity. Composite keys are canonicalized with explicit types and
hashed deterministically. Repeated keys resolve to one target identity without
merging rows. Competing natural keys, target-key collisions, missing key parts
and invalid typed values are held as explicit exceptions. No AI, no guessed key
and no cross-project lookup is used.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

IDENTITY_ENGINE_VERSION = "p06-identity-v1"
KEY_TYPES = ("text", "integer", "numeric", "date", "boolean")

MISSING_KEY_PART = "MISSING_KEY_PART"
INVALID_KEY_VALUE_TYPE = "INVALID_KEY_VALUE_TYPE"
TARGET_KEY_CONFLICT = "TARGET_KEY_CONFLICT"
AMBIGUOUS_KEY = "AMBIGUOUS_KEY"
COMPETING_NATURAL_KEY = "COMPETING_NATURAL_KEY"

_INTEGER_TEXT = re.compile(r"^[+-]?[0-9]+$")
_NUMERIC_TEXT = re.compile(r"^[+-]?[0-9]+(\.[0-9]+)?$")


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_json(value: Any) -> str:
    return sha256_text(canonical_json(value))


def canonicalize_value(value: Any, key_type: str) -> tuple[str | None, str | None]:
    """Return (canonical_text, error_code). Never silently coerces a value."""
    if key_type not in KEY_TYPES:
        return None, INVALID_KEY_VALUE_TYPE
    if value is None:
        return None, MISSING_KEY_PART
    if isinstance(value, bool):
        if key_type != "boolean":
            return None, INVALID_KEY_VALUE_TYPE
        return ("true" if value else "false"), None
    if isinstance(value, (dict, list, tuple)):
        return None, INVALID_KEY_VALUE_TYPE
    if key_type == "text":
        if not isinstance(value, str):
            if isinstance(value, int):
                value = str(value)
            else:
                return None, INVALID_KEY_VALUE_TYPE
        text = unicodedata.normalize("NFC", value).strip()
        if not text:
            return None, MISSING_KEY_PART
        return text, None
    if key_type == "integer":
        if isinstance(value, int):
            return str(value), None
        if isinstance(value, float):
            if value != int(value):
                return None, INVALID_KEY_VALUE_TYPE
            return str(int(value)), None
        if not isinstance(value, str):
            return None, INVALID_KEY_VALUE_TYPE
        text = value.strip()
        if not text:
            return None, MISSING_KEY_PART
        if not _INTEGER_TEXT.match(text):
            return None, INVALID_KEY_VALUE_TYPE
        return str(int(text)), None
    if key_type == "numeric":
        if isinstance(value, (int, float)):
            raw = str(value)
        elif isinstance(value, str):
            raw = value.strip()
            if not raw:
                return None, MISSING_KEY_PART
            if not _NUMERIC_TEXT.match(raw):
                return None, INVALID_KEY_VALUE_TYPE
        else:
            return None, INVALID_KEY_VALUE_TYPE
        try:
            decimal_value = Decimal(raw)
        except (InvalidOperation, ValueError):
            return None, INVALID_KEY_VALUE_TYPE
        if not decimal_value.is_finite():
            return None, INVALID_KEY_VALUE_TYPE
        if decimal_value == 0:
            return "0", None
        formatted = format(decimal_value.normalize(), "f")
        if "." in formatted:
            formatted = formatted.rstrip("0").rstrip(".")
        return formatted, None
    if key_type == "date":
        if isinstance(value, datetime):
            return value.date().isoformat(), None
        if isinstance(value, date):
            return value.isoformat(), None
        if not isinstance(value, str):
            return None, INVALID_KEY_VALUE_TYPE
        text = value.strip()
        if not text:
            return None, MISSING_KEY_PART
        try:
            if "T" in text or " " in text:
                return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat(), None
            return date.fromisoformat(text).isoformat(), None
        except ValueError:
            return None, INVALID_KEY_VALUE_TYPE
    # boolean
    if isinstance(value, int):
        if value in (0, 1):
            return ("true" if value else "false"), None
        return None, INVALID_KEY_VALUE_TYPE
    if isinstance(value, str):
        text = value.strip().lower()
        if not text:
            return None, MISSING_KEY_PART
        if text in {"true", "1", "yes"}:
            return "true", None
        if text in {"false", "0", "no"}:
            return "false", None
        return None, INVALID_KEY_VALUE_TYPE
    return None, INVALID_KEY_VALUE_TYPE


def normalize_key_definition(key_definition: list[dict[str, Any]]) -> list[dict[str, str]]:
    parts: list[dict[str, str]] = []
    for item in key_definition:
        parts.append(
            {
                "source_column": str(item.get("source_column") or "").strip(),
                "target_column": str(item.get("target_column") or "").strip(),
                "type": str(item.get("type") or "text").strip().lower(),
            }
        )
    return parts


def _canonical_parts(
    parts: list[dict[str, str]],
    row: dict[str, Any],
    *,
    part_key: str,
) -> tuple[list[dict[str, str]] | None, str | None, dict[str, Any] | None]:
    """Canonicalize a key definition against one row.

    part_key selects the row column name: "source_column" for source rows.
    """
    canonical: list[dict[str, str]] = []
    for part in parts:
        column = part[part_key]
        value, error = canonicalize_value(row.get(column), part["type"])
        if error is not None:
            return None, error, {"column": column, "type": part["type"]}
        canonical.append(
            {
                "column": column,
                "type": part["type"],
                "value": value,
            }
        )
    canonical_text = canonical_json(canonical)
    return canonical, None, None


def namespace_key(
    *,
    tenant_id: str,
    project_id: str,
    source_connection_id: str,
    source_snapshot_id: str,
    source_object: str,
) -> str:
    return (
        f"tenant:{tenant_id}|project:{project_id}|source:{source_connection_id}"
        f"|snapshot:{source_snapshot_id}|entity:{source_object}"
    )


def target_identity_key(
    *,
    tenant_id: str,
    project_id: str,
    target_entity: str,
    target_key_parts: list[dict[str, str]],
) -> str:
    return sha256_json(
        {
            "tenant_id": tenant_id,
            "project_id": project_id,
            "target_entity": target_entity,
            "target_key_parts": target_key_parts,
        }
    )


def _target_key_parts(
    definition: list[dict[str, str]],
    canonical_source_parts: list[dict[str, str]],
) -> list[dict[str, str]]:
    parts: list[dict[str, str]] = []
    for definition_part, canonical_part in zip(definition, canonical_source_parts):
        parts.append(
            {
                "column": definition_part["target_column"],
                "type": definition_part["type"],
                "value": canonical_part["value"],
            }
        )
    return parts


def build_identity_registry_artifact(
    *,
    tenant_id: str,
    project_id: str,
    source_connection_id: str,
    source_snapshot_id: str,
    source_object: str,
    target_entity: str,
    key_definition: list[dict[str, str]],
    alternate_keys: list[dict[str, Any]],
    rows: list[tuple[int, dict[str, Any]]],
) -> dict[str, Any]:
    """Build the deterministic identity registry artifact for one source object."""
    definition = normalize_key_definition(key_definition)
    normalized_alternates: list[dict[str, Any]] = []
    for alternate in alternate_keys:
        normalized_alternates.append(
            {
                "name": str(alternate.get("name") or "").strip(),
                "parts": normalize_key_definition(alternate.get("parts") or []),
            }
        )
    namespace = namespace_key(
        tenant_id=tenant_id,
        project_id=project_id,
        source_connection_id=source_connection_id,
        source_snapshot_id=source_snapshot_id,
        source_object=source_object,
    )

    entries: list[dict[str, Any]] = []
    for row_index, row in rows:
        source_parts, error, failed = _canonical_parts(
            definition, row, part_key="source_column"
        )
        if error is not None:
            entries.append(
                {
                    "source_row_index": int(row_index),
                    "namespace_key": namespace,
                    "source_key_canonical": None,
                    "source_key_sha256": None,
                    "source_key_parts": [],
                    "alternate_keys": [],
                    "target_entity": target_entity,
                    "target_key_canonical": None,
                    "target_key_sha256": None,
                    "target_key_parts": [],
                    "target_identity_key": None,
                    "status": "HELD",
                    "exception_type": error,
                    "exception_detail": {
                        "failed_column": failed["column"] if failed else None,
                        "failed_type": failed["type"] if failed else None,
                    },
                }
            )
            continue
        assert source_parts is not None
        source_canonical = canonical_json(source_parts)
        source_sha = sha256_text(source_canonical)
        alternate_results: list[dict[str, Any]] = []
        for alternate in normalized_alternates:
            alt_parts, alt_error, alt_failed = _canonical_parts(
                alternate["parts"], row, part_key="source_column"
            )
            if alt_error is not None:
                alternate_results.append(
                    {
                        "name": alternate["name"],
                        "status": "NOT_AVAILABLE",
                        "reason": alt_error,
                        "failed_column": alt_failed["column"] if alt_failed else None,
                        "canonical": None,
                        "sha256": None,
                    }
                )
            else:
                assert alt_parts is not None
                alt_canonical = canonical_json(alt_parts)
                alternate_results.append(
                    {
                        "name": alternate["name"],
                        "status": "VALID",
                        "reason": None,
                        "failed_column": None,
                        "canonical": alt_canonical,
                        "sha256": sha256_text(alt_canonical),
                    }
                )
        target_parts = _target_key_parts(definition, source_parts)
        target_canonical = canonical_json(target_parts)
        target_sha = sha256_text(target_canonical)
        identity = target_identity_key(
            tenant_id=tenant_id,
            project_id=project_id,
            target_entity=target_entity,
            target_key_parts=target_parts,
        )
        entries.append(
            {
                "source_row_index": int(row_index),
                "namespace_key": namespace,
                "source_key_canonical": source_canonical,
                "source_key_sha256": source_sha,
                "source_key_parts": source_parts,
                "alternate_keys": alternate_results,
                "target_entity": target_entity,
                "target_key_canonical": target_canonical,
                "target_key_sha256": target_sha,
                "target_key_parts": target_parts,
                "target_identity_key": identity,
                "status": "RESOLVED",
                "exception_type": None,
                "exception_detail": {},
            }
        )

    def hold(entry: dict[str, Any], exception_type: str, detail: dict[str, Any]) -> None:
        entry["status"] = "HELD"
        entry["exception_type"] = exception_type
        entry["exception_detail"] = detail
        entry["target_identity_key"] = None

    # Target-key collision: different source keys resolve to the same target key.
    by_target: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        if entry["status"] == "RESOLVED":
            by_target.setdefault(entry["target_key_sha256"], []).append(entry)
    for target_sha, group in by_target.items():
        source_hashes = sorted({entry["source_key_sha256"] for entry in group})
        if len(source_hashes) > 1:
            for entry in group:
                hold(
                    entry,
                    TARGET_KEY_CONFLICT,
                    {
                        "target_key_sha256": target_sha,
                        "conflicting_source_key_sha256": source_hashes,
                    },
                )

    # Repeated source key: same key resolves to one target identity. Conflicting
    # alternate natural-key values for the same identity are ambiguous.
    by_source: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        if entry["status"] == "RESOLVED":
            by_source.setdefault(entry["source_key_sha256"], []).append(entry)
    repeated_count = 0
    for source_sha, group in by_source.items():
        if len(group) > 1:
            repeated_count += len(group) - 1
            alternate_names = sorted(
                {
                    alternate["name"]
                    for alternate in group[0]["alternate_keys"]
                }
            )
            for name in alternate_names:
                values = sorted(
                    {
                        next(
                            alt["sha256"]
                            for alt in entry["alternate_keys"]
                            if alt["name"] == name
                        )
                        for entry in group
                        if next(
                            alt
                            for alt in entry["alternate_keys"]
                            if alt["name"] == name
                        )["status"]
                        == "VALID"
                    }
                )
                if len(values) > 1:
                    for entry in group:
                        hold(
                            entry,
                            AMBIGUOUS_KEY,
                            {
                                "alternate_key": name,
                                "alternate_key_sha256": values,
                                "source_key_sha256": source_sha,
                            },
                        )

    # Competing natural keys: distinct source identities claiming one alternate key.
    for alternate in normalized_alternates:
        name = alternate["name"]
        by_alternate: dict[str, list[dict[str, Any]]] = {}
        for entry in entries:
            if entry["status"] != "RESOLVED":
                continue
            match = next(
                item for item in entry["alternate_keys"] if item["name"] == name
            )
            if match["status"] != "VALID":
                continue
            by_alternate.setdefault(match["sha256"], []).append(entry)
        for alternate_sha, group in by_alternate.items():
            source_hashes = sorted({entry["source_key_sha256"] for entry in group})
            if len(source_hashes) > 1:
                for entry in group:
                    hold(
                        entry,
                        COMPETING_NATURAL_KEY,
                        {
                            "alternate_key": name,
                            "alternate_key_sha256": alternate_sha,
                            "conflicting_source_key_sha256": source_hashes,
                        },
                    )

    exceptions: list[dict[str, Any]] = []
    for entry in entries:
        if entry["status"] != "HELD":
            continue
        detail = dict(entry["exception_detail"])
        detail["source_key_sha256"] = entry["source_key_sha256"]
        detail["source_key_parts"] = entry["source_key_parts"]
        exception = {
            "exception_id": sha256_json(
                {
                    "source_type": "IDENTITY_REGISTRY",
                    "registry_namespace": namespace,
                    "exception_type": entry["exception_type"],
                    "entity": target_entity,
                    "source_object": source_object,
                    "source_row_index": entry["source_row_index"],
                    "source_key_sha256": entry["source_key_sha256"],
                }
            ),
            "exception_type": entry["exception_type"],
            "blocking": True,
            "entity": target_entity,
            "parent_entity": None,
            "source_object": source_object,
            "source_row_index": entry["source_row_index"],
            "reference_key_sha256": entry["source_key_sha256"],
            "detail": detail,
        }
        exceptions.append(exception)

    exception_counts: dict[str, int] = {}
    for entry in entries:
        if entry["status"] == "HELD" and entry["exception_type"]:
            exception_counts[entry["exception_type"]] = (
                exception_counts.get(entry["exception_type"], 0) + 1
            )
    resolved = [entry for entry in entries if entry["status"] == "RESOLVED"]
    distinct_identities = sorted(
        {entry["target_identity_key"] for entry in resolved if entry["target_identity_key"]}
    )
    summary = {
        "rows": len(entries),
        "resolved": len(resolved),
        "held": len(entries) - len(resolved),
        "repeated_key_count": repeated_count,
        "distinct_target_identities": len(distinct_identities),
        "exception_counts": dict(sorted(exception_counts.items())),
    }
    return {
        "engine_version": IDENTITY_ENGINE_VERSION,
        "namespace": {
            "tenant_id": tenant_id,
            "project_id": project_id,
            "source_connection_id": source_connection_id,
            "source_snapshot_id": source_snapshot_id,
            "source_object": source_object,
            "namespace_key": namespace,
        },
        "target_entity": target_entity,
        "key_definition": definition,
        "alternate_keys": [
            {"name": item["name"], "parts": item["parts"]}
            for item in normalized_alternates
        ],
        "entries": entries,
        "exceptions": exceptions,
        "summary": summary,
        "no_automatic_merge": True,
        "note": (
            "Deterministic identity registry. Repeated keys resolve to one target "
            "identity without merging rows; conflicts and invalid keys are held."
        ),
    }
