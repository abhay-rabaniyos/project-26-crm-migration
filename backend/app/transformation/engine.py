"""P07 deterministic typed transformation and data quality engine.

Allowlisted operations only. No eval/exec, generated SQL/code, hidden correction
or destination mutation. Every selected source row receives an explicit
disposition with per-row evidence and a canonical hash.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

TRANSFORMATION_ENGINE_VERSION = "p07-transformation-v1"
TRANSFORMATION_RULES_VERSION = "p07-rules-v1"
TRANSFORMATION_STATUS_READY = "TRANSFORMATION_PREVIEW_READY"
TRANSFORMATION_STATUS_BLOCKED = "TRANSFORMATION_BLOCKED"

ROW_DISPOSITIONS = ("TRANSFORMED", "HELD", "REJECTED", "EXCLUDED")

OPERATION_ALIASES = {
    "trim": "trim",
    "uppercase": "uppercase",
    "lowercase": "lowercase",
    "title_case": "title_case",
    "titlecase": "title_case",
    "parse_date": "parse_date",
    "parsedate": "parse_date",
    "parse_timestamp": "parse_timestamp",
    "parsedatetime": "parse_timestamp",
    "parse_integer": "parse_integer",
    "parseint": "parse_integer",
    "parse_decimal": "parse_decimal",
    "parsedecimal": "parse_decimal",
    "parse_boolean": "parse_boolean",
    "parsebool": "parse_boolean",
    "cast_integer": "cast_integer",
    "cast_number": "cast_number",
    "cast_float": "cast_number",
    "cast_string": "cast_string",
    "cast_boolean": "cast_boolean",
    "cast_date": "cast_date",
    "round_decimal": "round_decimal",
    "date_to_datetime": "date_to_datetime",
    "datetime_to_date": "datetime_to_date",
    "timezone_convert": "timezone_convert",
    "enum_lookup": "enum_lookup",
    "lookup": "enum_lookup",
    "split": "split",
    "concat": "concat",
}

_INTEGER_TEXT = re.compile(r"^[+-]?[0-9]+$")
_NUMERIC_TEXT = re.compile(r"^[+-]?[0-9]+(\.[0-9]+)?$")
_SAFE_REFERENCE = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,99}$")


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def canonical_row_hash(row: dict[str, Any]) -> str:
    return sha256_json({"row": row})


def _error(code: str, message: str, **detail: Any) -> dict[str, Any]:
    payload = {"code": code, "message": message}
    if detail:
        payload["detail"] = detail
    return payload


def _normalize_operation(operation: Any) -> str | None:
    if not isinstance(operation, str):
        return None
    cleaned = operation.strip()
    if not cleaned or not _SAFE_REFERENCE.match(cleaned):
        return None
    # Support operation:parameter shorthand for rounding precision.
    base = cleaned.split(":", 1)[0]
    alias = OPERATION_ALIASES.get(base.lower())
    return alias


def _operation_params(operation: Any, params: dict[str, Any] | None) -> tuple[str | None, dict[str, Any]]:
    params = dict(params or {})
    normalized = _normalize_operation(operation)
    if normalized is None:
        return None, params
    text = str(operation).strip()
    if ":" in text and "precision" not in params:
        suffix = text.split(":", 1)[1]
        if _INTEGER_TEXT.match(suffix):
            params.setdefault("precision", int(suffix))
    return normalized, params


def _as_decimal(value: Any) -> tuple[Decimal | None, str | None]:
    if isinstance(value, bool):
        return None, "INVALID_CONVERSION"
    if isinstance(value, Decimal):
        return value, None
    if isinstance(value, int):
        return Decimal(value), None
    if isinstance(value, float):
        try:
            return Decimal(str(value)), None
        except (InvalidOperation, ValueError):
            return None, "INVALID_CONVERSION"
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None, "MISSING_VALUE"
        if not _NUMERIC_TEXT.match(text):
            return None, "INVALID_CONVERSION"
        try:
            return Decimal(text), None
        except (InvalidOperation, ValueError):
            return None, "INVALID_CONVERSION"
    return None, "INVALID_CONVERSION"


def _parse_date_value(value: Any) -> tuple[str | None, str | None]:
    if value is None:
        return None, None
    if isinstance(value, datetime):
        return value.date().isoformat(), None
    if isinstance(value, date):
        return value.isoformat(), None
    if not isinstance(value, str):
        return None, "INVALID_CONVERSION"
    text = value.strip()
    if not text:
        return None, "MISSING_VALUE"
    try:
        if "T" in text or " " in text:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat(), None
        return date.fromisoformat(text).isoformat(), None
    except ValueError:
        return None, "INVALID_CONVERSION"


def _parse_timestamp_value(value: Any) -> tuple[str | None, str | None]:
    if value is None:
        return None, None
    if isinstance(value, datetime):
        return value.isoformat(), None
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day).isoformat(), None
    if not isinstance(value, str):
        return None, "INVALID_CONVERSION"
    text = value.strip()
    if not text:
        return None, "MISSING_VALUE"
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).isoformat(), None
    except ValueError:
        return None, "INVALID_CONVERSION"


def apply_transform(
    operation: Any,
    value: Any,
    *,
    params: dict[str, Any] | None = None,
    row: dict[str, Any] | None = None,
    source_field: str | None = None,
    target_field: str | None = None,
    enum_lookups: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
) -> tuple[Any, str | None, dict[str, Any]]:
    """Apply one allowlisted transform. Returns (value, error_code, metadata)."""
    normalized, params = _operation_params(operation, params)
    metadata = {"operation": normalized, "input": value}
    if normalized is None:
        return value, "UNSUPPORTED_OPERATION", metadata

    if value is None and normalized not in {"default", "concat"}:
        # Nulls pass through unless a default is explicitly applied.
        metadata["output"] = None
        return None, None, metadata

    if normalized == "trim":
        if not isinstance(value, str):
            return value, "INVALID_CONVERSION", metadata
        result = value.strip()
        metadata["output"] = result
        return result, None, metadata

    if normalized == "uppercase":
        if not isinstance(value, str):
            return value, "INVALID_CONVERSION", metadata
        result = value.upper()
        metadata["output"] = result
        return result, None, metadata

    if normalized == "lowercase":
        if not isinstance(value, str):
            return value, "INVALID_CONVERSION", metadata
        result = value.lower()
        metadata["output"] = result
        return result, None, metadata

    if normalized == "title_case":
        if not isinstance(value, str):
            return value, "INVALID_CONVERSION", metadata
        result = value.title()
        metadata["output"] = result
        return result, None, metadata

    if normalized == "parse_integer":
        if isinstance(value, bool):
            return value, "INVALID_CONVERSION", metadata
        if isinstance(value, int):
            result = value
        elif isinstance(value, float):
            if value != int(value):
                return value, "LOSSY_CONVERSION", metadata
            result = int(value)
        elif isinstance(value, str):
            text = value.strip()
            if not text:
                return value, "MISSING_VALUE", metadata
            if not _INTEGER_TEXT.match(text):
                return value, "INVALID_CONVERSION", metadata
            try:
                result = int(text)
            except (ValueError, OverflowError):
                return value, "INVALID_CONVERSION", metadata
        else:
            return value, "INVALID_CONVERSION", metadata
        metadata["output"] = result
        return result, None, metadata

    if normalized == "parse_decimal":
        decimal_value, error = _as_decimal(value)
        if error:
            return value, error, metadata
        assert decimal_value is not None
        result = float(decimal_value)
        metadata["output"] = result
        return result, None, metadata

    if normalized == "parse_date":
        result, error = _parse_date_value(value)
        if error:
            return value, error, metadata
        metadata["output"] = result
        return result, None, metadata

    if normalized == "parse_timestamp":
        result, error = _parse_timestamp_value(value)
        if error:
            return value, error, metadata
        metadata["output"] = result
        return result, None, metadata

    if normalized == "parse_boolean":
        if isinstance(value, bool):
            result = value
        elif isinstance(value, int) and value in (0, 1):
            result = bool(value)
        elif isinstance(value, str):
            text = value.strip().casefold()
            if text in {"true", "1", "yes", "y"}:
                result = True
            elif text in {"false", "0", "no", "n"}:
                result = False
            else:
                return value, "INVALID_CONVERSION", metadata
        else:
            return value, "INVALID_CONVERSION", metadata
        metadata["output"] = result
        return result, None, metadata

    if normalized == "cast_integer":
        return apply_transform("parse_integer", value, params=params, row=row, source_field=source_field, target_field=target_field, enum_lookups=enum_lookups, context=context)

    if normalized == "cast_number":
        return apply_transform("parse_decimal", value, params=params, row=row, source_field=source_field, target_field=target_field, enum_lookups=enum_lookups, context=context)

    if normalized == "cast_string":
        if value is None:
            return None, None, metadata
        result = str(value)
        metadata["output"] = result
        return result, None, metadata

    if normalized == "cast_boolean":
        return apply_transform("parse_boolean", value, params=params, row=row, source_field=source_field, target_field=target_field, enum_lookups=enum_lookups, context=context)

    if normalized == "cast_date":
        return apply_transform("parse_date", value, params=params, row=row, source_field=source_field, target_field=target_field, enum_lookups=enum_lookups, context=context)

    if normalized == "round_decimal":
        decimal_value, error = _as_decimal(value)
        if error:
            return value, error, metadata
        assert decimal_value is not None
        precision = int(params.get("precision", 2))
        if precision < 0 or precision > 12:
            return value, "INVALID_PARAMETER", metadata
        quant = Decimal(1).scaleb(-precision)
        try:
            rounded = decimal_value.quantize(quant, rounding=ROUND_HALF_UP)
        except (InvalidOperation, ValueError):
            return value, "OVERFLOW", metadata
        result = float(rounded)
        metadata["output"] = result
        metadata["precision"] = precision
        return result, None, metadata

    if normalized == "date_to_datetime":
        date_text, error = _parse_date_value(value)
        if error:
            return value, error, metadata
        if date_text is None:
            metadata["output"] = None
            return None, None, metadata
        result = datetime.fromisoformat(date_text).isoformat()
        metadata["output"] = result
        return result, None, metadata

    if normalized == "datetime_to_date":
        result, error = _parse_date_value(value)
        if error:
            return value, error, metadata
        metadata["output"] = result
        return result, None, metadata

    if normalized == "timezone_convert":
        if value is None:
            metadata["output"] = None
            return None, None, metadata
        if isinstance(value, datetime):
            dt = value
        elif isinstance(value, str):
            text = value.strip()
            if not text:
                return value, "MISSING_VALUE", metadata
            try:
                dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                return value, "INVALID_CONVERSION", metadata
        else:
            return value, "INVALID_CONVERSION", metadata
        from_tz = params.get("from_timezone") or params.get("from_tz") or "UTC"
        to_tz = params.get("to_timezone") or params.get("to_tz") or "UTC"
        try:
            source_zone = ZoneInfo(str(from_tz))
            target_zone = ZoneInfo(str(to_tz))
        except (ZoneInfoNotFoundError, ValueError):
            return value, "INVALID_TIMEZONE", metadata
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=source_zone)
        result = dt.astimezone(target_zone).isoformat()
        metadata["output"] = result
        return result, None, metadata

    if normalized == "enum_lookup":
        if value is None:
            metadata["output"] = None
            return None, None, metadata
        lookup_name = params.get("lookup_name") or params.get("lookup_set")
        lookups = enum_lookups or {}
        mapping = None
        if lookup_name is not None:
            mapping = lookups.get(str(lookup_name))
        if mapping is None and isinstance(params.get("mapping"), dict):
            mapping = params["mapping"]
        if not isinstance(mapping, dict):
            return value, "LOOKUP_NOT_CONFIGURED", metadata
        key = value
        if not isinstance(key, str):
            key = str(value)
        if key in mapping:
            result = mapping[key]
            metadata["output"] = result
            return result, None, metadata
        # case-insensitive fallback
        for candidate_key, candidate_value in mapping.items():
            if str(candidate_key).casefold() == str(key).casefold():
                metadata["output"] = candidate_value
                return candidate_value, None, metadata
        return value, "ENUM_VALUE_NOT_ALLOWED", metadata

    if normalized == "split":
        if value is None:
            metadata["output"] = None
            return None, None, metadata
        if not isinstance(value, str):
            return value, "INVALID_CONVERSION", metadata
        delimiter = params.get("delimiter", params.get("separator", ","))
        maxsplit = int(params.get("maxsplit", -1))
        if maxsplit >= 0:
            result = value.split(str(delimiter), maxsplit)
        else:
            result = value.split(str(delimiter))
        if params.get("trim_parts"):
            result = [part.strip() for part in result]
        metadata["output"] = result
        return result, None, metadata

    if normalized == "concat":
        if row is None:
            return value, "INVALID_PARAMETER", metadata
        fields_to_concat = params.get("source_fields") or params.get("fields")
        if not isinstance(fields_to_concat, list) or not fields_to_concat:
            fields_to_concat = [source_field] if source_field else []
        separator = params.get("separator", params.get("delimiter", ""))
        parts = []
        for field_name in fields_to_concat:
            field_key = str(field_name).split(".")[-1]
            raw = row.get(field_key)
            if raw is None and field_name in row:
                raw = row.get(field_name)
            parts.append("" if raw is None else str(raw))
        result = str(separator).join(parts)
        metadata["output"] = result
        return result, None, metadata

    if normalized == "default":
        # default is handled by disposition, but operation can fill null.
        if value is None:
            default_value = params.get("default_value", params.get("default"))
            metadata["output"] = default_value
            return default_value, None, metadata
        metadata["output"] = value
        return value, None, metadata

    return value, "UNSUPPORTED_OPERATION", metadata


def transform_value(*args, **kwargs):
    return apply_transform(*args, **kwargs)


def execute_transform(*args, **kwargs):
    return apply_transform(*args, **kwargs)


# ----------------------------- destination validation helpers

def _target_columns(target_schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result = {}
    for obj in target_schema.get("objects") or []:
        obj_name = str(obj.get("name") or "")
        for col in obj.get("columns") or []:
            result[f"{obj_name}.{col.get('name')}"] = {**col, "_object": obj_name, "_object_def": obj}
    return result


def _source_value(row: dict[str, Any], source_field: str | None) -> Any:
    if not source_field:
        return None
    key = str(source_field).split(".")[-1]
    if key in row:
        return row.get(key)
    if source_field in row:
        return row.get(source_field)
    return None


def _type_ok(target_type: Any, value: Any) -> bool:
    if value is None:
        return True
    normalized = str(target_type or "").lower()
    if normalized in {"text", "string", "varchar", "char"}:
        return isinstance(value, str)
    if normalized in {"integer", "int", "bigint", "smallint"}:
        return isinstance(value, int) and not isinstance(value, bool)
    if normalized in {"numeric", "decimal", "float", "double", "real"}:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if normalized in {"boolean", "bool"}:
        return isinstance(value, bool)
    if normalized in {"date"}:
        return isinstance(value, str)
    if normalized in {"timestamp", "datetime"}:
        return isinstance(value, str)
    if normalized in {"json", "jsonb"}:
        return True
    return True


def _length_ok(col: dict[str, Any], value: Any) -> bool:
    if not isinstance(value, str):
        return True
    max_length = col.get("max_length") or col.get("character_maximum_length") or col.get("length")
    if max_length is None:
        return True
    try:
        return len(value) <= int(max_length)
    except (TypeError, ValueError):
        return True


def _precision_ok(col: dict[str, Any], value: Any) -> bool:
    if not isinstance(value, float):
        return True
    precision = col.get("precision") or col.get("numeric_precision")
    scale = col.get("scale") or col.get("numeric_scale")
    if precision is None and scale is None:
        return True
    # Basic check: rendered decimal places <= scale when scale provided.
    if scale is not None:
        try:
            text = repr(value)
            if "." in text:
                places = len(text.split(".", 1)[1])
                if places > int(scale):
                    return False
        except (TypeError, ValueError):
            return True
    return True


def validate_destination_row(
    *,
    row: dict[str, Any],
    target_object: dict[str, Any],
    target_columns: dict[str, dict[str, Any]] | None = None,
    enum_values: dict[str, list[Any]] | None = None,
    uniqueness_seen: dict[str, set[Any]] | None = None,
) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    columns = {str(c.get("name")): c for c in target_object.get("columns") or []}
    obj_name = str(target_object.get("name") or "")
    required_fields = set()
    for col in target_object.get("columns") or []:
        if col.get("primary_key") or col.get("nullable") is False or col.get("nullable") is None:
            required_fields.add(str(col.get("name")))
    # required
    for field_name in required_fields:
        if row.get(field_name) is None:
            errors.append({"code": "REQUIRED_FIELD_MISSING", "field": field_name, "message": f"Required destination field {field_name} is missing."})
    # types, length, precision, enums
    for field_name, value in row.items():
        col = columns.get(field_name)
        if col is None:
            continue
        target_type = col.get("normalized_type") or col.get("type")
        if not _type_ok(target_type, value):
            errors.append({"code": "TYPE_MISMATCH", "field": field_name, "message": f"Value for {field_name} does not match destination type."})
        if not _length_ok(col, value):
            errors.append({"code": "LENGTH_EXCEEDED", "field": field_name, "message": f"Value for {field_name} exceeds destination length."})
        if not _precision_ok(col, value):
            errors.append({"code": "PRECISION_EXCEEDED", "field": field_name, "message": f"Value for {field_name} exceeds destination precision."})
        allowed = None
        if enum_values and field_name in enum_values:
            allowed = enum_values[field_name]
        if allowed is None:
            allowed = col.get("enum_values") or col.get("allowed_values")
        if allowed is not None and value is not None:
            if value not in allowed:
                errors.append({"code": "ENUM_VALUE_NOT_ALLOWED", "field": field_name, "message": f"Value for {field_name} is not an allowed destination value."})
    # uniqueness
    if uniqueness_seen is not None:
        for col in target_object.get("columns") or []:
            if col.get("primary_key") or col.get("unique"):
                field_name = str(col.get("name"))
                value = row.get(field_name)
                key = f"{obj_name}.{field_name}"
                seen = uniqueness_seen.setdefault(key, set())
                if value is not None and value in seen:
                    errors.append({"code": "UNIQUE_CONSTRAINT_VIOLATION", "field": field_name, "message": f"Duplicate value for unique destination field {field_name}."})
                if value is not None:
                    seen.add(value)
    return errors


def _normalize_source_rows(source_rows: Any) -> dict[str, list[tuple[int, dict[str, Any]]]]:
    result: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    if isinstance(source_rows, dict):
        for obj, rows in source_rows.items():
            normalized = []
            for position, item in enumerate(rows or []):
                if isinstance(item, (tuple, list)) and len(item) >= 2:
                    idx = item[0]
                    row = item[1]
                elif isinstance(item, dict) and "_row_index" in item:
                    idx = item["_row_index"]
                    row = {k: v for k, v in item.items() if k != "_row_index"}
                else:
                    idx = position + 1
                    row = item
                normalized.append((int(idx), dict(row or {})))
            result[str(obj)] = normalized
    elif isinstance(source_rows, list):
        # list of dicts with optional object_name
        grouped: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)
        for position, item in enumerate(source_rows):
            if isinstance(item, dict):
                obj = item.pop("_object", None) or item.pop("object_name", None) or item.pop("object", None)
                if obj is None:
                    obj = "source"
                idx = item.pop("_row_index", position + 1)
                grouped[str(obj)].append((int(idx), dict(item)))
            else:
                grouped["source"].append((position + 1, dict(item or {})))
        result.update(grouped)
    return result


def _field_target_object(field: dict[str, Any], target_object_names: set[str] | None = None) -> str:
    target_field = str(field.get("target_field") or "")
    if target_object_names:
        matches = [
            name for name in target_object_names if name and target_field.startswith(name + ".")
        ]
        if matches:
            return max(matches, key=len)
    return target_field.split(".", 1)[0] if "." in target_field else target_field


def _target_column_name(target_field: str, target_object: str) -> str:
    prefix = f"{target_object}."
    if target_object and target_field.startswith(prefix):
        return target_field[len(prefix):]
    return target_field.split(".", 1)[1] if "." in target_field else target_field


def _field_source_object(field: dict[str, Any]) -> str | None:
    source_field = field.get("source_field")
    if not source_field:
        return None
    text = str(source_field)
    return text.split(".", 1)[0] if "." in text else None


def build_transformation_artifact(
    *,
    tenant_id: str = "unknown-tenant",
    project_id: str = "unknown-project",
    mapping_version_id: Any = None,
    mapping_artifact_sha256: str | None = None,
    source_schema_snapshot_id: Any = None,
    target_schema_snapshot_id: Any = None,
    source_rows: Any = None,
    mapping_artifact: dict[str, Any] | None = None,
    target_schema: dict[str, Any] | None = None,
    transform_parameters: dict[str, Any] | None = None,
    enum_lookups: dict[str, Any] | None = None,
    excluded_rows: list[dict[str, Any]] | None = None,
    relationship_plan: dict[str, Any] | None = None,
    **_ignored: Any,
) -> dict[str, Any]:
    mapping_artifact = mapping_artifact or {}
    target_schema = target_schema or {"objects": []}
    transform_parameters = transform_parameters or {}
    enum_lookups = enum_lookups or {}
    excluded_rows = excluded_rows or []
    normalized_rows = _normalize_source_rows(source_rows or {})

    excluded_index: dict[tuple[str, int], str] = {}
    for item in excluded_rows:
        if not isinstance(item, dict):
            continue
        obj = str(item.get("source_object") or item.get("object") or "")
        idx = item.get("source_row_index", item.get("row_index"))
        reason = str(item.get("reason") or item.get("justification") or "EXCLUDED_BY_POLICY")
        if obj and idx is not None:
            excluded_index[(obj, int(idx))] = reason

    target_columns = _target_columns(target_schema)
    fields = list(mapping_artifact.get("fields") or [])
    target_objects = list(target_schema.get("objects") or [])
    target_object_names = {str(obj.get("name") or "") for obj in target_objects}

    # group fields by target object
    fields_by_target: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for field in fields:
        fields_by_target[_field_target_object(field, target_object_names)].append(field)

    # determine source object per target object
    source_object_by_target: dict[str, str | None] = {}
    for target_obj, field_list in fields_by_target.items():
        counts: Counter[str] = Counter()
        for field in field_list:
            src_obj = _field_source_object(field)
            if src_obj:
                counts[src_obj] += 1
        source_object_by_target[target_obj] = counts.most_common(1)[0][0] if counts else None

    transformed_rows: list[dict[str, Any]] = []
    uniqueness_seen: dict[str, dict[str, set[Any]]] = defaultdict(lambda: defaultdict(set))

    # FK readiness
    fk_ready = True
    if relationship_plan is not None:
        fk_ready = str(relationship_plan.get("status")) == "ORDERED_PLAN_READY"

    for target_obj_def in sorted(target_objects, key=lambda x: str(x.get("name") or "")):
        target_obj_name = str(target_obj_def.get("name") or "")
        field_list = fields_by_target.get(target_obj_name, [])
        if not field_list:
            continue
        source_obj_name = source_object_by_target.get(target_obj_name)
        rows = normalized_rows.get(source_obj_name or "", []) if source_obj_name else []
        # if no source rows but mapping exists, skip
        for source_row_index, source_row in rows:
            # excluded?
            excluded_reason = excluded_index.get((source_obj_name or "", source_row_index))
            if excluded_reason is None and source_obj_name is None:
                excluded_reason = excluded_index.get(("", source_row_index))
            destination_row: dict[str, Any] = {}
            field_results: list[dict[str, Any]] = []
            row_errors: list[dict[str, Any]] = []
            # map fields
            for field in field_list:
                target_field = str(field.get("target_field") or "")
                target_column = _target_column_name(target_field, target_obj_name)
                disposition = str(field.get("disposition") or "")
                transform = field.get("transform")
                default_value = field.get("default_value")
                lookup_ref = field.get("lookup")
                source_field = field.get("source_field")
                input_value = _source_value(source_row, source_field)
                output_value = None
                field_error = None
                operation_used = None
                if excluded_reason is not None:
                    field_error = None
                elif disposition == "AUTO_DIRECT":
                    output_value = input_value
                elif disposition == "TRANSFORM":
                    params = dict(transform_parameters.get(target_field, transform_parameters.get(str(transform), {})) or {})
                    if isinstance(lookup_ref, dict):
                        params.setdefault("mapping", lookup_ref)
                    op, params = _operation_params(transform, params)
                    operation_used = op
                    output_value, field_error, _meta = apply_transform(
                        transform,
                        input_value,
                        params=params,
                        row=source_row,
                        source_field=source_field,
                        target_field=target_field,
                        enum_lookups=enum_lookups,
                    )
                    if field_error:
                        row_errors.append({"code": field_error, "field": target_column, "message": f"Transform {transform} failed for {target_field}."})
                elif disposition == "DEFAULT":
                    output_value = default_value
                elif disposition == "LOOKUP":
                    params = dict(transform_parameters.get(target_field, {}) or {})
                    if isinstance(lookup_ref, dict):
                        params.setdefault("mapping", lookup_ref)
                    if isinstance(lookup_ref, str):
                        params.setdefault("lookup_name", lookup_ref)
                    operation_used = "enum_lookup"
                    output_value, field_error, _meta = apply_transform(
                        "enum_lookup",
                        input_value,
                        params=params,
                        row=source_row,
                        source_field=source_field,
                        target_field=target_field,
                        enum_lookups=enum_lookups,
                    )
                    if field_error:
                        row_errors.append({"code": field_error, "field": target_column, "message": f"Lookup failed for {target_field}."})
                elif disposition == "IGNORE_WITH_REASON":
                    output_value = None
                else:
                    output_value = None
                    if field.get("target_required"):
                        row_errors.append({"code": "UNMAPPED_REQUIRED_FIELD", "field": target_column, "message": f"Required destination field {target_field} is not mapped."})
                destination_row[target_column] = output_value
                field_results.append(
                    {
                        "target_field": target_field,
                        "source_field": source_field,
                        "disposition": disposition,
                        "transform": transform,
                        "operation": operation_used or transform,
                        "input_value": input_value,
                        "output_value": output_value,
                        "status": "ERROR" if field_error else "OK",
                        "error_code": field_error,
                    }
                )

            # validation
            if excluded_reason is not None:
                disposition = "EXCLUDED"
                validation_errors = []
            else:
                validation_errors = validate_destination_row(
                    row=destination_row,
                    target_object=target_obj_def,
                    uniqueness_seen=uniqueness_seen[target_obj_name],
                )
                # FK readiness
                if not fk_ready:
                    for fk in target_obj_def.get("foreign_keys") or []:
                        for col in fk.get("columns") or []:
                            if col in destination_row:
                                validation_errors.append({"code": "FK_READINESS_NOT_READY", "field": col, "message": "Relationship plan is not ready for foreign key validation."})
                # merge transform errors
                combined_errors = row_errors + validation_errors
                deduped: list[dict[str, Any]] = []
                seen_error_keys: set[tuple[Any, Any]] = set()
                for err in combined_errors:
                    key = (err.get("code"), err.get("field"))
                    if key in seen_error_keys:
                        continue
                    seen_error_keys.add(key)
                    deduped.append(err)
                all_errors = deduped
                if any(err.get("code") in {"INVALID_CONVERSION", "LOSSY_CONVERSION", "OVERFLOW", "UNSUPPORTED_OPERATION", "MISSING_VALUE"} for err in all_errors):
                    disposition = "REJECTED"
                elif all_errors:
                    disposition = "HELD"
                else:
                    disposition = "TRANSFORMED"

            if excluded_reason is not None:
                disposition = "EXCLUDED"
                all_errors = [{"code": "EXCLUDED_BY_POLICY", "field": None, "message": excluded_reason}]

            # if excluded, ensure all_errors set
            if excluded_reason is not None:
                all_errors = [{"code": "EXCLUDED_BY_POLICY", "field": None, "message": excluded_reason}]

            # canonical hash of destination row (for transformed/held maybe)
            row_hash = canonical_row_hash(destination_row)

            transformed_rows.append(
                {
                    "source_object": source_obj_name,
                    "source_row_index": source_row_index,
                    "target_object": target_obj_name,
                    "destination_row": destination_row,
                    "field_results": field_results,
                    "validation_errors": all_errors if disposition != "TRANSFORMED" else [],
                    "disposition": disposition,
                    "reason_codes": sorted({err.get("code") for err in all_errors if err.get("code")}),
                    "row_hash": row_hash,
                    "source_lineage": {
                        "source_row": source_row,
                        "mapping_version_id": mapping_version_id,
                    },
                }
            )

    # sort
    transformed_rows.sort(key=lambda r: (str(r.get("source_object") or ""), int(r.get("source_row_index") or 0), str(r.get("target_object") or "")))

    counts = Counter(row["disposition"] for row in transformed_rows)
    error_counts: Counter[str] = Counter()
    for row in transformed_rows:
        for err in row.get("validation_errors") or []:
            error_counts[str(err.get("code"))] += 1
        # transform-level errors are already represented in validation_errors
        # when applicable; avoid double counting field-level duplicates.

    status = TRANSFORMATION_STATUS_READY if transformed_rows or excluded_rows is not None else TRANSFORMATION_STATUS_READY
    # blocked if no rows? Not necessarily. Keep ready.

    summary = {
        "source_row_count": len(transformed_rows),
        "transformed_count": counts.get("TRANSFORMED", 0),
        "held_count": counts.get("HELD", 0),
        "rejected_count": counts.get("REJECTED", 0),
        "excluded_count": counts.get("EXCLUDED", 0),
        "disposition_counts": {key: counts.get(key, 0) for key in ROW_DISPOSITIONS},
        "error_count": sum(error_counts.values()),
        "error_counts": dict(sorted(error_counts.items())),
    }

    artifact = {
        "transformation_engine_version": TRANSFORMATION_ENGINE_VERSION,
        "transformation_rules_version": TRANSFORMATION_RULES_VERSION,
        "tenant_id": tenant_id,
        "project_id": project_id,
        "mapping_version_id": mapping_version_id,
        "mapping_artifact_sha256": mapping_artifact_sha256,
        "source_schema_snapshot_id": source_schema_snapshot_id,
        "target_schema_snapshot_id": target_schema_snapshot_id,
        "status": status,
        "relationship_plan_status": relationship_plan.get("status") if isinstance(relationship_plan, dict) else None,
        "rows": transformed_rows,
        "summary": summary,
        "data_quality": {
            "total_rows": len(transformed_rows),
            "transformed": counts.get("TRANSFORMED", 0),
            "held": counts.get("HELD", 0),
            "rejected": counts.get("REJECTED", 0),
            "excluded": counts.get("EXCLUDED", 0),
            "error_counts": dict(sorted(error_counts.items())),
        },
        "no_eval_exec": True,
        "no_destination_write": True,
        "note": "Deterministic transformation preview. Invalid rows are held or rejected explicitly; no silent truncation or correction.",
    }
    artifact["artifact_sha256"] = sha256_json(artifact)
    return artifact


def build_transformation_preview(*args, **kwargs):
    return build_transformation_artifact(*args, **kwargs)


def build_data_quality_report(*args, **kwargs):
    artifact = build_transformation_artifact(*args, **kwargs)
    return artifact.get("data_quality", {})


def build_data_quality_centre(*args, **kwargs):
    artifact = build_transformation_artifact(*args, **kwargs)
    return {
        "summary": artifact.get("summary"),
        "data_quality": artifact.get("data_quality"),
        "rows": artifact.get("rows"),
    }


# aliases
build_transformation_run = build_transformation_artifact
transform_rows = build_transformation_artifact
execute_transformation = build_transformation_artifact
data_quality_centre = build_data_quality_centre
