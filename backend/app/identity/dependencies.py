"""P06-W02/W03 deterministic relationship and dependency planner.

Relationships come only from declared target schema foreign keys. The planner
builds a deterministic parent-before-child order, retains edge provenance,
resolves child references against project-scoped identity registries, holds
orphans and unresolved ties explicitly and blocks unsupported cycles unless an
explicit validated target strategy applies. No foreign key is invented and no
row is silently merged, nulled or duplicated.
"""

from __future__ import annotations

from typing import Any

from app.identity.keys import (
    KEY_TYPES,
    canonical_json,
    canonicalize_value,
    sha256_json,
)

PLANNER_VERSION = "p06-relationships-v1"
CYCLE_STRATEGIES = ("REJECT", "DEFER_NULLABLE_SELF_REFERENCE")
COVERED_SOURCE_DISPOSITIONS = ("AUTO_DIRECT",)
UNSUPPORTED_RELATIONSHIP_SEMANTICS = ("TRANSFORM", "LOOKUP", "REVIEW_REQUIRED", "UNMAPPED", "DEFAULT", "IGNORE_WITH_REASON")

CYCLE_UNSUPPORTED = "CYCLE_UNSUPPORTED"
ORPHAN_REFERENCE = "ORPHAN_REFERENCE"
INVALID_REFERENCE_KEY = "INVALID_REFERENCE_KEY"
UNRESOLVED_RELATIONSHIP = "UNRESOLVED_RELATIONSHIP"
UNSUPPORTED_RELATIONSHIP_SEMANTIC = "UNSUPPORTED_RELATIONSHIP_SEMANTIC"
UNRESOLVED_RELATIONSHIP_TARGET = "UNRESOLVED_RELATIONSHIP_TARGET"
UNRESOLVED_RELATIONSHIP_DECLARATION = "UNRESOLVED_RELATIONSHIP_DECLARATION"
DUPLICATE_RELATIONSHIP_DECLARATION = "DUPLICATE_RELATIONSHIP_DECLARATION"
IDENTITY_REGISTRY_MISSING = "IDENTITY_REGISTRY_MISSING"
AMBIGUOUS_IDENTITY_REGISTRY = "AMBIGUOUS_IDENTITY_REGISTRY"
IDENTITY_KEY_MISMATCH = "IDENTITY_KEY_MISMATCH"
REFERENCE_SOURCE_OBJECT_MISMATCH = "REFERENCE_SOURCE_OBJECT_MISMATCH"
CHILD_IDENTITY_HELD = "CHILD_IDENTITY_HELD"
CHILD_ROW_MISSING = "CHILD_ROW_MISSING"
DUPLICATE_RELATION = "DUPLICATE_RELATION"
DUPLICATE_RELATION_CONFLICT = "DUPLICATE_RELATION_CONFLICT"


def _entity_leaf(name: str) -> str:
    return str(name).split(".")[-1]


def _resolve_object(
    objects: list[dict[str, Any]],
    reference: str | None,
    *,
    ref_schema: str | None = None,
) -> dict[str, Any] | None:
    if not reference:
        return None
    wanted = str(reference)
    matches: list[dict[str, Any]] = []
    for obj in objects:
        name = str(obj.get("name") or "")
        table = str(obj.get("table") or "")
        leaf = _entity_leaf(name)
        full = f"{ref_schema}.{wanted}" if ref_schema and "." not in wanted else None
        if name == wanted or table == wanted or leaf == wanted or (full and name == full):
            matches.append(obj)
    if len(matches) == 1:
        return matches[0]
    return None


def _column_info(obj: dict[str, Any], column: str) -> dict[str, Any] | None:
    for item in obj.get("columns") or []:
        if str(item.get("name")) == column:
            return item
    return None


def _registry_matches(registry: dict[str, Any], obj: dict[str, Any]) -> bool:
    target = str(registry.get("target_entity") or "")
    name = str(obj.get("name") or "")
    table = str(obj.get("table") or "")
    return target in {name, table, _entity_leaf(name)}


def _pick_single_registry(
    registries: list[dict[str, Any]],
    obj: dict[str, Any],
    *,
    role: str,
    child_entity: str,
    edge: dict[str, Any],
    exceptions: list[dict[str, Any]],
) -> dict[str, Any] | None:
    matches = [item for item in registries if _registry_matches(item, obj)]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        exceptions.append(
            _exception(
                IDENTITY_REGISTRY_MISSING,
                entity=child_entity,
                parent_entity=str(obj.get("name")),
                detail={
                    "role": role,
                    "edge_id": edge["edge_id"],
                    "constraint_name": edge["constraint_name"],
                    "missing_entity": str(obj.get("name")),
                },
                source_object=edge["child_object"] if role == "child" else None,
            )
        )
    else:
        exceptions.append(
            _exception(
                AMBIGUOUS_IDENTITY_REGISTRY,
                entity=child_entity,
                parent_entity=str(obj.get("name")),
                detail={
                    "role": role,
                    "edge_id": edge["edge_id"],
                    "registry_ids": sorted(str(item["id"]) for item in matches),
                },
            )
        )
    return None


def _exception(
    exception_type: str,
    *,
    entity: str | None,
    parent_entity: str | None = None,
    source_object: str | None = None,
    source_row_index: int | None = None,
    reference_key_sha256: str | None = None,
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = {
        "exception_type": exception_type,
        "blocking": True,
        "entity": entity,
        "parent_entity": parent_entity,
        "source_object": source_object,
        "source_row_index": source_row_index,
        "reference_key_sha256": reference_key_sha256,
        "detail": detail or {},
    }
    payload["exception_id"] = sha256_json(
        {
            "exception_type": exception_type,
            "entity": entity,
            "parent_entity": parent_entity,
            "source_object": source_object,
            "source_row_index": source_row_index,
            "reference_key_sha256": reference_key_sha256,
            "detail": payload["detail"],
        }
    )
    return payload


def _strongly_connected_components(
    nodes: list[str], adjacency: dict[str, set[str]]
) -> list[list[str]]:
    index_counter = [0]
    indices: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    components: list[list[str]] = []

    def strongconnect(node: str) -> None:
        indices[node] = index_counter[0]
        low[node] = index_counter[0]
        index_counter[0] += 1
        stack.append(node)
        on_stack.add(node)
        for neighbor in sorted(adjacency.get(node, set())):
            if neighbor not in indices:
                strongconnect(neighbor)
                low[node] = min(low[node], low[neighbor])
            elif neighbor in on_stack:
                low[node] = min(low[node], indices[neighbor])
        if low[node] == indices[node]:
            component: list[str] = []
            while True:
                item = stack.pop()
                on_stack.discard(item)
                component.append(item)
                if item == node:
                    break
            components.append(sorted(component))

    for node in sorted(nodes):
        if node not in indices:
            strongconnect(node)
    return sorted(components)


def _topological_order(
    nodes: list[str],
    edges: list[dict[str, Any]],
) -> tuple[list[str], list[str]]:
    """Kahn with deterministic alphabetical ordering. Returns (order, remaining)."""
    node_set = sorted(set(nodes))
    indegree: dict[str, int] = {node: 0 for node in node_set}
    children: dict[str, set[str]] = {node: set() for node in node_set}
    for edge in edges:
        parent = edge["parent_entity"]
        child = edge["child_entity"]
        if parent not in indegree or child not in indegree:
            continue
        if child not in children[parent]:
            children[parent].add(child)
            indegree[child] += 1
    ready = sorted(node for node, degree in indegree.items() if degree == 0)
    order: list[str] = []
    while ready:
        node = ready.pop(0)
        order.append(node)
        for child in sorted(children[node]):
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
                ready.sort()
    remaining = sorted(node for node in node_set if node not in order)
    return order, remaining


def build_relationship_plan_artifact(
    *,
    tenant_id: str,
    project_id: str,
    mapping_version_id: str,
    mapping_artifact_sha256: str,
    source_schema_snapshot_id: str,
    target_schema_snapshot_id: str,
    target_schema_hash: str,
    mapping_artifact: dict[str, Any],
    target_schema: dict[str, Any],
    registries: list[dict[str, Any]],
    rows_by_registry: dict[str, dict[int, dict[str, Any]]],
    cycle_strategy: str,
) -> dict[str, Any]:
    target_objects = list(target_schema.get("objects") or [])
    entities = sorted(str(obj.get("name") or "") for obj in target_objects)
    exceptions: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    seen_declarations: set[tuple[Any, ...]] = set()

    # ---------------------------------------------------- declared relationships
    for obj in sorted(target_objects, key=lambda item: str(item.get("name") or "")):
        child_entity = str(obj.get("name") or "")
        if obj.get("constraint_status") != "DECLARED":
            # File schemas keep UNKNOWN constraints. Never infer a relationship.
            continue
        foreign_keys = obj.get("foreign_keys") or []
        for position, fk in enumerate(foreign_keys):
            if not isinstance(fk, dict):
                exceptions.append(
                    _exception(
                        UNRESOLVED_RELATIONSHIP_DECLARATION,
                        entity=child_entity,
                        source_object=child_entity,
                        detail={"reason": "FOREIGN_KEY_NOT_OBJECT", "position": position},
                    )
                )
                continue
            constraint_name = str(fk.get("name") or "").strip()
            columns = [str(item) for item in fk.get("columns") or []]
            ref_columns = [str(item) for item in fk.get("ref_columns") or []]
            ref_table = str(fk.get("ref_table") or "").strip()
            ref_schema = (
                str(fk.get("ref_schema")).strip() if fk.get("ref_schema") else None
            )
            declaration_errors: list[str] = []
            if not constraint_name:
                declaration_errors.append("CONSTRAINT_NAME_MISSING")
            if not ref_table:
                declaration_errors.append("REFERENCED_OBJECT_MISSING")
            if not columns or not ref_columns or len(columns) != len(ref_columns):
                declaration_errors.append("COLUMN_LIST_INVALID")
            if len(set(columns)) != len(columns):
                declaration_errors.append("CHILD_COLUMN_DUPLICATE")
            for column in columns:
                if _column_info(obj, column) is None:
                    declaration_errors.append(f"CHILD_COLUMN_UNKNOWN:{column}")
            parent_obj = _resolve_object(target_objects, ref_table, ref_schema=ref_schema)
            if parent_obj is None:
                exceptions.append(
                    _exception(
                        UNRESOLVED_RELATIONSHIP_TARGET,
                        entity=child_entity,
                        parent_entity=ref_table or None,
                        source_object=child_entity,
                        detail={
                            "constraint_name": constraint_name,
                            "referenced_table": ref_table or None,
                            "referenced_schema": ref_schema,
                        },
                    )
                )
                continue
            for column in ref_columns:
                if _column_info(parent_obj, column) is None:
                    declaration_errors.append(f"PARENT_COLUMN_UNKNOWN:{column}")
            if declaration_errors:
                exceptions.append(
                    _exception(
                        UNRESOLVED_RELATIONSHIP_DECLARATION,
                        entity=child_entity,
                        parent_entity=str(parent_obj.get("name")),
                        source_object=child_entity,
                        detail={
                            "constraint_name": constraint_name,
                            "errors": sorted(declaration_errors),
                        },
                    )
                )
                continue
            parent_entity = str(parent_obj.get("name"))
            declaration_key = (
                child_entity,
                tuple(columns),
                parent_entity,
                tuple(ref_columns),
            )
            if declaration_key in seen_declarations:
                exceptions.append(
                    _exception(
                        DUPLICATE_RELATIONSHIP_DECLARATION,
                        entity=child_entity,
                        parent_entity=parent_entity,
                        source_object=child_entity,
                        detail={
                            "constraint_name": constraint_name,
                            "child_columns": columns,
                            "parent_columns": ref_columns,
                        },
                    )
                )
                continue
            seen_declarations.add(declaration_key)
            edges.append(
                {
                    "edge_id": sha256_json(
                        {
                            "child_entity": child_entity,
                            "child_columns": columns,
                            "parent_entity": parent_entity,
                            "parent_columns": ref_columns,
                            "constraint_name": constraint_name,
                        }
                    )[:32],
                    "constraint_name": constraint_name,
                    "child_entity": child_entity,
                    "child_table": str(obj.get("table") or _entity_leaf(child_entity)),
                    "child_columns": columns,
                    "parent_entity": parent_entity,
                    "parent_table": str(parent_obj.get("table") or _entity_leaf(parent_entity)),
                    "parent_columns": ref_columns,
                    "status": "DECLARED",
                    "deferred": False,
                    "provenance": {
                        "evidence_source": "TARGET_SCHEMA_DECLARED_FK",
                        "target_schema_snapshot_id": target_schema_snapshot_id,
                        "target_schema_hash": target_schema_hash,
                        "child_object": child_entity,
                        "constraint_name": constraint_name,
                        "declared_columns": columns,
                        "declared_ref_table": ref_table,
                        "declared_ref_columns": ref_columns,
                    },
                }
            )
    edges.sort(key=lambda item: (item["child_entity"], item["constraint_name"], item["child_columns"]))

    # --------------------------------------------------------- cycle handling
    adjacency: dict[str, set[str]] = {entity: set() for entity in entities}
    for edge in edges:
        if edge["parent_entity"] in adjacency and edge["child_entity"] in adjacency:
            adjacency[edge["parent_entity"]].add(edge["child_entity"])
    components = _strongly_connected_components(entities, adjacency)
    cycle_edges: list[dict[str, Any]] = []
    for component in components:
        component_set = set(component)
        for edge in edges:
            parent = edge["parent_entity"]
            child = edge["child_entity"]
            in_component = parent in component_set and child in component_set
            if in_component and (
                len(component) > 1 or (parent == child and parent in component_set)
            ):
                if edge not in cycle_edges:
                    cycle_edges.append(edge)
    deferred_cycles: list[dict[str, Any]] = []
    blocked_cycles: list[dict[str, Any]] = []
    if cycle_edges:
        cycle_entities = sorted(
            {
                entity
                for edge in cycle_edges
                for entity in (edge["parent_entity"], edge["child_entity"])
            }
        )
        strategy_valid = cycle_strategy == "DEFER_NULLABLE_SELF_REFERENCE"
        reasons: list[str] = []
        evidence_edges: list[dict[str, Any]] = []
        if strategy_valid:
            for edge in cycle_edges:
                if edge["parent_entity"] != edge["child_entity"]:
                    strategy_valid = False
                    reasons.append("MULTI_ENTITY_CYCLE")
                    continue
                child_obj = next(
                    (item for item in target_objects if str(item.get("name")) == edge["child_entity"]),
                    None,
                )
                nullable_columns: dict[str, bool | None] = {}
                for column in edge["child_columns"]:
                    info = _column_info(child_obj, column) if child_obj else None
                    nullable = info.get("nullable") if info else None
                    nullable_columns[column] = nullable
                    if nullable is not True:
                        strategy_valid = False
                        reasons.append("SELF_REFERENCE_COLUMN_NOT_NULLABLE")
                evidence_edges.append(
                    {
                        "edge_id": edge["edge_id"],
                        "entity": edge["child_entity"],
                        "constraint_name": edge["constraint_name"],
                        "columns": edge["child_columns"],
                        "nullable_columns": nullable_columns,
                        "provenance": edge["provenance"],
                    }
                )
        if strategy_valid:
            for edge in cycle_edges:
                edge["status"] = "DEFERRED_VALIDATED_STRATEGY"
                edge["deferred"] = True
            for edge_evidence in evidence_edges:
                deferred_cycles.append(
                    {
                        "entity": edge_evidence["entity"],
                        "edge_id": edge_evidence["edge_id"],
                        "constraint_name": edge_evidence["constraint_name"],
                        "columns": edge_evidence["columns"],
                        "strategy": cycle_strategy,
                        "evidence": {
                            "nullable_columns": edge_evidence["nullable_columns"],
                            "provenance": edge_evidence["provenance"],
                            "validated": True,
                            "note": (
                                "Self-reference deferred by an explicitly requested "
                                "strategy only because the declared target column is nullable."
                            ),
                        },
                    }
                )
        else:
            detail = {
                "cycle_entities": cycle_entities,
                "cycle_edges": [
                    {
                        "edge_id": edge["edge_id"],
                        "parent_entity": edge["parent_entity"],
                        "child_entity": edge["child_entity"],
                        "child_columns": edge["child_columns"],
                        "constraint_name": edge["constraint_name"],
                        "provenance": edge["provenance"],
                    }
                    for edge in cycle_edges
                ],
                "strategy": cycle_strategy,
                "reasons": sorted(set(reasons)) if reasons else ["CYCLE_DECLARED_WITHOUT_APPROVED_STRATEGY"],
            }
            for edge in cycle_edges:
                edge["status"] = "BLOCKED_CYCLE"
            blocked_cycles.append(
                {
                    "entities": cycle_entities,
                    "edges": detail["cycle_edges"],
                    "reasons": detail["reasons"],
                    "strategy": cycle_strategy,
                }
            )
            for entity in cycle_entities:
                exceptions.append(
                    _exception(
                        CYCLE_UNSUPPORTED,
                        entity=entity,
                        parent_entity=entity,
                        detail=detail,
                    )
                )

    ordering_edges = [
        edge
        for edge in edges
        if edge["status"] == "DECLARED"
    ]
    ordered_entities, remaining = _topological_order(entities, ordering_edges)

    # ---------------------------------------------------- row reference resolve
    fields_by_target: dict[str, dict[str, Any]] = {}
    for field in mapping_artifact.get("fields") or []:
        target_field = str(field.get("target_field") or "")
        if target_field:
            fields_by_target[target_field] = field

    def _mapping_field(obj: dict[str, Any], column: str) -> dict[str, Any] | None:
        name = str(obj.get("name") or "")
        table = str(obj.get("table") or "")
        leaf = _entity_leaf(name)
        for candidate in (f"{name}.{column}", f"{table}.{column}", f"{leaf}.{column}"):
            if candidate in fields_by_target:
                return fields_by_target[candidate]
        return None

    relations: list[dict[str, Any]] = []
    relation_keys: dict[tuple[str, str], dict[str, Any]] = {}
    optional_null_count = 0
    objects_by_name = {str(obj.get("name") or ""): obj for obj in target_objects}

    for edge in edges:
        if edge["status"] not in ("DECLARED", "DEFERRED_VALIDATED_STRATEGY"):
            continue
        child_entity = edge["child_entity"]
        parent_entity = edge["parent_entity"]
        child_obj = objects_by_name.get(child_entity)
        parent_obj = objects_by_name.get(parent_entity)
        if child_obj is None or parent_obj is None:
            continue
        child_fields: list[dict[str, Any]] = []
        binding_error = False
        skip_resolution = False
        deferred_edge = edge["status"] == "DEFERRED_VALIDATED_STRATEGY"
        for column in edge["child_columns"]:
            field = _mapping_field(child_obj, column)
            disposition = field.get("disposition") if isinstance(field, dict) else None
            if field is None or not (isinstance(field, dict) and field.get("source_field")):
                if deferred_edge:
                    skip_resolution = True
                    break
                binding_error = True
                exceptions.append(
                    _exception(
                        UNRESOLVED_RELATIONSHIP,
                        entity=child_entity,
                        parent_entity=parent_entity,
                        source_object=child_entity,
                        detail={
                            "edge_id": edge["edge_id"],
                            "constraint_name": edge["constraint_name"],
                            "target_column": column,
                            "disposition": disposition,
                            "reason": "NO_SOURCE_MAPPING_BINDING",
                        },
                    )
                )
                break
            if disposition not in COVERED_SOURCE_DISPOSITIONS:
                if deferred_edge:
                    skip_resolution = True
                    break
                binding_error = True
                exceptions.append(
                    _exception(
                        UNSUPPORTED_RELATIONSHIP_SEMANTIC,
                        entity=child_entity,
                        parent_entity=parent_entity,
                        source_object=child_entity,
                        detail={
                            "edge_id": edge["edge_id"],
                            "constraint_name": edge["constraint_name"],
                            "target_column": column,
                            "disposition": disposition,
                            "reason": "RELATIONSHIP_SEMANTIC_NOT_EVALUATED_BY_P06",
                            "supported_dispositions": list(COVERED_SOURCE_DISPOSITIONS),
                        },
                    )
                )
                break
            child_fields.append(field)
        if skip_resolution:
            continue
        if binding_error:
            continue

        parent_registry = _pick_single_registry(
            registries,
            parent_obj,
            role="parent",
            child_entity=child_entity,
            edge=edge,
            exceptions=exceptions,
        )
        child_registry = _pick_single_registry(
            registries,
            child_obj,
            role="child",
            child_entity=child_entity,
            edge=edge,
            exceptions=exceptions,
        )
        if parent_registry is None or child_registry is None:
            continue

        key_parts_by_target = {
            str(part.get("target_column")): part
            for part in parent_registry.get("key_definition") or []
        }
        ordered_key_definitions: list[dict[str, str]] = []
        key_mismatch = False
        for parent_column in edge["parent_columns"]:
            definition_part = key_parts_by_target.get(parent_column)
            if definition_part is None or definition_part.get("type") not in KEY_TYPES:
                key_mismatch = True
                exceptions.append(
                    _exception(
                        IDENTITY_KEY_MISMATCH,
                        entity=child_entity,
                        parent_entity=parent_entity,
                        source_object=child_entity,
                        detail={
                            "edge_id": edge["edge_id"],
                            "constraint_name": edge["constraint_name"],
                            "parent_column": parent_column,
                            "parent_registry_id": str(parent_registry["id"]),
                            "reason": "PARENT_KEY_PART_NOT_IN_REGISTRY",
                        },
                    )
                )
                break
            ordered_key_definitions.append(definition_part)
        if key_mismatch:
            continue

        mapping_source_objects = {
            str(field["source_field"]).rsplit(".", 1)[0]
            for field in child_fields
        }
        if mapping_source_objects != {str(child_registry.get("source_object"))}:
            exceptions.append(
                _exception(
                    REFERENCE_SOURCE_OBJECT_MISMATCH,
                    entity=child_entity,
                    parent_entity=parent_entity,
                    source_object=str(child_registry.get("source_object")),
                    detail={
                        "edge_id": edge["edge_id"],
                        "constraint_name": edge["constraint_name"],
                        "mapping_source_objects": sorted(mapping_source_objects),
                        "registry_source_object": str(child_registry.get("source_object")),
                    },
                )
            )
            continue

        parent_index: dict[tuple[str, ...], str] = {}
        parent_ambiguous: set[tuple[str, ...]] = set()
        for entry in parent_registry.get("entries") or []:
            if entry.get("status") != "RESOLVED" or not entry.get("target_identity_key"):
                continue
            parts_by_column = {
                str(part.get("column")): part.get("value")
                for part in entry.get("target_key_parts") or []
            }
            if not all(column in parts_by_column for column in edge["parent_columns"]):
                continue
            tuple_key = tuple(str(parts_by_column[column]) for column in edge["parent_columns"])
            identity = str(entry["target_identity_key"])
            existing = parent_index.get(tuple_key)
            if existing is not None and existing != identity:
                parent_ambiguous.add(tuple_key)
            parent_index[tuple_key] = identity
        for tuple_key in parent_ambiguous:
            parent_index.pop(tuple_key, None)

        child_entries = sorted(
            child_registry.get("entries") or [],
            key=lambda item: int(item.get("source_row_index") or 0),
        )
        rows = rows_by_registry.get(str(child_registry["id"]), {})
        for entry in child_entries:
            row_index = int(entry.get("source_row_index") or 0)
            if entry.get("status") != "RESOLVED" or not entry.get("target_identity_key"):
                exceptions.append(
                    _exception(
                        CHILD_IDENTITY_HELD,
                        entity=child_entity,
                        parent_entity=parent_entity,
                        source_object=str(child_registry.get("source_object")),
                        source_row_index=row_index,
                        reference_key_sha256=entry.get("source_key_sha256"),
                        detail={
                            "edge_id": edge["edge_id"],
                            "constraint_name": edge["constraint_name"],
                            "child_exception_type": entry.get("exception_type"),
                        },
                    )
                )
                continue
            row = rows.get(row_index)
            if row is None:
                exceptions.append(
                    _exception(
                        CHILD_ROW_MISSING,
                        entity=child_entity,
                        parent_entity=parent_entity,
                        source_object=str(child_registry.get("source_object")),
                        source_row_index=row_index,
                        detail={"edge_id": edge["edge_id"], "constraint_name": edge["constraint_name"]},
                    )
                )
                continue
            reference_parts: list[dict[str, str]] = []
            source_columns: list[str] = []
            component_results: list[tuple[int, str, str, str, str | None, str | None]] = []
            for position, child_column in enumerate(edge["child_columns"]):
                field = child_fields[position]
                source_field = str(field["source_field"])
                source_column = source_field.rsplit(".", 1)[-1]
                source_columns.append(source_column)
                parent_column = edge["parent_columns"][position]
                key_type = ordered_key_definitions[position]["type"]
                canonical, error = canonicalize_value(row.get(source_column), key_type)
                component_results.append(
                    (position, source_column, parent_column, key_type, canonical, error)
                )
            missing_components = [
                item for item in component_results if item[5] == "MISSING_KEY_PART"
            ]
            invalid_components = [
                item for item in component_results if item[5] not in (None, "MISSING_KEY_PART")
            ]
            if invalid_components:
                failed = invalid_components[0]
                exceptions.append(
                    _exception(
                        INVALID_REFERENCE_KEY,
                        entity=child_entity,
                        parent_entity=parent_entity,
                        source_object=str(child_registry.get("source_object")),
                        source_row_index=row_index,
                        reference_key_sha256=None,
                        detail={
                            "edge_id": edge["edge_id"],
                            "constraint_name": edge["constraint_name"],
                            "failed_source_column": failed[1],
                            "reason": failed[5],
                            "child_identity_key": entry["target_identity_key"],
                            "child_columns": edge["child_columns"],
                            "parent_columns": edge["parent_columns"],
                            "missing_components": [item[1] for item in missing_components],
                            "invalid_components": [item[1] for item in invalid_components],
                        },
                    )
                )
                continue
            if missing_components:
                all_components_missing = len(missing_components) == len(component_results)
                all_target_columns_nullable = all(
                    bool((_column_info(child_obj, column) or {}).get("nullable") is True)
                    for column in edge["child_columns"]
                )
                if all_components_missing and all_target_columns_nullable:
                    optional_null_count += 1
                    relations.append(
                        {
                            "edge_id": edge["edge_id"],
                            "constraint_name": edge["constraint_name"],
                            "child_entity": child_entity,
                            "child_row_index": row_index,
                            "child_identity_key": entry["target_identity_key"],
                            "parent_entity": parent_entity,
                            "parent_identity_key": None,
                            "child_columns": edge["child_columns"],
                            "parent_columns": edge["parent_columns"],
                            "reference_key_parts": [],
                            "reference_key_sha256": None,
                            "status": "OPTIONAL_NULL",
                            "provenance": edge["provenance"],
                        }
                    )
                    continue
                exceptions.append(
                    _exception(
                        ORPHAN_REFERENCE,
                        entity=child_entity,
                        parent_entity=parent_entity,
                        source_object=str(child_registry.get("source_object")),
                        source_row_index=row_index,
                        reference_key_sha256=None,
                        detail={
                            "edge_id": edge["edge_id"],
                            "constraint_name": edge["constraint_name"],
                            "failed_source_column": missing_components[0][1],
                            "reason": (
                                "PARTIAL_REFERENCE_COMPONENTS"
                                if not all_components_missing
                                else "MISSING_MANDATORY_REFERENCE_COMPONENT"
                            ),
                            "child_identity_key": entry["target_identity_key"],
                            "child_columns": edge["child_columns"],
                            "parent_columns": edge["parent_columns"],
                            "missing_components": [item[1] for item in missing_components],
                        },
                    )
                )
                continue
            reference_parts = [
                {
                    "column": item[2],
                    "type": item[3],
                    "value": str(item[4]),
                }
                for item in component_results
            ]
            reference_sha = sha256_json(reference_parts)
            tuple_key = tuple(part["value"] for part in reference_parts)
            if tuple_key in parent_ambiguous:
                exceptions.append(
                    _exception(
                        ORPHAN_REFERENCE,
                        entity=child_entity,
                        parent_entity=parent_entity,
                        source_object=str(child_registry.get("source_object")),
                        source_row_index=row_index,
                        reference_key_sha256=reference_sha,
                        detail={
                            "edge_id": edge["edge_id"],
                            "constraint_name": edge["constraint_name"],
                            "reference_key_parts": reference_parts,
                            "reason": "PARENT_IDENTITY_AMBIGUOUS",
                        },
                    )
                )
                continue
            parent_identity = parent_index.get(tuple_key)
            if parent_identity is None:
                exceptions.append(
                    _exception(
                        ORPHAN_REFERENCE,
                        entity=child_entity,
                        parent_entity=parent_entity,
                        source_object=str(child_registry.get("source_object")),
                        source_row_index=row_index,
                        reference_key_sha256=reference_sha,
                        detail={
                            "edge_id": edge["edge_id"],
                            "constraint_name": edge["constraint_name"],
                            "reference_key_parts": reference_parts,
                            "child_identity_key": entry["target_identity_key"],
                            "source_columns": source_columns,
                            "reason": "NO_PARENT_IDENTITY",
                        },
                    )
                )
                continue
            relation_key = (edge["edge_id"], str(entry["target_identity_key"]))
            previous = relation_keys.get(relation_key)
            if previous is not None:
                same_parent = previous["parent_identity_key"] == parent_identity
                exceptions.append(
                    _exception(
                        DUPLICATE_RELATION if same_parent else DUPLICATE_RELATION_CONFLICT,
                        entity=child_entity,
                        parent_entity=parent_entity,
                        source_object=str(child_registry.get("source_object")),
                        source_row_index=row_index,
                        reference_key_sha256=reference_sha,
                        detail={
                            "edge_id": edge["edge_id"],
                            "constraint_name": edge["constraint_name"],
                            "child_identity_key": entry["target_identity_key"],
                            "first_child_row_index": previous["child_row_index"],
                            "same_parent": same_parent,
                        },
                    )
                )
                continue
            relation = {
                "edge_id": edge["edge_id"],
                "constraint_name": edge["constraint_name"],
                "child_entity": child_entity,
                "child_row_index": row_index,
                "child_identity_key": entry["target_identity_key"],
                "parent_entity": parent_entity,
                "parent_identity_key": parent_identity,
                "child_columns": edge["child_columns"],
                "parent_columns": edge["parent_columns"],
                "child_source_object": str(child_registry.get("source_object")),
                "child_source_columns": source_columns,
                "reference_key_parts": reference_parts,
                "reference_key_sha256": reference_sha,
                "status": "RESOLVED",
                "provenance": edge["provenance"],
            }
            relation_keys[relation_key] = relation
            relations.append(relation)

    relations.sort(key=lambda item: (item["edge_id"], item["child_row_index"]))
    exceptions.sort(
        key=lambda item: (
            item["exception_type"],
            str(item.get("entity") or ""),
            int(item.get("source_row_index") or -1),
            item["exception_id"],
        )
    )
    blocking_cycle = bool(blocked_cycles)
    if blocking_cycle:
        status = "BLOCKED_CYCLE"
    elif exceptions:
        status = "BLOCKED_UNRESOLVED"
    else:
        status = "ORDERED_PLAN_READY"

    registry_bindings = sorted(
        (
            {
                "id": str(registry["id"]),
                "target_entity": str(registry.get("target_entity") or ""),
                "source_object": str(registry.get("source_object") or ""),
                "source_snapshot_id": str(registry.get("source_snapshot_id") or ""),
                "source_connection_id": str(registry.get("source_connection_id") or ""),
                "artifact_sha256": str(registry.get("artifact_sha256") or ""),
                "key_definition": list(registry.get("key_definition") or []),
            }
            for registry in registries
        ),
        key=lambda item: item["id"],
    )
    exception_counts: dict[str, int] = {}
    for item in exceptions:
        exception_counts[item["exception_type"]] = (
            exception_counts.get(item["exception_type"], 0) + 1
        )
    summary = {
        "entity_count": len(entities),
        "edge_count": len(edges),
        "ordered_entity_count": len(ordered_entities),
        "remaining_unordered_count": len(remaining),
        "relation_resolved_count": sum(1 for item in relations if item["status"] == "RESOLVED"),
        "optional_null_relation_count": optional_null_count,
        "deferred_cycle_count": len(deferred_cycles),
        "blocked_cycle_count": len(blocked_cycles),
        "exception_count": len(exceptions),
        "exception_counts": dict(sorted(exception_counts.items())),
        "orphan_count": exception_counts.get(ORPHAN_REFERENCE, 0),
    }
    return {
        "planner_version": PLANNER_VERSION,
        "tenant_id": tenant_id,
        "project_id": project_id,
        "mapping_version_id": mapping_version_id,
        "mapping_artifact_sha256": mapping_artifact_sha256,
        "source_schema_snapshot_id": source_schema_snapshot_id,
        "target_schema_snapshot_id": target_schema_snapshot_id,
        "target_schema_hash": target_schema_hash,
        "cycle_strategy": cycle_strategy,
        "status": status,
        "ordered_entities": ordered_entities,
        "unordered_entities": remaining,
        "edges": edges,
        "deferred_cycles": deferred_cycles,
        "blocked_cycles": blocked_cycles,
        "relations": relations,
        "exceptions": exceptions,
        "registry_bindings": registry_bindings,
        "summary": summary,
        "no_guessed_foreign_keys": True,
        "no_automatic_merge": True,
        "note": (
            "Deterministic relationship plan from declared target foreign keys only. "
            "Orphans are rejected explicitly, cycles block unless an explicitly "
            "validated target strategy applies, and no destination write occurs."
        ),
    }
