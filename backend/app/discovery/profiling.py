"""P03-W02 deterministic typed data profiling.

Counts are exact for complete (EXACT) profiles. When sampling is used the
profile is labelled SAMPLED, never exhaustive and never presented as exact
validation. Profiles store aggregates and statistics only; raw sensitive values
are never included and sensitive ranges are suppressed.
"""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from app.connectors.base import sha256_hex
from app.discovery.masking import classify_columns

ALGORITHM_VERSION = "p03-profile-v1"
DEFAULT_EXACT_ROW_LIMIT = 10_000
DEFAULT_SAMPLE_ROWS = 1_000


def _canonical_value(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dict):
        return sha256_hex(value)
    if isinstance(value, list):
        return sha256_hex(value)
    return str(value)


def _as_text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _parse_value(value: Any, normalized_type: str) -> tuple[bool, Any]:
    """Try to parse one non-null, non-empty value into the typed family."""
    text = _as_text(value).strip()
    try:
        if normalized_type == "integer":
            return True, int(text)
        if normalized_type == "numeric":
            parsed = Decimal(text)
            if not parsed.is_finite():
                return False, None
            return True, parsed
        if normalized_type == "date":
            return True, date.fromisoformat(text)
        if normalized_type == "timestamp":
            return True, datetime.fromisoformat(text.replace("Z", "+00:00"))
        if normalized_type == "time":
            return True, time.fromisoformat(text)
        if normalized_type == "boolean":
            lowered = text.lower()
            if lowered in {"true", "false", "1", "0", "t", "f", "yes", "no"}:
                return True, lowered in {"true", "1", "t", "yes"}
            return False, None
        if normalized_type == "uuid":
            return True, UUID(text)
    except (ValueError, TypeError, InvalidOperation):
        return False, None
    return False, None


_PARSEABILITY_TYPES = {"integer", "numeric", "date", "timestamp", "time", "boolean", "uuid"}


def _round_rate(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return round(numerator / denominator, 6)


def build_profile(
    *,
    snapshot_id: str,
    schema_hash: str,
    object_name: str,
    normalized_columns: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    total_rows: int,
    profile_mode: str,
    sampling: dict[str, Any] | None,
) -> dict[str, Any]:
    """Build a deterministic profile payload from evaluated rows."""
    sampled = profile_mode == "SAMPLED"
    evaluated_rows = len(rows)
    column_names = [str(column.get("name")) for column in normalized_columns]
    sensitivity_rules = classify_columns(column_names, rows)

    column_stats: list[dict[str, Any]] = []
    for column in normalized_columns:
        name = str(column.get("name"))
        normalized_type = str(column.get("normalized_type") or "unsupported")
        sensitive = name in sensitivity_rules
        values = [row.get(name) for row in rows]
        non_null_values = [value for value in values if value is not None]
        null_count = len(values) - len(non_null_values)
        empty_count = sum(
            1 for value in non_null_values if isinstance(value, str) and value == ""
        )
        non_empty = [
            value
            for value in non_null_values
            if not (isinstance(value, str) and value == "")
        ]
        distinct_values = {_canonical_value(value) for value in non_null_values}
        distinct_count = len(distinct_values)
        duplicate_value_count = len(non_null_values) - distinct_count

        lengths = [len(_as_text(value)) for value in non_empty if isinstance(value, str)]
        length_stats = (
            {
                "min": min(lengths),
                "max": max(lengths),
                "avg": round(sum(lengths) / len(lengths), 6) if lengths else None,
            }
            if lengths
            else None
        )

        parseability: dict[str, Any] | None = None
        parsed_values: list[Any] = []
        best_type: str | None = None
        if normalized_type in _PARSEABILITY_TYPES and not column.get("unsupported_type"):
            candidate_types = [normalized_type]
        elif normalized_type == "text":
            # File values remain inert text in schema evidence. Profiling reports
            # parseability for common candidate types without coercing or
            # changing the stored snapshot values.
            candidate_types = ["boolean", "integer", "numeric", "date", "timestamp", "uuid"]
        else:
            candidate_types = []
        if candidate_types:
            candidate_results: dict[str, Any] = {}
            best_parsed: list[Any] = []
            best_count = -1
            evaluated = len(non_empty)
            for candidate in candidate_types:
                parseable = 0
                unparseable = 0
                parsed_candidate: list[Any] = []
                for value in non_empty:
                    ok, parsed = _parse_value(value, candidate)
                    if ok:
                        parseable += 1
                        parsed_candidate.append(parsed)
                    else:
                        unparseable += 1
                candidate_results[candidate] = {
                    "parseable_count": parseable,
                    "unparseable_count": unparseable,
                    "parseability_rate": _round_rate(parseable, evaluated),
                }
                if parseable > best_count:
                    best_count = parseable
                    best_type = candidate
                    best_parsed = parsed_candidate
            chosen = candidate_results.get(best_type or "", {})
            parseable_count = int(chosen.get("parseable_count", 0)) if best_count > 0 else 0
            unparseable_count = evaluated - parseable_count
            if best_count <= 0:
                best_type = None
                best_parsed = []
            parsed_values = best_parsed
            parseability = {
                "target_type": best_type,
                "evaluated_count": evaluated,
                "parseable_count": parseable_count,
                "unparseable_count": unparseable_count,
                "parseability_rate": _round_rate(parseable_count, evaluated),
                "candidates": candidate_results,
            }

        range_stats: dict[str, Any] | None = None
        range_redacted = False
        range_type = best_type or normalized_type
        if range_type in {"integer", "numeric", "date", "timestamp", "time"}:
            if sensitive:
                range_redacted = True
            elif parsed_values:
                try:
                    minimum = min(parsed_values)
                    maximum = max(parsed_values)
                    range_stats = {"min": str(minimum), "max": str(maximum)}
                except TypeError:
                    range_stats = None

        column_stats.append(
            {
                "name": name,
                "native_type": column.get("native_type"),
                "normalized_type": normalized_type,
                "type_family": column.get("type_family"),
                "nullable": column.get("nullable"),
                "nullability_evidence": column.get("nullability_evidence"),
                "constraint_status": column.get("constraint_status"),
                "unsupported_type": bool(column.get("unsupported_type")),
                "sensitive": sensitive,
                "sensitivity_rule": sensitivity_rules.get(name),
                "count_scope": "SAMPLE_ESTIMATE" if sampled else "EXACT",
                "evaluated_rows": evaluated_rows,
                "null_count": null_count,
                "null_rate": _round_rate(null_count, evaluated_rows),
                "empty_string_count": empty_count,
                "non_null_count": len(non_null_values),
                "distinct_count": distinct_count,
                "distinct_rate": _round_rate(distinct_count, len(non_null_values)),
                "duplicate_value_count": duplicate_value_count,
                "length": length_stats,
                "range": range_stats,
                "range_redacted": range_redacted,
                "parseability": parseability,
            }
        )

    inferred_keys: list[dict[str, Any]] = []
    if not sampled and evaluated_rows == total_rows and total_rows >= 2:
        for stats in column_stats:
            if (
                stats["null_count"] == 0
                and stats["empty_string_count"] == 0
                and stats["distinct_count"] == total_rows
                and not stats["sensitive"]
            ):
                inferred_keys.append(
                    {
                        "columns": [stats["name"]],
                        "status": "INFERRED",
                        "rule": "NO_NULLS_DISTINCT_EQUALS_ROWS",
                        "evidence_scope": "EXACT_PROFILE",
                        "enforced": False,
                        "note": "Inferred candidate key only; not a declared constraint and not enforced.",
                    }
                )

    profile: dict[str, Any] = {
        "algorithm_version": ALGORITHM_VERSION,
        "snapshot_id": snapshot_id,
        "schema_hash": schema_hash,
        "object_name": object_name,
        "profile_mode": profile_mode,
        "exhaustive": not sampled,
        "exact_counts": not sampled,
        "labels": {
            "counts": "SAMPLE_ESTIMATE" if sampled else "EXACT",
            "inferred_keys": "INFERRED_NOT_ENFORCED",
            "unknown_constraints": "UNKNOWN_NOT_COERCED",
        },
        "warning": (
            "Sample estimates are not exhaustive validation; use a complete profile for exact counts."
            if sampled
            else None
        ),
        "total_rows": total_rows,
        "evaluated_rows": evaluated_rows,
        "sample": sampling,
        "columns": column_stats,
        "inferred_keys": inferred_keys,
    }
    return profile


def profile_result_hash(profile: dict[str, Any]) -> str:
    return sha256_hex(profile)
