"""P04 deterministic entity and field mapping engine.

All rules are versioned constants. Outcomes are decided by deterministic rules,
not by the confidence rank. The rank is an explainable ordering score and is
never a probability. No LLM, no destination write and no row values are used.
"""

from __future__ import annotations

import re
from typing import Any

from app.connectors.base import sha256_hex

ENGINE_VERSION = "p04-engine-v1"
RULES_VERSION = "p04-rules-v1"
SCORE_VERSION = "p04-score-v1"

SCORE_WEIGHTS: dict[str, float] = {
    "NAME_EXACT": 0.55,
    "APPROVED_ALIAS": 0.25,
    "TYPE_COMPATIBLE": 0.12,
    "ENTITY_EVIDENCE": 0.08,
}

DISPOSITIONS = (
    "AUTO_DIRECT",
    "REVIEW_REQUIRED",
    "UNMAPPED",
    "IGNORE_WITH_REASON",
    "DEFAULT",
    "TRANSFORM",
    "LOOKUP",
)
COVERED_DISPOSITIONS = ("AUTO_DIRECT", "DEFAULT", "TRANSFORM", "LOOKUP")

# Approved non-executing operation references for P04. Each reference is an
# identifier only. P04 does not execute transforms or lookups; execution
# validation remains an explicit P07 limitation.
TRANSFORM_OPERATIONS = (
    "trim",
    "uppercase",
    "lowercase",
    "title_case",
    "parse_date",
    "parse_timestamp",
    "parse_integer",
    "parse_decimal",
    "parse_boolean",
    "cast_integer",
    "cast_number",
    "cast_string",
    "cast_boolean",
    "cast_date",
    "round_decimal",
    "date_to_datetime",
    "datetime_to_date",
    "timezone_convert",
    "enum_lookup",
    "split",
    "concat",
)
_SAFE_REFERENCE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,99}$")
_INTEGER_TEXT = re.compile(r"^-?[0-9]+$")
_NUMERIC_TEXT = re.compile(r"^-?[0-9]+(\.[0-9]+)?$")
_LOOKUP_KEYS = {"lookup_set", "lookup_key", "lookup_value"}

# Approved entity aliases, scoped to a domain. Mapping never invents keys or
# relationships; these only connect an object name to a target entity concept.
ENTITY_ALIASES: dict[str, dict[str, set[str]]] = {
    "crm": {
        "organizations": {"organizations", "organization", "accounts", "account"},
        "people": {"people", "person", "contacts", "contact"},
    },
    "academic": {
        "students": {"students", "student", "learners", "learner"},
        "registrations": {
            "registrations",
            "registration",
            "enrolments",
            "enrolment",
        },
    },
}

# Approved field aliases scoped to a domain. Both names must be in one group.
FIELD_ALIASES: dict[str, dict[str, set[str]]] = {
    "generic": {
        "name": {"name", "display_name", "full_name", "organization_name"},
        "email": {"email", "email_address"},
        "created_date": {"created_at", "created_on", "created_date"},
    },
    "crm": {
        "name": {"name", "organization_name"},
        "email": {"email", "email_address"},
        "created_date": {"created_on", "created_at"},
    },
    "academic": {
        "name": {"name", "display_name"},
        "created_date": {"joined_on", "start_date"},
    },
}

_COMPATIBLE_TYPE_PAIRS = {
    ("integer", "numeric"),
    ("date", "timestamp"),
}
_COMPATIBLE_BOTH_WAYS = {("integer", "numeric"), ("date", "timestamp")}


def _tokens(value: str) -> set[str]:
    parts = re.split(r"[^a-z0-9]+", value.strip().lower())
    return {part for part in parts if part}


def _singular_tokens() -> dict[str, tuple[str, str]]:
    lookup: dict[str, tuple[str, str]] = {}
    for domain, entities in ENTITY_ALIASES.items():
        for entity, aliases in entities.items():
            for alias in aliases:
                lookup[alias] = (domain, entity)
                if alias.endswith("ies"):
                    lookup[alias[:-3] + "y"] = (domain, entity)
                if alias.endswith("s"):
                    lookup[alias[:-1]] = (domain, entity)
    return lookup


_ENTITY_TOKEN_LOOKUP = _singular_tokens()


def _object_entity_candidates(object_name: str) -> list[tuple[str, str]]:
    tokens = _tokens(object_name)
    found: set[tuple[str, str]] = set()
    for domain, entities in ENTITY_ALIASES.items():
        for entity, aliases in entities.items():
            if tokens & aliases:
                found.add((domain, entity))
    return sorted(found)


def _object_entity(object_name: str) -> tuple[str, str] | None:
    candidates = _object_entity_candidates(object_name)
    if len(candidates) == 1:
        return candidates[0]
    return None


def detect_domains(
    source_schema: dict[str, Any],
    target_schema: dict[str, Any],
) -> list[str]:
    domains: set[str] = set()
    for schema in (source_schema, target_schema):
        for obj in schema.get("objects") or []:
            for domain, _entity in _object_entity_candidates(str(obj.get("name") or "")):
                domains.add(domain)
    return sorted(domains)


def _alias_groups(domains: list[str]) -> list[set[str]]:
    groups: list[set[str]] = []
    for scope in ["generic", *domains]:
        for names in FIELD_ALIASES.get(scope, {}).values():
            groups.append(names)
    return groups


def _token_suffix_split(name: str) -> tuple[str, str]:
    lowered = name.strip().lower()
    if "_" not in lowered:
        return "", lowered
    stem, suffix = lowered.rsplit("_", 1)
    return stem, suffix


def _compatible_type(source: dict[str, Any], target: dict[str, Any]) -> bool:
    if source.get("unsupported_type") or target.get("unsupported_type"):
        return False
    source_type = str(source.get("normalized_type") or "unsupported")
    target_type = str(target.get("normalized_type") or "unsupported")
    if source_type == "unsupported" or target_type == "unsupported":
        return False
    if source_type == target_type:
        return True
    pair = (source_type, target_type)
    if pair in _COMPATIBLE_TYPE_PAIRS:
        return True
    if (target_type, source_type) in _COMPATIBLE_TYPE_PAIRS and pair in _COMPATIBLE_BOTH_WAYS:
        return True
    return False


def _field_key(object_name: str, column_name: str) -> str:
    return f"{object_name}.{column_name}"


def _target_required(target_object: dict[str, Any], column: dict[str, Any]) -> bool:
    """Required means declared NOT NULL or a declared primary key.

    File-based destinations keep explicit UNKNOWN nullability; an UNKNOWN
    target field is treated as required so it receives an explicit disposition.
    """
    if bool(column.get("primary_key")):
        return True
    nullable = column.get("nullable")
    if nullable is False:
        return True
    if nullable is None:
        return True
    return False


def _score_components(
    *,
    rule: str,
    alias_name: str | None,
    type_compatible: bool,
    entity_evidence: bool,
    entity_mismatch: bool,
) -> tuple[float, list[dict[str, Any]]]:
    components: list[dict[str, Any]] = []
    total = 0.0

    def add(component: str, satisfied: bool, note: str) -> None:
        nonlocal total
        weight = SCORE_WEIGHTS[component]
        points = weight if satisfied else 0.0
        total += points
        components.append(
            {
                "component": component,
                "satisfied": satisfied,
                "max_points": weight,
                "points": points,
                "note": note,
            }
        )

    add(
        "NAME_EXACT",
        rule == "NAME_EXACT",
        "Source and target column names match exactly (case-insensitive).",
    )
    alias_satisfied = rule in {
        "ALIAS_ENTITY_IDENTIFIER",
        "ALIAS_FIELD",
        "ALIAS_SUFFIX_ID_CODE",
    }
    add(
        "APPROVED_ALIAS",
        alias_satisfied,
        f"Approved alias rule: {alias_name}" if alias_satisfied else "No approved alias matched.",
    )
    add(
        "TYPE_COMPATIBLE",
        type_compatible,
        "Normalized types are compatible for direct mapping."
        if type_compatible
        else "Normalized types are not compatible for direct mapping.",
    )
    add(
        "ENTITY_EVIDENCE",
        entity_evidence,
        "Object names resolve to the same entity concept."
        if entity_evidence
        else (
            "Object names resolve to different entity concepts."
            if entity_mismatch
            else "Entity evidence is absent or ambiguous; not used as proof."
        ),
    )
    return round(total, 4), components


def _match_rule(
    *,
    source_object: dict[str, Any],
    source_column: dict[str, Any],
    target_object: dict[str, Any],
    target_column: dict[str, Any],
    alias_groups: list[set[str]],
) -> tuple[str, str, int] | None:
    source_name = str(source_column.get("name") or "")
    target_name = str(target_column.get("name") or "")
    if source_name.casefold() == target_name.casefold():
        return "NAME_EXACT", f"NAME:{target_name}", 3

    source_entity = _object_entity(str(source_object.get("name") or ""))
    target_entity = _object_entity(str(target_object.get("name") or ""))

    source_stem, source_suffix = _token_suffix_split(source_name)
    target_stem, target_suffix = _token_suffix_split(target_name)

    source_ref = _ENTITY_TOKEN_LOOKUP.get(source_stem)
    target_ref = _ENTITY_TOKEN_LOOKUP.get(target_stem)

    if target_suffix in {"id", "code"} and source_suffix in {"id", "code"}:
        # Own-entity identifier: <source object entity> identifier -> target.id
        if (
            target_name.casefold() == "id"
            and source_entity is not None
            and source_entity == target_entity
            and source_ref == source_entity
        ):
            return (
                "ALIAS_ENTITY_IDENTIFIER",
                f"ENTITY_PK:{source_entity[1]}",
                2,
            )
        # Foreign-entity identifier or reference: <prefix>_id/_code -> <prefix>_id
        if (
            target_suffix == "id"
            and source_ref is not None
            and target_ref is not None
            and source_ref == target_ref
            and source_entity is not None
            and source_entity == target_entity
        ):
            return (
                "ALIAS_ENTITY_IDENTIFIER",
                f"ENTITY_REF:{target_ref[1]}",
                2,
            )
        if (
            target_suffix == "id"
            and source_suffix == "code"
            and source_stem == target_stem
            and (source_entity is None or target_entity is None or source_entity == target_entity)
        ):
            return ("ALIAS_SUFFIX_ID_CODE", f"SUFFIX_ID_CODE:{target_stem}", 2)

    for group in alias_groups:
        if source_name.casefold() in group and target_name.casefold() in group:
            return ("ALIAS_FIELD", f"FIELD_GROUP:{target_name}", 1)
    return None


def _evaluate_field(
    *,
    source_objects: list[dict[str, Any]],
    target_object: dict[str, Any],
    target_column: dict[str, Any],
    alias_groups: list[set[str]],
    exact_source_targets: dict[str, set[str]],
) -> dict[str, Any]:
    target_object_name = str(target_object.get("name") or "")
    target_column_name = str(target_column.get("name") or "")
    target_key = _field_key(target_object_name, target_column_name)
    target_entity = _object_entity(target_object_name)
    target_type = target_column.get("normalized_type")

    raw_candidates: list[dict[str, Any]] = []
    for source_object in source_objects:
        source_object_name = str(source_object.get("name") or "")
        source_entity = _object_entity(source_object_name)
        for source_column in source_object.get("columns") or []:
            matched = _match_rule(
                source_object=source_object,
                source_column=source_column,
                target_object=target_object,
                target_column=target_column,
                alias_groups=alias_groups,
            )
            if matched is None:
                continue
            rule, alias_name, priority = matched
            source_name = str(source_column.get("name") or "")
            source_key = _field_key(source_object_name, source_name)
            type_compatible = _compatible_type(source_column, target_column)
            entity_mismatch = bool(
                source_entity is not None
                and target_entity is not None
                and source_entity != target_entity
            )
            entity_evidence = bool(
                source_entity is not None
                and target_entity is not None
                and source_entity == target_entity
            )
            blocking: list[str] = []
            if not type_compatible:
                blocking.append("TYPE_INCOMPATIBLE")
            if source_column.get("unsupported_type") or target_column.get("unsupported_type"):
                blocking.append("UNSUPPORTED_TYPE")
            if entity_mismatch:
                blocking.append("ENTITY_EVIDENCE_MISMATCH")
            if rule != "NAME_EXACT":
                other_exact = exact_source_targets.get(source_key, set()) - {target_key}
                if other_exact:
                    blocking.append("MISLEADING_ALIAS")
            score, components = _score_components(
                rule=rule,
                alias_name=alias_name,
                type_compatible=type_compatible,
                entity_evidence=entity_evidence,
                entity_mismatch=entity_mismatch,
            )
            raw_candidates.append(
                {
                    "source_field": source_key,
                    "source_object": source_object_name,
                    "source_column": source_name,
                    "source_type": source_column.get("normalized_type"),
                    "rule": rule,
                    "alias": alias_name,
                    "rule_priority": priority,
                    "type_compatible": type_compatible,
                    "entity_evidence": entity_evidence,
                    "entity_mismatch": entity_mismatch,
                    "blocking_reasons": blocking,
                    "score": score,
                    "score_components": components,
                    "eligible_for_auto": False,
                }
            )

    raw_candidates.sort(
        key=lambda item: (
            -item["rule_priority"],
            -int(item["entity_evidence"]),
            -int(item["type_compatible"]),
            item["source_field"],
        )
    )

    review_reasons: list[str] = []
    chosen: dict[str, Any] | None = None
    if raw_candidates:
        chosen = raw_candidates[0]
        tied = [
            item
            for item in raw_candidates[1:]
            if item["rule_priority"] == chosen["rule_priority"]
            and item["entity_evidence"] == chosen["entity_evidence"]
        ]
        if tied:
            review_reasons.append("CANDIDATE_COLLISION")
            for item in [chosen, *tied]:
                item["blocking_reasons"] = sorted(
                    set(item["blocking_reasons"]) | {"CANDIDATE_COLLISION"}
                )
                item["eligible_for_auto"] = False
        for reason in chosen["blocking_reasons"]:
            if reason not in review_reasons:
                review_reasons.append(reason)
        chosen["eligible_for_auto"] = not chosen["blocking_reasons"]

    reason_codes = list(review_reasons)
    if chosen is not None and not review_reasons:
        reason_codes.append(chosen["rule"])
        if chosen["entity_evidence"]:
            reason_codes.append("ENTITY_EVIDENCE_MATCH")

    if chosen is None:
        disposition = "UNMAPPED"
        reason_codes = ["NO_CANDIDATE"]
    elif chosen["eligible_for_auto"] and not review_reasons:
        disposition = "AUTO_DIRECT"
    else:
        disposition = "REVIEW_REQUIRED"

    return {
        "target_field": target_key,
        "target_object": target_object_name,
        "target_column": target_column_name,
        "target_type": target_type,
        "target_nullable": target_column.get("nullable"),
        "target_constraint_status": target_column.get("constraint_status"),
        "target_required": _target_required(target_object, target_column),
        "source_field": chosen["source_field"] if chosen else None,
        "source_type": chosen["source_type"] if chosen else None,
        "disposition": disposition,
        "review_required": disposition == "REVIEW_REQUIRED",
        "auto_eligible": bool(
            chosen is not None and chosen["eligible_for_auto"] and not review_reasons
        ),
        "reason_codes": reason_codes,
        "review_reasons": review_reasons,
        "score": chosen["score"] if chosen else 0.0,
        "score_version": SCORE_VERSION,
        "score_components": chosen["score_components"] if chosen else [],
        "candidates": raw_candidates,
        "evidence": {
            "rule": chosen["rule"] if chosen else None,
            "alias": chosen["alias"] if chosen else None,
            "type_compatible": chosen["type_compatible"] if chosen else None,
            "entity_evidence": chosen["entity_evidence"] if chosen else None,
            "candidate_count": len(raw_candidates),
            "note": "Score is an explainable deterministic rank, not a probability.",
        },
        "explicit": False,
        "reason": None,
        "default_value": None,
        "transform": None,
        "lookup": None,
    }


def _safe_reference(value: Any) -> bool:
    return isinstance(value, str) and bool(_SAFE_REFERENCE.match(value.strip()))


def _lookup_reference_valid(value: Any) -> bool:
    if isinstance(value, str):
        return _safe_reference(value)
    if isinstance(value, dict):
        if not value or set(value) - _LOOKUP_KEYS:
            return False
        if "lookup_set" not in value:
            return False
        return all(_safe_reference(item) for item in value.values())
    return False


def _default_present(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    return True


def _default_scalar(value: Any) -> bool:
    return _default_present(value) and isinstance(value, (str, int, float, bool))


def binding_is_valid(field: dict[str, Any]) -> bool:
    """Single eligibility rule for coverage, accepted counts and uncovered lists.

    A covered disposition needs a valid, complete binding: an eligible
    automatic candidate, a present default value, or an explicit source and
    approved transform operation reference, or an explicit source and safe
    lookup reference. Invalid bindings never count as covered.
    """
    disposition = field.get("disposition")
    if disposition == "AUTO_DIRECT":
        return bool(
            field.get("source_field")
            and not field.get("review_reasons")
            and field.get("auto_eligible", True)
        )
    if disposition == "DEFAULT":
        return _default_scalar(field.get("default_value"))
    if disposition == "TRANSFORM":
        transform = field.get("transform")
        return bool(
            field.get("source_field")
            and isinstance(transform, str)
            and transform.strip() in TRANSFORM_OPERATIONS
        )
    if disposition == "LOOKUP":
        return bool(
            field.get("source_field") and _lookup_reference_valid(field.get("lookup"))
        )
    return False


def compute_coverage(fields: list[dict[str, Any]]) -> dict[str, Any]:
    disposition_counts: dict[str, int] = {name: 0 for name in DISPOSITIONS}
    per_object: dict[str, dict[str, Any]] = {}
    required_total = 0
    required_covered = 0
    auto_accepted = 0
    review_required = 0
    source_fields_used: set[str] = set()
    explicit_complete = True
    uncovered_required: list[str] = []

    for field in fields:
        disposition = field.get("disposition")
        if disposition not in DISPOSITIONS:
            explicit_complete = False
            continue
        disposition_counts[disposition] += 1
        if field.get("source_field"):
            source_fields_used.add(str(field["source_field"]))
        covered = binding_is_valid(field)
        if disposition == "AUTO_DIRECT" and covered:
            auto_accepted += 1
        if disposition == "REVIEW_REQUIRED":
            review_required += 1
        obj = per_object.setdefault(
            str(field.get("target_object")),
            {
                "target_fields": 0,
                "required_fields": 0,
                "required_covered": 0,
                "review_required": 0,
                "dispositions": {},
            },
        )
        obj["target_fields"] += 1
        obj["dispositions"][disposition] = obj["dispositions"].get(disposition, 0) + 1
        if field.get("target_required"):
            required_total += 1
            obj["required_fields"] += 1
            if covered:
                required_covered += 1
                obj["required_covered"] += 1
            else:
                uncovered_required.append(str(field.get("target_field")))
        if disposition == "REVIEW_REQUIRED":
            obj["review_required"] += 1

    return {
        "target_fields": len(fields),
        "required_fields": required_total,
        "required_covered": required_covered,
        "required_coverage": (
            round(required_covered / required_total, 6) if required_total else None
        ),
        "auto_accepted": auto_accepted,
        "review_required": review_required,
        "disposition_counts": disposition_counts,
        "every_field_has_explicit_disposition": explicit_complete,
        "uncovered_required_fields": uncovered_required,
        "source_fields_referenced": len(source_fields_used),
        "per_object": per_object,
        "draft_only": True,
        "approval_status": "NOT_APPLICABLE_P04",
        "migration_readiness": "NOT_EVALUATED",
        "note": (
            "Draft coverage only. A field is covered when one binding is valid and "
            "complete; invalid automatic bindings, review-required and unmapped fields "
            "are not covered. Coverage is not an approval or migration-readiness result."
        ),
    }


def build_mapping_artifact(
    source_schema: dict[str, Any],
    target_schema: dict[str, Any],
    *,
    bindings: dict[str, Any],
    version: int = 1,
    parent_version_id: str | None = None,
) -> dict[str, Any]:
    domains = detect_domains(source_schema, target_schema)
    alias_groups = _alias_groups(domains)
    source_objects = list(source_schema.get("objects") or [])
    target_objects = list(target_schema.get("objects") or [])

    exact_source_targets: dict[str, set[str]] = {}
    for target_object in target_objects:
        target_name = str(target_object.get("name") or "")
        for target_column in target_object.get("columns") or []:
            target_key = _field_key(target_name, str(target_column.get("name") or ""))
            for source_object in source_objects:
                source_name = str(source_object.get("name") or "")
                for source_column in source_object.get("columns") or []:
                    if str(source_column.get("name") or "").casefold() == str(
                        target_column.get("name") or ""
                    ).casefold():
                        source_key = _field_key(
                            source_name, str(source_column.get("name") or "")
                        )
                        exact_source_targets.setdefault(source_key, set()).add(target_key)

    fields: list[dict[str, Any]] = []
    for target_object in target_objects:
        for target_column in target_object.get("columns") or []:
            fields.append(
                _evaluate_field(
                    source_objects=source_objects,
                    target_object=target_object,
                    target_column=target_column,
                    alias_groups=alias_groups,
                    exact_source_targets=exact_source_targets,
                )
            )

    # Collision: one source field cannot be auto-accepted for two target fields.
    auto_by_source: dict[str, list[dict[str, Any]]] = {}
    for field in fields:
        if field["disposition"] == "AUTO_DIRECT" and field.get("source_field"):
            auto_by_source.setdefault(str(field["source_field"]), []).append(field)
    for items in auto_by_source.values():
        if len(items) > 1:
            for field in items:
                field["disposition"] = "REVIEW_REQUIRED"
                field["review_required"] = True
                if "COLLISION_SOURCE_FIELD_REUSED" not in field["review_reasons"]:
                    field["review_reasons"].append("COLLISION_SOURCE_FIELD_REUSED")
                if "COLLISION_SOURCE_FIELD_REUSED" not in field["reason_codes"]:
                    field["reason_codes"].append("COLLISION_SOURCE_FIELD_REUSED")

    artifact = {
        "engine_version": ENGINE_VERSION,
        "rules_version": RULES_VERSION,
        "score_version": SCORE_VERSION,
        "version": version,
        "parent_version_id": parent_version_id,
        "approval_inherited": False,
        "domains": domains,
        "bindings": bindings,
        "status_vocabulary": list(DISPOSITIONS),
        "score_weights": SCORE_WEIGHTS,
        "fields": fields,
        "coverage": compute_coverage(fields),
        "note": (
            "Deterministic mapping candidates. Confidence is an explainable rank, "
            "not a probability. No AI approval and no destination write."
        ),
    }
    return artifact


def mapping_artifact_hash(artifact: dict[str, Any]) -> str:
    return sha256_hex(artifact)


def validate_dispositions(
    *,
    artifact: dict[str, Any],
    supplied: list[dict[str, Any]],
    source_schema: dict[str, Any],
) -> list[dict[str, Any]]:
    """Validate a complete explicit disposition set for editing a draft.

    Raises ApiError-compatible ValueError tuples via MappingValidationError.
    """
    fields_by_key = {field["target_field"]: field for field in artifact.get("fields") or []}
    if not isinstance(supplied, list):
        raise MappingValidationError("MAPPING_DISPOSITIONS_INVALID", "Dispositions must be a list.")
    source_field_keys = {
        _field_key(str(obj.get("name") or ""), str(col.get("name") or ""))
        for obj in source_schema.get("objects") or []
        for col in obj.get("columns") or []
    }
    seen: set[str] = set()
    normalized: list[dict[str, Any]] = []
    auto_sources: dict[str, str] = {}
    for item in supplied:
        if not isinstance(item, dict):
            raise MappingValidationError(
                "MAPPING_DISPOSITIONS_INVALID", "Each disposition must be an object."
            )
        target_field = str(item.get("target_field") or "")
        if target_field not in fields_by_key:
            raise MappingValidationError(
                "MAPPING_TARGET_FIELD_UNKNOWN",
                "A disposition references a target field that is not in this mapping.",
            )
        if target_field in seen:
            raise MappingValidationError(
                "MAPPING_DISPOSITION_DUPLICATE",
                "A target field has more than one disposition.",
            )
        seen.add(target_field)
        disposition = str(item.get("disposition") or "")
        if disposition not in DISPOSITIONS:
            raise MappingValidationError(
                "MAPPING_DISPOSITION_INVALID",
                "The mapping disposition is not in the approved vocabulary.",
            )
        current = fields_by_key[target_field]
        source_field = item.get("source_field", current.get("source_field"))
        if source_field is not None:
            source_field = str(source_field)
            if source_field not in source_field_keys:
                raise MappingValidationError(
                    "MAPPING_SOURCE_FIELD_UNKNOWN",
                    "A disposition references a source field that is not in the source schema.",
                )
        reason = item.get("reason")
        if reason is not None:
            if not isinstance(reason, str):
                raise MappingValidationError(
                    "MAPPING_PARAMETER_INVALID", "Reason must be text."
                )
            reason = reason.strip()
            if len(reason) > 500 or any(ord(ch) < 32 for ch in reason):
                raise MappingValidationError(
                    "MAPPING_PARAMETER_INVALID",
                    "Reason must be at most 500 characters without control characters.",
                )
        default_value = item.get("default_value")
        transform = item.get("transform")
        lookup = item.get("lookup")

        if disposition == "IGNORE_WITH_REASON" and not reason:
            raise MappingValidationError(
                "MAPPING_REASON_REQUIRED",
                "IGNORE_WITH_REASON requires a non-empty reason.",
            )
        if disposition == "DEFAULT":
            if not _default_present(default_value):
                raise MappingValidationError(
                    "MAPPING_DEFAULT_REQUIRED",
                    "DEFAULT requires an explicit default value.",
                )
            _validate_default_value(default_value, current.get("target_type"))
        if disposition == "TRANSFORM":
            if not transform or (isinstance(transform, str) and not transform.strip()):
                raise MappingValidationError(
                    "MAPPING_TRANSFORM_REQUIRED",
                    "TRANSFORM requires an approved transform reference.",
                )
            if not _safe_reference(transform):
                raise MappingValidationError(
                    "MAPPING_TRANSFORM_INVALID",
                    "TRANSFORM must be one approved operation reference name; code and SQL text are rejected.",
                )
            transform = str(transform).strip()
            if transform not in TRANSFORM_OPERATIONS:
                raise MappingValidationError(
                    "MAPPING_TRANSFORM_UNSUPPORTED",
                    f"TRANSFORM operation is not approved for P04: {transform}.",
                )
            if not source_field:
                raise MappingValidationError(
                    "MAPPING_SOURCE_REQUIRED",
                    "TRANSFORM requires a source field.",
                )
        else:
            transform = None
        if disposition == "LOOKUP":
            if not lookup or (isinstance(lookup, str) and not lookup.strip()):
                raise MappingValidationError(
                    "MAPPING_LOOKUP_REQUIRED",
                    "LOOKUP requires an explicit lookup reference.",
                )
            if not _lookup_reference_valid(lookup):
                raise MappingValidationError(
                    "MAPPING_LOOKUP_INVALID",
                    "LOOKUP must be an approved lookup_set reference or an object with lookup_set and optional lookup_key or lookup_value names; code and SQL text are rejected.",
                )
            if isinstance(lookup, dict):
                lookup = {key: str(value).strip() for key, value in lookup.items()}
            else:
                lookup = str(lookup).strip()
            if not source_field:
                raise MappingValidationError(
                    "MAPPING_SOURCE_REQUIRED",
                    "LOOKUP requires a source field.",
                )
        else:
            lookup = None
        if disposition == "DEFAULT":
            transform = None
            lookup = None
        if disposition == "AUTO_DIRECT":
            if not source_field:
                raise MappingValidationError(
                    "MAPPING_SOURCE_REQUIRED",
                    "AUTO_DIRECT requires a resolved source field.",
                )
            candidate = next(
                (
                    candidate
                    for candidate in current.get("candidates") or []
                    if candidate["source_field"] == source_field
                ),
                None,
            )
            if candidate is None:
                raise MappingValidationError(
                    "MAPPING_AUTO_CANDIDATE_NOT_FOUND",
                    "AUTO_DIRECT must reference a deterministic candidate for this field.",
                )
            if (
                candidate.get("blocking_reasons")
                or not candidate.get("type_compatible")
                or candidate.get("entity_mismatch")
            ):
                raise MappingValidationError(
                    "MAPPING_AUTO_CANDIDATE_INELIGIBLE",
                    "AUTO_DIRECT is rejected for a blocked, ambiguous or incompatible candidate; use REVIEW_REQUIRED.",
                )
            if source_field in auto_sources:
                raise MappingValidationError(
                    "MAPPING_AUTO_SOURCE_COLLISION",
                    "One source field cannot be AUTO_DIRECT for more than one destination field.",
                )
            auto_sources[source_field] = target_field
        normalized.append(
            {
                "target_field": target_field,
                "disposition": disposition,
                "source_field": source_field,
                "reason": reason or None,
                "default_value": default_value,
                "transform": transform,
                "lookup": lookup,
            }
        )

    missing = sorted(set(fields_by_key) - seen)
    if missing:
        raise MappingValidationError(
            "MAPPING_DISPOSITION_MISSING",
            "Every destination field must have exactly one explicit disposition.",
        )
    return normalized


class MappingValidationError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _validate_default_value(value: Any, target_type: Any) -> None:
    if isinstance(value, (dict, list)) or value is None:
        raise MappingValidationError(
            "MAPPING_DEFAULT_INVALID_TYPE",
            "DEFAULT value must be a single scalar value.",
        )
    normalized_type = str(target_type or "text")
    if normalized_type in {"date", "timestamp"}:
        raise MappingValidationError(
            "MAPPING_DEFAULT_TYPE_INCOMPATIBLE",
            "A text default is not compatible with a typed date destination; use an explicit TRANSFORM disposition.",
        )
    if isinstance(value, str):
        if len(value) > 500 or any(ord(ch) < 32 for ch in value):
            raise MappingValidationError(
                "MAPPING_DEFAULT_INVALID_TYPE",
                "DEFAULT text must be at most 500 characters without control characters.",
            )
        text = value.strip()
        if normalized_type == "integer" and not _INTEGER_TEXT.match(text):
            raise MappingValidationError(
                "MAPPING_DEFAULT_TYPE_INCOMPATIBLE",
                "DEFAULT value is not compatible with the integer destination type.",
            )
        if normalized_type == "numeric" and not _NUMERIC_TEXT.match(text):
            raise MappingValidationError(
                "MAPPING_DEFAULT_TYPE_INCOMPATIBLE",
                "DEFAULT value is not compatible with the numeric destination type.",
            )
        if normalized_type == "boolean" and text.lower() not in {"true", "false"}:
            raise MappingValidationError(
                "MAPPING_DEFAULT_TYPE_INCOMPATIBLE",
                "DEFAULT value is not compatible with the boolean destination type.",
            )
        return
    if normalized_type == "integer" and (isinstance(value, bool) or not isinstance(value, int)):
        raise MappingValidationError(
            "MAPPING_DEFAULT_TYPE_INCOMPATIBLE",
            "DEFAULT value is not compatible with the integer destination type.",
        )
    if normalized_type == "numeric" and (isinstance(value, bool) or not isinstance(value, (int, float))):
        raise MappingValidationError(
            "MAPPING_DEFAULT_TYPE_INCOMPATIBLE",
            "DEFAULT value is not compatible with the numeric destination type.",
        )
    if normalized_type == "boolean" and not isinstance(value, bool):
        raise MappingValidationError(
            "MAPPING_DEFAULT_TYPE_INCOMPATIBLE",
            "DEFAULT value is not compatible with the boolean destination type.",
        )
    if normalized_type in {"text", "string"} and not isinstance(value, str):
        raise MappingValidationError(
            "MAPPING_DEFAULT_TYPE_INCOMPATIBLE",
            "DEFAULT value is not compatible with the text destination type.",
        )


def apply_dispositions(
    artifact: dict[str, Any],
    normalized: list[dict[str, Any]],
) -> dict[str, Any]:
    """Return a new artifact with explicit dispositions applied and coverage recomputed."""
    dispositions = {item["target_field"]: item for item in normalized}
    fields: list[dict[str, Any]] = []
    for field in artifact.get("fields") or []:
        updated = dict(field)
        chosen = dispositions[field["target_field"]]
        updated["disposition"] = chosen["disposition"]
        updated["review_required"] = chosen["disposition"] == "REVIEW_REQUIRED"
        updated["source_field"] = chosen["source_field"]
        updated["explicit"] = True
        updated["reason"] = chosen["reason"]
        updated["default_value"] = chosen["default_value"]
        updated["transform"] = chosen["transform"]
        updated["lookup"] = chosen["lookup"]
        updated["auto_eligible"] = False
        if chosen["disposition"] == "AUTO_DIRECT":
            candidate = next(
                (
                    item
                    for item in field.get("candidates") or []
                    if item["source_field"] == chosen["source_field"]
                ),
                None,
            )
            if candidate is not None:
                updated["source_type"] = candidate["source_type"]
                updated["score"] = candidate["score"]
                updated["score_components"] = candidate["score_components"]
                updated["auto_eligible"] = True
                updated["review_reasons"] = []
                updated["reason_codes"] = [candidate["rule"]] + (
                    ["ENTITY_EVIDENCE_MATCH"] if candidate["entity_evidence"] else []
                )
                evidence = dict(field.get("evidence") or {})
                evidence.update(
                    {
                        "rule": candidate["rule"],
                        "alias": candidate["alias"],
                        "type_compatible": candidate["type_compatible"],
                        "entity_evidence": candidate["entity_evidence"],
                        "candidate_count": len(field.get("candidates") or []),
                        "selected_source_field": candidate["source_field"],
                    }
                )
                updated["evidence"] = evidence
        elif chosen["disposition"] == "REVIEW_REQUIRED":
            review_reasons = list(field.get("review_reasons") or [])
            if not review_reasons:
                review_reasons = ["MANUAL_REVIEW"]
            updated["review_reasons"] = review_reasons
            updated["reason_codes"] = list(review_reasons)
        else:
            updated["review_reasons"] = []
            updated["reason_codes"] = [chosen["disposition"]]
        fields.append(updated)
    new_artifact = dict(artifact)
    new_artifact["fields"] = fields
    new_artifact["coverage"] = compute_coverage(fields)
    return new_artifact
