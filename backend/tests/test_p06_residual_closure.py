from __future__ import annotations

from app.identity.dependencies import build_relationship_plan_artifact
from app.identity.keys import build_identity_registry_artifact


def test_rf_p06_03_deferred_unsupported_binding_records_exception():
    target_schema = {
        "objects": [
            {
                "name": "organizations",
                "schema": "public",
                "table": "organizations",
                "columns": [
                    {"name": "id", "type": "text", "nullable": False, "primary_key": True},
                    {"name": "parent_id", "type": "text", "nullable": True, "primary_key": False},
                ],
                "primary_key": ["id"],
                "unique_keys": [],
                "foreign_keys": [
                    {
                        "name": "organizations_parent_fk",
                        "columns": ["parent_id"],
                        "ref_schema": None,
                        "ref_table": "organizations",
                        "ref_columns": ["id"],
                    }
                ],
                "check_constraints": [],
                "constraint_status": "DECLARED",
            }
        ]
    }
    artifact = build_relationship_plan_artifact(
        tenant_id="t",
        project_id="p",
        mapping_version_id="mv",
        mapping_artifact_sha256="h",
        source_schema_snapshot_id="ss",
        target_schema_snapshot_id="ts",
        target_schema_hash="th",
        mapping_artifact={
            "fields": [
                {
                    "target_field": "organizations.parent_id",
                    "disposition": "TRANSFORM",
                    "source_field": "crm_source_accounts.account_id",
                    "transform": "trim",
                }
            ]
        },
        target_schema=target_schema,
        registries=[],
        rows_by_registry={},
        cycle_strategy="DEFER_NULLABLE_SELF_REFERENCE",
    )
    assert artifact["status"] != "ORDERED_PLAN_READY"
    assert any(
        item["exception_type"] == "UNSUPPORTED_RELATIONSHIP_SEMANTIC"
        for item in artifact["exceptions"]
    )


def test_rf_p06_03_deferred_invalid_parent_identity_is_held():
    target_schema = {
        "objects": [
            {
                "name": "organizations",
                "schema": "public",
                "table": "organizations",
                "columns": [
                    {"name": "id", "type": "text", "nullable": False, "primary_key": True},
                    {"name": "parent_id", "type": "text", "nullable": True, "primary_key": False},
                ],
                "primary_key": ["id"],
                "unique_keys": [],
                "foreign_keys": [
                    {
                        "name": "organizations_parent_fk",
                        "columns": ["parent_id"],
                        "ref_schema": None,
                        "ref_table": "organizations",
                        "ref_columns": ["id"],
                    }
                ],
                "check_constraints": [],
                "constraint_status": "DECLARED",
            }
        ]
    }
    registry_artifact = build_identity_registry_artifact(
        tenant_id="t",
        project_id="p",
        source_connection_id="c",
        source_snapshot_id="s",
        source_object="crm_source_accounts",
        target_entity="organizations",
        key_definition=[{"source_column": "account_id", "target_column": "id", "type": "text"}],
        alternate_keys=[],
        rows=[
            (1, {"account_id": "A01", "parent_account_id": "A01"}),
            (2, {"account_id": "A02", "parent_account_id": "A99"}),
        ],
    )
    registry = {
        "id": "reg-org",
        "target_entity": "organizations",
        "source_object": "crm_source_accounts",
        "source_connection_id": "c",
        "source_snapshot_id": "s",
        "source_schema_snapshot_id": "ss",
        "target_schema_snapshot_id": "ts",
        "artifact_sha256": "h",
        "key_definition": registry_artifact["key_definition"],
        "entries": registry_artifact["entries"],
    }
    rows = {
        1: {"account_id": "A01", "parent_account_id": "A01"},
        2: {"account_id": "A02", "parent_account_id": "A99"},
    }
    artifact = build_relationship_plan_artifact(
        tenant_id="t",
        project_id="p",
        mapping_version_id="mv",
        mapping_artifact_sha256="h",
        source_schema_snapshot_id="ss",
        target_schema_snapshot_id="ts",
        target_schema_hash="th",
        mapping_artifact={
            "fields": [
                {
                    "target_field": "organizations.parent_id",
                    "disposition": "AUTO_DIRECT",
                    "source_field": "crm_source_accounts.parent_account_id",
                }
            ]
        },
        target_schema=target_schema,
        registries=[registry],
        rows_by_registry={"reg-org": rows},
        cycle_strategy="DEFER_NULLABLE_SELF_REFERENCE",
    )
    assert artifact["status"] != "ORDERED_PLAN_READY"
    assert any(
        item["exception_type"] == "ORPHAN_REFERENCE"
        for item in artifact["exceptions"]
    )
    assert any(
        item.get("detail", {}).get("reason") == "NO_PARENT_IDENTITY"
        for item in artifact["exceptions"]
        if item["exception_type"] == "ORPHAN_REFERENCE"
    )


def test_rf_p06_02_composite_mixed_nullability_missing_mandatory_component_is_held():
    target_schema = {
        "objects": [
            {
                "name": "parents",
                "schema": "public",
                "table": "parents",
                "columns": [
                    {"name": "id1", "type": "text", "nullable": False, "primary_key": True},
                    {"name": "id2", "type": "text", "nullable": False, "primary_key": True},
                ],
                "primary_key": ["id1", "id2"],
                "unique_keys": [],
                "foreign_keys": [],
                "check_constraints": [],
                "constraint_status": "DECLARED",
            },
            {
                "name": "children",
                "schema": "public",
                "table": "children",
                "columns": [
                    {"name": "id", "type": "text", "nullable": False, "primary_key": True},
                    {"name": "ref1", "type": "text", "nullable": False, "primary_key": False},
                    {"name": "ref2", "type": "text", "nullable": True, "primary_key": False},
                ],
                "primary_key": ["id"],
                "unique_keys": [],
                "foreign_keys": [
                    {
                        "name": "children_parent_fk",
                        "columns": ["ref1", "ref2"],
                        "ref_schema": None,
                        "ref_table": "parents",
                        "ref_columns": ["id1", "id2"],
                    }
                ],
                "check_constraints": [],
                "constraint_status": "DECLARED",
            },
        ]
    }

    parent_registry_artifact = build_identity_registry_artifact(
        tenant_id="t",
        project_id="p",
        source_connection_id="c",
        source_snapshot_id="sp",
        source_object="source_parents",
        target_entity="parents",
        key_definition=[
            {"source_column": "key1", "target_column": "id1", "type": "text"},
            {"source_column": "key2", "target_column": "id2", "type": "text"},
        ],
        alternate_keys=[],
        rows=[(1, {"key1": "P1", "key2": "P2"})],
    )
    parent_registry = {
        "id": "reg-parent",
        "target_entity": "parents",
        "source_object": "source_parents",
        "source_connection_id": "c",
        "source_snapshot_id": "sp",
        "source_schema_snapshot_id": "ss",
        "target_schema_snapshot_id": "ts",
        "artifact_sha256": "h",
        "key_definition": parent_registry_artifact["key_definition"],
        "entries": parent_registry_artifact["entries"],
    }

    child_registry_artifact = build_identity_registry_artifact(
        tenant_id="t",
        project_id="p",
        source_connection_id="c",
        source_snapshot_id="sc",
        source_object="source_children",
        target_entity="children",
        key_definition=[{"source_column": "child_id", "target_column": "id", "type": "text"}],
        alternate_keys=[],
        rows=[(1, {"child_id": "C1"})],
    )
    child_registry = {
        "id": "reg-child",
        "target_entity": "children",
        "source_object": "source_children",
        "source_connection_id": "c",
        "source_snapshot_id": "sc",
        "source_schema_snapshot_id": "ss",
        "target_schema_snapshot_id": "ts",
        "artifact_sha256": "h",
        "key_definition": child_registry_artifact["key_definition"],
        "entries": child_registry_artifact["entries"],
    }

    artifact = build_relationship_plan_artifact(
        tenant_id="t",
        project_id="p",
        mapping_version_id="mv",
        mapping_artifact_sha256="h",
        source_schema_snapshot_id="ss",
        target_schema_snapshot_id="ts",
        target_schema_hash="th",
        mapping_artifact={
            "fields": [
                {
                    "target_field": "children.ref1",
                    "disposition": "AUTO_DIRECT",
                    "source_field": "source_children.ref1_src",
                },
                {
                    "target_field": "children.ref2",
                    "disposition": "AUTO_DIRECT",
                    "source_field": "source_children.ref2_src",
                },
            ]
        },
        target_schema=target_schema,
        registries=[parent_registry, child_registry],
        rows_by_registry={
            "reg-parent": {1: {"key1": "P1", "key2": "P2"}},
            "reg-child": {1: {"child_id": "C1", "ref1_src": None, "ref2_src": None}},
        },
        cycle_strategy="REJECT",
    )
    assert artifact["status"] != "ORDERED_PLAN_READY"
    orphan_exceptions = [
        item for item in artifact["exceptions"] if item["exception_type"] == "ORPHAN_REFERENCE"
    ]
    assert orphan_exceptions
    assert any(
        item.get("detail", {}).get("reason") == "MISSING_MANDATORY_REFERENCE_COMPONENT"
        for item in orphan_exceptions
    )
    assert all(
        relation.get("status") != "OPTIONAL_NULL"
        for relation in artifact.get("relations", [])
    )