from __future__ import annotations

import json

from app.transformation.engine import (
    TRANSFORMATION_ENGINE_VERSION,
    TRANSFORMATION_RULES_VERSION,
    apply_transform,
    build_transformation_artifact,
)


def _basic_mapping():
    return {
        "fields": [
            {"target_field": "accounts.id", "disposition": "TRANSFORM", "source_field": "accounts.account_id", "transform": "trim"},
            {"target_field": "accounts.name", "disposition": "AUTO_DIRECT", "source_field": "accounts.name"},
            {"target_field": "accounts.amount", "disposition": "TRANSFORM", "source_field": "accounts.amount", "transform": "round_decimal"},
            {"target_field": "accounts.created_at", "disposition": "TRANSFORM", "source_field": "accounts.created", "transform": "parse_date"},
            {"target_field": "accounts.status", "disposition": "TRANSFORM", "source_field": "accounts.status", "transform": "enum_lookup"},
            {"target_field": "accounts.code", "disposition": "DEFAULT", "default_value": "N/A"},
        ]
    }


def _basic_schema():
    return {
        "objects": [
            {
                "name": "accounts",
                "columns": [
                    {"name": "id", "type": "text", "nullable": False, "max_length": 10},
                    {"name": "name", "type": "text", "nullable": True},
                    {"name": "amount", "type": "numeric", "nullable": True, "scale": 2},
                    {"name": "created_at", "type": "date", "nullable": False},
                    {"name": "status", "type": "text", "nullable": False, "enum_values": ["ACTIVE", "INACTIVE"]},
                    {"name": "code", "type": "text", "nullable": True, "max_length": 5},
                ],
                "primary_key": ["id"],
                "unique_keys": [],
                "foreign_keys": [],
                "constraint_status": "DECLARED",
            }
        ]
    }


def test_p07_positive_golden_row_exact():
    source_rows = {
        "accounts": [
            (1, {
                "account_id": "  A01  ",
                "name": "Northwind",
                "amount": "12.345",
                "created": "2025-01-02T10:20:30Z",
                "status": "active",
            })
        ]
    }
    artifact = build_transformation_artifact(
        source_rows=source_rows,
        mapping_artifact=_basic_mapping(),
        target_schema=_basic_schema(),
        transform_parameters={
            "accounts.amount": {"precision": 2},
            "accounts.status": {"mapping": {"active": "ACTIVE", "inactive": "INACTIVE"}},
        },
    )
    assert artifact["transformation_engine_version"] == TRANSFORMATION_ENGINE_VERSION
    assert artifact["transformation_rules_version"] == TRANSFORMATION_RULES_VERSION
    assert artifact["summary"]["transformed_count"] == 1
    assert artifact["summary"]["rejected_count"] == 0
    assert artifact["summary"]["held_count"] == 0
    row = artifact["rows"][0]
    assert row["disposition"] == "TRANSFORMED"
    assert row["destination_row"] == {
        "id": "A01",
        "name": "Northwind",
        "amount": 12.35,
        "created_at": "2025-01-02",
        "status": "ACTIVE",
        "code": "N/A",
    }
    assert row["validation_errors"] == []


def test_p07_null_handling_and_default():
    source_rows = {"accounts": [(1, {"account_id": "A01", "name": None, "amount": None, "created": "2025-01-02", "status": "ACTIVE"})]}
    artifact = build_transformation_artifact(
        source_rows=source_rows,
        mapping_artifact=_basic_mapping(),
        target_schema=_basic_schema(),
        transform_parameters={"accounts.amount": {"precision": 2}},
    )
    row = artifact["rows"][0]
    assert row["destination_row"]["name"] is None
    assert row["destination_row"]["amount"] is None
    assert row["destination_row"]["code"] == "N/A"


def test_p07_unicode_and_case():
    value, error, _ = apply_transform("uppercase", "café")
    assert error is None
    assert value == "CAFÉ"
    value, error, _ = apply_transform("trim", "  spaced  ")
    assert error is None
    assert value == "spaced"


def test_p07_decimal_rounding():
    value, error, meta = apply_transform("round_decimal", "12.3456", params={"precision": 2})
    assert error is None
    assert value == 12.35
    assert meta["precision"] == 2


def test_p07_timezone_conversion():
    value, error, _ = apply_transform(
        "timezone_convert",
        "2025-01-02T10:20:30",
        params={"from_timezone": "UTC", "to_timezone": "America/New_York"},
    )
    assert error is None
    assert value.startswith("2025-01-02T05:20:30")


def test_p07_invalid_conversion_is_rejected():
    source_rows = {"accounts": [(1, {"account_id": "A01", "name": "x", "amount": "bad", "created": "2025-01-02", "status": "ACTIVE"})]}
    artifact = build_transformation_artifact(
        source_rows=source_rows,
        mapping_artifact=_basic_mapping(),
        target_schema=_basic_schema(),
        transform_parameters={"accounts.amount": {"precision": 2}},
    )
    row = artifact["rows"][0]
    assert row["disposition"] == "REJECTED"
    assert "INVALID_CONVERSION" in row["reason_codes"]


def test_p07_excluded_row():
    source_rows = {"accounts": [(1, {"account_id": "A01", "name": "x", "amount": "1.0", "created": "2025-01-02", "status": "ACTIVE"})]}
    artifact = build_transformation_artifact(
        source_rows=source_rows,
        mapping_artifact=_basic_mapping(),
        target_schema=_basic_schema(),
        transform_parameters={"accounts.amount": {"precision": 2}},
        excluded_rows=[{"source_object": "accounts", "source_row_index": 1, "reason": "POLICY_EXCLUDED"}],
    )
    row = artifact["rows"][0]
    assert row["disposition"] == "EXCLUDED"
    assert row["reason_codes"] == ["EXCLUDED_BY_POLICY"]


def test_p07_deterministic_hash():
    source_rows = {"accounts": [(1, {"account_id": "A01", "name": "x", "amount": "1.0", "created": "2025-01-02", "status": "ACTIVE"})]}
    kwargs = dict(source_rows=source_rows, mapping_artifact=_basic_mapping(), target_schema=_basic_schema(), transform_parameters={"accounts.amount": {"precision": 2}})
    first = build_transformation_artifact(**kwargs)
    second = build_transformation_artifact(**kwargs)
    assert first["artifact_sha256"] == second["artifact_sha256"]
    assert first["rows"][0]["row_hash"] == second["rows"][0]["row_hash"]


def test_p07_unsupported_operation():
    value, error, _ = apply_transform("drop_table", "x")
    assert error == "UNSUPPORTED_OPERATION"


def test_p07_required_field_missing_is_held():
    source_rows = {"accounts": [(1, {"account_id": "A01", "name": "x", "amount": "1.0", "created": None, "status": "ACTIVE"})]}
    artifact = build_transformation_artifact(
        source_rows=source_rows,
        mapping_artifact=_basic_mapping(),
        target_schema=_basic_schema(),
        transform_parameters={"accounts.amount": {"precision": 2}},
    )
    row = artifact["rows"][0]
    assert row["disposition"] in ("HELD", "REJECTED")
    assert any(err.get("code") == "REQUIRED_FIELD_MISSING" for err in row["validation_errors"])


def test_p07_length_exceeded_is_held():
    source_rows = {"accounts": [(1, {"account_id": "TOO-LONG-ID", "name": "x", "amount": "1.0", "created": "2025-01-02", "status": "ACTIVE"})]}
    artifact = build_transformation_artifact(
        source_rows=source_rows,
        mapping_artifact=_basic_mapping(),
        target_schema=_basic_schema(),
        transform_parameters={"accounts.amount": {"precision": 2}},
    )
    row = artifact["rows"][0]
    assert row["disposition"] in ("HELD", "REJECTED")
    assert any(err.get("code") == "LENGTH_EXCEEDED" for err in row["validation_errors"])


def test_p07_enum_invalid_is_held():
    source_rows = {"accounts": [(1, {"account_id": "A01", "name": "x", "amount": "1.0", "created": "2025-01-02", "status": "UNKNOWN"})]}
    artifact = build_transformation_artifact(
        source_rows=source_rows,
        mapping_artifact=_basic_mapping(),
        target_schema=_basic_schema(),
        transform_parameters={"accounts.amount": {"precision": 2}},
    )
    row = artifact["rows"][0]
    assert row["disposition"] in ("HELD", "REJECTED")
    assert any(err.get("code") == "ENUM_VALUE_NOT_ALLOWED" for err in row["validation_errors"])


def test_p07_split_concat():
    value, error, _ = apply_transform("split", "a,b,c", params={"delimiter": ","})
    assert error is None
    assert value == ["a", "b", "c"]
    value, error, _ = apply_transform("concat", None, params={"source_fields": ["first", "last"], "separator": " "}, row={"first": "John", "last": "Doe"})
    assert error is None
    assert value == "John Doe"


def test_p07_unicode_normalization_stability():
    artifact_one = build_transformation_artifact(
        source_rows={"accounts": [(1, {"account_id": "caf\xc3\xa9", "name": "x", "amount": "1.0", "created": "2025-01-02", "status": "ACTIVE"})]},
        mapping_artifact=_basic_mapping(),
        target_schema=_basic_schema(),
        transform_parameters={"accounts.amount": {"precision": 2}},
    )
    artifact_two = build_transformation_artifact(
        source_rows={"accounts": [(1, {"account_id": "caf\xc3\xa9", "name": "x", "amount": "1.0", "created": "2025-01-02", "status": "ACTIVE"})]},
        mapping_artifact=_basic_mapping(),
        target_schema=_basic_schema(),
        transform_parameters={"accounts.amount": {"precision": 2}},
    )
    assert artifact_one["artifact_sha256"] == artifact_two["artifact_sha256"]


def test_p07_schema_qualified_target_object_maps_rows():
    mapping = {
        "fields": [
            {"target_field": "public.accounts.account_id", "disposition": "AUTO_DIRECT", "source_field": "accounts.account_id"},
            {"target_field": "public.accounts.name", "disposition": "AUTO_DIRECT", "source_field": "accounts.name"},
        ]
    }
    schema = {
        "objects": [
            {
                "name": "public.accounts",
                "columns": [
                    {"name": "account_id", "type": "text", "nullable": False},
                    {"name": "name", "type": "text", "nullable": True},
                ],
                "primary_key": ["account_id"],
                "unique_keys": [],
                "foreign_keys": [],
                "constraint_status": "DECLARED",
            }
        ]
    }
    artifact = build_transformation_artifact(
        source_rows={"accounts": [(1, {"account_id": "A01", "name": "Northwind"})]},
        mapping_artifact=mapping,
        target_schema=schema,
    )
    assert artifact["summary"]["transformed_count"] == 1
    row = artifact["rows"][0]
    assert row["target_object"] == "public.accounts"
    assert row["destination_row"] == {"account_id": "A01", "name": "Northwind"}
