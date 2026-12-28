from __future__ import annotations

import json
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.identity.keys import (
    INVALID_KEY_VALUE_TYPE,
    MISSING_KEY_PART,
    build_identity_registry_artifact,
    canonicalize_value,
)
from app.main import app

from test_p04_mapping import (
    ALPHA_ADMIN,
    ALPHA_ANALYST,
    ALPHA_ANALYST_MEMBERSHIP,
    ALPHA_OPERATOR,
    ALPHA_PROJECT,
    ALPHA_REVIEWER,
    ALPHA_TENANT,
    BETA_ANALYST,
    HEADER,
    _enable,
    _insert_target_schema,
)
from app.discovery.schema import normalize_discovered_schema, normalized_schema_hash

client = TestClient(app)

BETA_TENANT = "22222222-2222-4222-8222-222222222222"
BETA_PROJECT = "20000000-0000-4000-8000-000000000003"
BETA_ANALYST_MEMBERSHIP = "10000000-0000-4000-8000-000000000003"
P03_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "p03"

ACCOUNT_ROWS = [
    {"account_id": "A01", "name": "Northwind Demo", "created_on": "2025-01-02"},
    {"account_id": "A02", "name": "Bluewater Demo", "created_on": "2025-02-03"},
]
CONTACT_ROWS = [
    {
        "contact_id": "C01",
        "account_id": "A01",
        "email": "alpha@example.test",
        "created_on": "2025-03-01",
    },
    {
        "contact_id": "C02",
        "account_id": "A02",
        "email": "beta@example.test",
        "created_on": "2025-03-02",
    },
    {
        "contact_id": "C03",
        "account_id": "A99",
        "email": "orphan@example.test",
        "created_on": "2025-03-03",
    },
]


def _scope(database_url: str, subject: str):
    from app.scope.context import ScopeContext

    with psycopg.connect(database_url) as db:
        row = db.execute(
            """
            SELECT m.user_id, m.tenant_id, m.id AS membership_id, m.role
            FROM memberships m JOIN users u ON u.id = m.user_id
            WHERE u.subject = %s AND m.status = 'ACTIVE'
            ORDER BY m.tenant_id
            LIMIT 1
            """,
            (subject,),
        ).fetchone()
    assert row is not None
    return ScopeContext(
        tenant_id=row["tenant_id"],
        membership_id=row["membership_id"],
        user_id=row["user_id"],
        role=row["role"],
    )


def _csv_schema(monkeypatch, project_id: str, subject: str, name: str, fixture: str) -> dict:
    monkeypatch.setenv("P02_FIXTURE_DIR", str(P03_FIXTURES))
    response = client.post(
        f"/api/v1/projects/{project_id}/connections",
        headers={HEADER: subject},
        json={
            "name": name,
            "connector_type": "CSV",
            "direction": "SOURCE",
            "config": {"fixture": fixture},
        },
    )
    assert response.status_code == 201, response.text
    connection_id = response.json()["id"]
    snapshot = client.post(
        f"/api/v1/projects/{project_id}/connections/{connection_id}/schema-snapshots",
        headers={HEADER: subject},
        json={"options": {}},
    )
    assert snapshot.status_code == 201, snapshot.text
    return snapshot.json()


def _source_dataset(
    monkeypatch,
    database_url: str,
    *,
    project_id: str,
    tenant_id: str,
    subject: str,
    membership_id: str,
    suffix: str,
    accounts: list[dict],
    contacts: list[dict],
) -> dict:
    account_schema = _csv_schema(
        monkeypatch, project_id, subject, f"p06-accounts-{suffix}", "crm_source_accounts.csv"
    )
    contact_schema = _csv_schema(
        monkeypatch, project_id, subject, f"p06-contacts-{suffix}", "crm_source_contacts.csv"
    )
    objects = [
        account_schema["normalized_schema"]["objects"][0],
        contact_schema["normalized_schema"]["objects"][0],
    ]
    normalized = normalize_discovered_schema(
        {"objects": objects}, connector_type="CSV", direction="SOURCE"
    )
    schema_hash = normalized_schema_hash(normalized)
    with psycopg.connect(database_url) as db:
        schema_row = db.execute(
            """
            INSERT INTO schema_snapshots (
                tenant_id, project_id, connection_id, snapshot_id, connector_type,
                direction, registry_version, schema_hash, normalized_schema,
                source_identity, created_by_membership_id
            )
            VALUES (%s, %s, %s, NULL, 'CSV', 'SOURCE', %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                tenant_id,
                project_id,
                account_schema["connection_id"],
                normalized["registry_version"],
                schema_hash,
                json.dumps(normalized),
                json.dumps({"connector_type": "CSV"}),
                membership_id,
            ),
        ).fetchone()
        snapshot_row = db.execute(
            """
            INSERT INTO connector_snapshots (
                tenant_id, project_id, connection_id, version, connector_type,
                direction, source_identity, selected_objects, captured_at,
                manifest, schema_hash, content_hash, manifest_sha256, row_count,
                created_by_membership_id
            )
            VALUES (%s, %s, %s, 1, 'CSV', 'SOURCE', '{}'::jsonb, %s, now(),
                    '{}'::jsonb, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                tenant_id,
                project_id,
                account_schema["connection_id"],
                json.dumps(["crm_source_accounts", "crm_source_contacts"]),
                schema_hash,
                "1" * 64,
                "2" * 64,
                len(accounts) + len(contacts),
                membership_id,
            ),
        ).fetchone()
        snapshot_id = snapshot_row[0]
        for object_name, rows in (
            ("crm_source_accounts", accounts),
            ("crm_source_contacts", contacts),
        ):
            for index, row in enumerate(rows, start=1):
                db.execute(
                    """
                    INSERT INTO snapshot_rows (
                        tenant_id, project_id, snapshot_id, object_name,
                        row_index, row_data
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        tenant_id,
                        project_id,
                        snapshot_id,
                        object_name,
                        index,
                        json.dumps(row),
                    ),
                )
    return {
        "schema_snapshot_id": str(schema_row[0]),
        "snapshot_id": str(snapshot_id),
        "connection_id": account_schema["connection_id"],
        "normalized_schema": normalized,
        "schema_hash": schema_hash,
    }


def _target_objects(
    *,
    self_reference_nullable: bool | None = None,
    self_reference: bool = False,
    multi_cycle: bool = False,
) -> list[dict]:
    organization_columns = [
        {"name": "id", "type": "text", "nullable": False, "primary_key": True},
        {"name": "organization_name", "type": "text", "nullable": False, "primary_key": False},
        {"name": "created_at", "type": "date", "nullable": False, "primary_key": False},
    ]
    organization_fks: list[dict] = []
    if self_reference:
        organization_columns.append(
            {
                "name": "parent_id",
                "type": "text",
                "nullable": bool(self_reference_nullable),
                "primary_key": False,
            }
        )
        organization_fks.append(
            {
                "name": "organizations_parent_fk",
                "columns": ["parent_id"],
                "ref_schema": None,
                "ref_table": "organizations",
                "ref_columns": ["id"],
            }
        )
    if multi_cycle:
        organization_columns.append(
            {
                "name": "people_id",
                "type": "text",
                "nullable": False,
                "primary_key": False,
            }
        )
        organization_fks.append(
            {
                "name": "organizations_people_fk",
                "columns": ["people_id"],
                "ref_schema": None,
                "ref_table": "people",
                "ref_columns": ["id"],
            }
        )
    people_columns = [
        {"name": "id", "type": "text", "nullable": False, "primary_key": True},
        {
            "name": "organization_id",
            "type": "text",
            "nullable": False,
            "primary_key": False,
        },
        {"name": "email_address", "type": "text", "nullable": False, "primary_key": False},
        {"name": "created_at", "type": "date", "nullable": False, "primary_key": False},
    ]
    people_fks = [
        {
            "name": "people_organization_fk",
            "columns": ["organization_id"],
            "ref_schema": None,
            "ref_table": "organizations",
            "ref_columns": ["id"],
        }
    ]
    return [
        {
            "name": "organizations",
            "schema": "public",
            "table": "organizations",
            "columns": organization_columns,
            "primary_key": ["id"],
            "unique_keys": [
                {
                    "name": "organizations_name_created_key",
                    "columns": ["organization_name", "created_at"],
                }
            ],
            "foreign_keys": organization_fks,
            "check_constraints": [],
        },
        {
            "name": "people",
            "schema": "public",
            "table": "people",
            "columns": people_columns,
            "primary_key": ["id"],
            "unique_keys": [],
            "foreign_keys": people_fks,
            "check_constraints": [],
        },
    ]


def _target_schema(
    monkeypatch,
    database_url: str,
    *,
    project_id: str,
    tenant_id: str,
    subject: str,
    membership_id: str,
    suffix: str,
    **object_flags,
) -> dict:
    connection = client.post(
        f"/api/v1/projects/{project_id}/connections",
        headers={HEADER: subject},
        json={
            "name": f"p06-target-{suffix}",
            "connector_type": "POSTGRESQL",
            "direction": "DESTINATION",
            "config": {
                "host": "127.0.0.1",
                "port": 5432,
                "database": f"p06_{suffix}_target",
                "username": "p26_ro",
                "sslmode": "disable",
            },
            "secret_ref": "env:P03_SECRET_TEST",
        },
    )
    assert connection.status_code == 201, connection.text
    connection_id = connection.json()["id"]
    normalized = normalize_discovered_schema(
        {
            "connector_type": "POSTGRESQL",
            "source_identity": {
                "connector_type": "POSTGRESQL",
                "database": f"p06_{suffix}_target",
            },
            "objects": _target_objects(**object_flags),
        },
        connector_type="POSTGRESQL",
        direction="DESTINATION",
    )
    schema_hash = normalized_schema_hash(normalized)
    with psycopg.connect(database_url) as db:
        row = db.execute(
            """
            INSERT INTO schema_snapshots (
                tenant_id, project_id, connection_id, snapshot_id, connector_type,
                direction, registry_version, schema_hash, normalized_schema,
                source_identity, created_by_membership_id
            )
            VALUES (%s, %s, %s, NULL, 'POSTGRESQL', 'DESTINATION', %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                tenant_id,
                project_id,
                connection_id,
                normalized["registry_version"],
                schema_hash,
                json.dumps(normalized),
                json.dumps({"connector_type": "POSTGRESQL"}),
                membership_id,
            ),
        ).fetchone()
    return {
        "id": str(row[0]),
        "connection_id": connection_id,
        "schema_hash": schema_hash,
        "normalized_schema": normalized,
    }


def _mapping_version(
    project_id: str,
    subject: str,
    source_schema_id: str,
    target_schema_id: str,
) -> dict:
    response = client.post(
        f"/api/v1/projects/{project_id}/mapping-sets",
        headers={HEADER: subject},
        json={
            "source_schema_snapshot_id": source_schema_id,
            "target_schema_snapshot_id": target_schema_id,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_registry(
    project_id: str,
    subject: str,
    *,
    source_snapshot_id: str,
    source_schema_snapshot_id: str,
    source_object: str,
    target_schema_snapshot_id: str,
    target_entity: str,
    key_definition: list[dict],
    alternate_keys: list[dict] | None = None,
):
    return client.post(
        f"/api/v1/projects/{project_id}/identity-registries",
        headers={HEADER: subject},
        json={
            "source_snapshot_id": source_snapshot_id,
            "source_schema_snapshot_id": source_schema_snapshot_id,
            "source_object": source_object,
            "target_schema_snapshot_id": target_schema_snapshot_id,
            "target_entity": target_entity,
            "key_definition": key_definition,
            "alternate_keys": alternate_keys or [],
        },
    )


def _build_alpha_fixture(
    monkeypatch,
    database_url: str,
    *,
    accounts: list[dict] | None = None,
    contacts: list[dict] | None = None,
    suffix: str = "alpha",
    target_flags: dict | None = None,
) -> dict:
    _enable(monkeypatch, database_url)
    dataset = _source_dataset(
        monkeypatch,
        database_url,
        project_id=ALPHA_PROJECT,
        tenant_id=ALPHA_TENANT,
        subject=ALPHA_ANALYST,
        membership_id=ALPHA_ANALYST_MEMBERSHIP,
        suffix=suffix,
        accounts=ACCOUNT_ROWS if accounts is None else accounts,
        contacts=CONTACT_ROWS if contacts is None else contacts,
    )
    target = _target_schema(
        monkeypatch,
        database_url,
        project_id=ALPHA_PROJECT,
        tenant_id=ALPHA_TENANT,
        subject=ALPHA_ANALYST,
        membership_id=ALPHA_ANALYST_MEMBERSHIP,
        suffix=suffix,
        **(target_flags or {}),
    )
    version = _mapping_version(
        ALPHA_PROJECT, ALPHA_ANALYST, dataset["schema_snapshot_id"], target["id"]
    )
    return {"dataset": dataset, "target": target, "version": version}


def _account_registry(fixture: dict, **overrides):
    payload = {
        "source_snapshot_id": fixture["dataset"]["snapshot_id"],
        "source_schema_snapshot_id": fixture["dataset"]["schema_snapshot_id"],
        "source_object": "crm_source_accounts",
        "target_schema_snapshot_id": fixture["target"]["id"],
        "target_entity": "organizations",
        "key_definition": [
            {"source_column": "account_id", "target_column": "id", "type": "text"}
        ],
    }
    payload.update(overrides)
    return payload


def _contact_registry(fixture: dict, **overrides):
    payload = {
        "source_snapshot_id": fixture["dataset"]["snapshot_id"],
        "source_schema_snapshot_id": fixture["dataset"]["schema_snapshot_id"],
        "source_object": "crm_source_contacts",
        "target_schema_snapshot_id": fixture["target"]["id"],
        "target_entity": "people",
        "key_definition": [
            {"source_column": "contact_id", "target_column": "id", "type": "text"}
        ],
    }
    payload.update(overrides)
    return payload


def _post_registry(project_id: str, subject: str, payload: dict):
    return client.post(
        f"/api/v1/projects/{project_id}/identity-registries",
        headers={HEADER: subject},
        json=payload,
    )


def _post_plan(
    project_id: str,
    subject: str,
    version_id: str,
    registry_ids: list[str],
    cycle_strategy: str = "REJECT",
):
    return client.post(
        f"/api/v1/projects/{project_id}/relationship-plans",
        headers={HEADER: subject},
        json={
            "mapping_version_id": version_id,
            "identity_registry_ids": registry_ids,
            "cycle_strategy": cycle_strategy,
        },
    )


# ------------------------------------------------------- V06-01 / R06-01


def test_v06_01_canonicalization_types_and_collision_unit():
    assert canonicalize_value(" A01 ", "text") == ("A01", None)
    assert canonicalize_value("01", "integer") == ("1", None)
    assert canonicalize_value("+1", "integer") == ("1", None)
    assert canonicalize_value("01.50", "numeric") == ("1.5", None)
    assert canonicalize_value("-0", "numeric") == ("0", None)
    assert canonicalize_value("2025-01-02", "date") == ("2025-01-02", None)
    assert canonicalize_value("yes", "boolean") == ("true", None)
    assert canonicalize_value(None, "text") == (None, MISSING_KEY_PART)
    assert canonicalize_value("   ", "text") == (None, MISSING_KEY_PART)
    assert canonicalize_value("abc", "integer") == (None, INVALID_KEY_VALUE_TYPE)
    assert canonicalize_value("not-a-date", "date") == (None, INVALID_KEY_VALUE_TYPE)
    assert canonicalize_value("maybe", "boolean") == (None, INVALID_KEY_VALUE_TYPE)
    assert canonicalize_value({"x": 1}, "text") == (None, INVALID_KEY_VALUE_TYPE)

    rows = [
        (1, {"account_id": "A01", "name": "Northwind", "created_on": "2025-01-02"}),
        (2, {"account_id": "A01", "name": "Northwind", "created_on": "2025-01-02"}),
        (3, {"account_id": "A02", "name": "Bluewater", "created_on": "2025-02-03"}),
        (4, {"account_id": "", "name": "Blank", "created_on": "2025-02-03"}),
    ]
    artifact = build_identity_registry_artifact(
        tenant_id="t",
        project_id="p",
        source_connection_id="c",
        source_snapshot_id="s",
        source_object="accounts",
        target_entity="organizations",
        key_definition=[{"source_column": "account_id", "target_column": "id", "type": "text"}],
        alternate_keys=[
            {
                "name": "name_key",
                "parts": [
                    {"source_column": "name", "target_column": "organization_name", "type": "text"}
                ],
            }
        ],
        rows=rows,
    )
    entries = {entry["source_row_index"]: entry for entry in artifact["entries"]}
    assert len(entries) == 4  # repeated row is captured, never merged
    assert entries[1]["status"] == "RESOLVED" and entries[2]["status"] == "RESOLVED"
    assert entries[1]["target_identity_key"] == entries[2]["target_identity_key"]
    assert entries[1]["source_key_sha256"] == entries[2]["source_key_sha256"]
    assert entries[3]["status"] == "RESOLVED"
    assert entries[4]["status"] == "HELD"
    assert entries[4]["exception_type"] == MISSING_KEY_PART
    assert artifact["summary"]["held"] == 1


def test_v06_01_registry_namespace_repeated_composite_and_conflicts(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    account_schema = _csv_schema(
        monkeypatch, ALPHA_PROJECT, ALPHA_ANALYST, "p06-v0601-accounts", "crm_source_accounts.csv"
    )
    contact_schema = _csv_schema(
        monkeypatch, ALPHA_PROJECT, ALPHA_ANALYST, "p06-v0601-contacts", "crm_source_contacts.csv"
    )
    objects = [
        account_schema["normalized_schema"]["objects"][0],
        contact_schema["normalized_schema"]["objects"][0],
    ]
    normalized = normalize_discovered_schema(
        {"objects": objects}, connector_type="CSV", direction="SOURCE"
    )
    schema_hash = normalized_schema_hash(normalized)
    rows = [
        {"account_id": "A01", "name": "Northwind Demo", "created_on": "2025-01-02"},
        {"account_id": "A01", "name": "Northwind Demo", "created_on": "2025-01-02"},
        {"account_id": "A02", "name": "Northwind Demo", "created_on": "2025-02-03"},
        {"account_id": "", "name": "Blank Key", "created_on": "2025-02-04"},
        {"account_id": "A03", "name": "Bad Date", "created_on": "not-a-date"},
    ]
    with psycopg.connect(seeded_database_url) as db:
        schema_row = db.execute(
            """
            INSERT INTO schema_snapshots (
                tenant_id, project_id, connection_id, snapshot_id, connector_type,
                direction, registry_version, schema_hash, normalized_schema,
                source_identity, created_by_membership_id
            )
            VALUES (%s, %s, %s, NULL, 'CSV', 'SOURCE', %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                ALPHA_TENANT,
                ALPHA_PROJECT,
                account_schema["connection_id"],
                normalized["registry_version"],
                schema_hash,
                json.dumps(normalized),
                json.dumps({"connector_type": "CSV"}),
                ALPHA_ANALYST_MEMBERSHIP,
            ),
        ).fetchone()
        snapshot_row = db.execute(
            """
            INSERT INTO connector_snapshots (
                tenant_id, project_id, connection_id, version, connector_type,
                direction, source_identity, selected_objects, captured_at,
                manifest, schema_hash, content_hash, manifest_sha256, row_count,
                created_by_membership_id
            )
            VALUES (%s, %s, %s, 1, 'CSV', 'SOURCE', '{}'::jsonb, %s, now(),
                    '{}'::jsonb, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                ALPHA_TENANT,
                ALPHA_PROJECT,
                account_schema["connection_id"],
                json.dumps(["crm_source_accounts"]),
                schema_hash,
                "3" * 64,
                "4" * 64,
                len(rows),
                ALPHA_ANALYST_MEMBERSHIP,
            ),
        ).fetchone()
        for index, row in enumerate(rows, start=1):
            db.execute(
                """
                INSERT INTO snapshot_rows (
                    tenant_id, project_id, snapshot_id, object_name, row_index, row_data
                )
                VALUES (%s, %s, %s, 'crm_source_accounts', %s, %s)
                """,
                (ALPHA_TENANT, ALPHA_PROJECT, snapshot_row[0], index, json.dumps(row)),
            )
    target = _target_schema(
        monkeypatch,
        seeded_database_url,
        project_id=ALPHA_PROJECT,
        tenant_id=ALPHA_TENANT,
        subject=ALPHA_ANALYST,
        membership_id=ALPHA_ANALYST_MEMBERSHIP,
        suffix="v0601",
    )
    base_payload = {
        "source_snapshot_id": str(snapshot_row[0]),
        "source_schema_snapshot_id": str(schema_row[0]),
        "source_object": "crm_source_accounts",
        "target_schema_snapshot_id": target["id"],
        "target_entity": "organizations",
        "key_definition": [
            {"source_column": "account_id", "target_column": "id", "type": "text"}
        ],
        "alternate_keys": [
            {
                "name": "name_key",
                "parts": [
                    {
                        "source_column": "name",
                        "target_column": "organization_name",
                        "type": "text",
                    }
                ],
            }
        ],
    }
    first = _post_registry(ALPHA_PROJECT, ALPHA_ANALYST, base_payload)
    assert first.status_code == 201, first.text
    body = first.json()
    entries = {entry["source_row_index"]: entry for entry in body["entries"]}
    assert len(entries) == 5  # every row captured; no merge
    assert entries[1]["status"] == "HELD"
    assert entries[1]["exception_type"] == "COMPETING_NATURAL_KEY"
    assert entries[2]["exception_type"] == "COMPETING_NATURAL_KEY"
    assert entries[3]["exception_type"] == "COMPETING_NATURAL_KEY"
    assert entries[1]["target_identity_key"] is None
    assert entries[4]["exception_type"] == MISSING_KEY_PART
    assert entries[5]["status"] == "RESOLVED"
    assert body["summary"]["rows"] == 5
    assert body["summary"]["exception_counts"]["COMPETING_NATURAL_KEY"] == 3
    # Namespace includes tenant, project, source connection, snapshot and entity.
    namespace = entries[1]["namespace_key"]
    for fragment in (ALPHA_TENANT, ALPHA_PROJECT, account_schema["connection_id"], "crm_source_accounts"):
        assert fragment in namespace
    # Audit metadata keeps counts and hashes only; no raw row values.
    with psycopg.connect(seeded_database_url) as db:
        audit_blob = " ".join(
            str(row[0])
            for row in db.execute(
                "SELECT metadata::text FROM audit_events WHERE action = 'IDENTITY_REGISTRY_CREATED'"
            ).fetchall()
        )
    assert "Northwind Demo" not in audit_blob
    assert "account_id" in audit_blob or "summary" in audit_blob

    # Repeated key alone resolves to the same target identity without merging.
    repeated = _post_registry(
        ALPHA_PROJECT,
        ALPHA_ANALYST,
        {
            **base_payload,
            "alternate_keys": [],
        },
    )
    assert repeated.status_code == 201, repeated.text
    repeated_body = repeated.json()
    repeated_entries = {
        entry["source_row_index"]: entry for entry in repeated_body["entries"]
    }
    assert repeated_entries[1]["status"] == "RESOLVED"
    assert repeated_entries[2]["status"] == "RESOLVED"
    assert (
        repeated_entries[1]["target_identity_key"]
        == repeated_entries[2]["target_identity_key"]
    )
    assert repeated_entries[1]["source_row_index"] != repeated_entries[2]["source_row_index"]
    assert repeated_body["summary"]["repeated_key_count"] == 1
    assert repeated_body["summary"]["distinct_target_identities"] == 3
    assert repeated_entries[4]["status"] == "HELD"
    assert repeated_entries[5]["status"] == "RESOLVED"

    # Determinism: identical inputs produce the same artifact hash.
    again = _post_registry(
        ALPHA_PROJECT, ALPHA_ANALYST, {**base_payload, "alternate_keys": []}
    )
    assert again.status_code == 201, again.text
    assert again.json()["artifact_sha256"] == repeated_body["artifact_sha256"]
    assert again.json()["summary"] == repeated_body["summary"]

    # Composite typed key canonicalization with a declared target unique key.
    composite = _post_registry(
        ALPHA_PROJECT,
        ALPHA_ANALYST,
        {
            **base_payload,
            "alternate_keys": [],
            "key_definition": [
                {
                    "source_column": "name",
                    "target_column": "organization_name",
                    "type": "text",
                },
                {"source_column": "created_on", "target_column": "created_at", "type": "date"},
            ],
        },
    )
    assert composite.status_code == 201, composite.text
    composite_entries = {entry["source_row_index"]: entry for entry in composite.json()["entries"]}
    assert composite_entries[1]["status"] == "RESOLVED"
    assert [part["type"] for part in composite_entries[1]["target_key_parts"]] == [
        "text",
        "date",
    ]
    assert composite_entries[1]["target_key_parts"][1]["value"] == "2025-01-02"
    assert composite_entries[5]["exception_type"] == INVALID_KEY_VALUE_TYPE

    # Target key must be a declared primary or unique target key.
    undeclared = _post_registry(
        ALPHA_PROJECT,
        ALPHA_ANALYST,
        {
            **base_payload,
            "alternate_keys": [],
            "key_definition": [
                {
                    "source_column": "name",
                    "target_column": "organization_name",
                    "type": "text",
                }
            ],
        },
    )
    assert undeclared.status_code == 422
    assert undeclared.json()["error"]["code"] == "IDENTITY_TARGET_KEY_NOT_DECLARED"
    unknown_column = _post_registry(
        ALPHA_PROJECT,
        ALPHA_ANALYST,
        {
            **base_payload,
            "alternate_keys": [],
            "key_definition": [
                {"source_column": "missing_col", "target_column": "id", "type": "text"}
            ],
        },
    )
    assert unknown_column.status_code == 422
    assert unknown_column.json()["error"]["code"] == "IDENTITY_SOURCE_COLUMN_UNKNOWN"

    # Exception queue contains the registry holds for this project scope.
    exceptions = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/identity-exceptions",
        headers={HEADER: ALPHA_REVIEWER},
    )
    assert exceptions.status_code == 200
    types = {item["exception_type"] for item in exceptions.json()["items"]}
    assert {"COMPETING_NATURAL_KEY", "MISSING_KEY_PART", "INVALID_KEY_VALUE_TYPE"} <= types


# ------------------------------------------------------- V06-02 / R06-02


def test_v06_02_parent_before_child_deterministic_order_and_orphan_rejection(
    monkeypatch, seeded_database_url
):
    fixture = _build_alpha_fixture(monkeypatch, seeded_database_url)
    account_registry = _post_registry(
        ALPHA_PROJECT, ALPHA_ANALYST, _account_registry(fixture)
    )
    assert account_registry.status_code == 201, account_registry.text
    contact_registry = _post_registry(
        ALPHA_PROJECT, ALPHA_ANALYST, _contact_registry(fixture)
    )
    assert contact_registry.status_code == 201, contact_registry.text
    registry_ids = [account_registry.json()["id"], contact_registry.json()["id"]]

    plan = _post_plan(
        ALPHA_PROJECT, ALPHA_ANALYST, fixture["version"]["id"], registry_ids
    )
    assert plan.status_code == 201, plan.text
    body = plan.json()
    artifact = body["artifact"]
    assert body["status"] == "BLOCKED_UNRESOLVED"
    ordered = artifact["ordered_entities"]
    assert ordered.index("organizations") < ordered.index("people")
    assert ordered == ["organizations", "people"]
    assert len(artifact["edges"]) == 1
    edge = artifact["edges"][0]
    assert edge["constraint_name"] == "people_organization_fk"
    assert edge["child_entity"] == "people"
    assert edge["parent_entity"] == "organizations"
    assert edge["child_columns"] == ["organization_id"]
    assert edge["parent_columns"] == ["id"]
    assert edge["provenance"]["evidence_source"] == "TARGET_SCHEMA_DECLARED_FK"
    assert edge["provenance"]["constraint_name"] == "people_organization_fk"
    assert edge["provenance"]["target_schema_hash"] == fixture["target"]["schema_hash"]
    # Two valid child rows resolve; the orphan child C03 (row 3, A99) is rejected.
    relations = artifact["relations"]
    assert {item["child_row_index"] for item in relations} == {1, 2}
    assert all(item["status"] == "RESOLVED" for item in relations)
    assert all(item["parent_identity_key"] for item in relations)
    orphan_exceptions = [
        item for item in artifact["exceptions"] if item["exception_type"] == "ORPHAN_REFERENCE"
    ]
    assert len(orphan_exceptions) == 1
    orphan = orphan_exceptions[0]
    assert orphan["entity"] == "people"
    assert orphan["parent_entity"] == "organizations"
    assert orphan["source_row_index"] == 3
    assert orphan["source_object"] == "crm_source_contacts"
    assert orphan["detail"]["reference_key_parts"][0]["value"] == "A99"
    # No relation was emitted or invented for the orphan; no duplicate relation.
    assert all(item["child_row_index"] != 3 for item in relations)
    relation_pairs = [
        (item["child_identity_key"], item["parent_identity_key"], item["edge_id"])
        for item in relations
    ]
    assert len(relation_pairs) == len(set(relation_pairs))

    # Deterministic rerun produces the same plan artifact hash and order.
    rerun = _post_plan(
        ALPHA_PROJECT, ALPHA_ANALYST, fixture["version"]["id"], registry_ids
    )
    assert rerun.status_code == 201, rerun.text
    assert rerun.json()["artifact_sha256"] == body["artifact_sha256"]
    assert rerun.json()["artifact"]["ordered_entities"] == ordered

    # Exception queue shows the orphan with evidence.
    queue = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/identity-exceptions?source_type=RELATIONSHIP_PLAN",
        headers={HEADER: ALPHA_REVIEWER},
    )
    assert queue.status_code == 200
    orphan_rows = [
        item for item in queue.json()["items"] if item["exception_type"] == "ORPHAN_REFERENCE"
    ]
    assert any(
        item["source_id"] == body["id"] and item["source_row_index"] == 3 and item["blocking"]
        for item in orphan_rows
    )

    # Readback preserves the ordered plan and evidence.
    readback = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/relationship-plans/{body['id']}",
        headers={HEADER: ALPHA_REVIEWER},
    )
    assert readback.status_code == 200
    assert readback.json()["artifact_sha256"] == body["artifact_sha256"]
    assert readback.json()["artifact"]["no_guessed_foreign_keys"] is True

    # A clean dataset without the orphan yields an ordered ready plan.
    clean_fixture = _build_alpha_fixture(
        monkeypatch,
        seeded_database_url,
        contacts=CONTACT_ROWS[:2],
        suffix="alpha-clean",
    )
    clean_accounts = _post_registry(
        ALPHA_PROJECT, ALPHA_ANALYST, _account_registry(clean_fixture)
    )
    clean_contacts = _post_registry(
        ALPHA_PROJECT, ALPHA_ANALYST, _contact_registry(clean_fixture)
    )
    assert clean_accounts.status_code == 201 and clean_contacts.status_code == 201
    clean_plan = _post_plan(
        ALPHA_PROJECT,
        ALPHA_ANALYST,
        clean_fixture["version"]["id"],
        [clean_accounts.json()["id"], clean_contacts.json()["id"]],
    )
    assert clean_plan.status_code == 201, clean_plan.text
    assert clean_plan.json()["status"] == "ORDERED_PLAN_READY"
    assert clean_plan.json()["artifact"]["ordered_entities"] == [
        "organizations",
        "people",
    ]
    assert len(clean_plan.json()["artifact"]["relations"]) == 2
    assert clean_plan.json()["summary"]["exception_count"] == 0


# ------------------------------------------------------- V06-03 / R06-03


def test_v06_03_self_and_circular_cycles_block_or_use_validated_strategy(
    monkeypatch, seeded_database_url
):
    contact_rows = CONTACT_ROWS[:2]

    def build_and_plan(suffix: str, cycle_strategy: str, **flags):
        fixture = _build_alpha_fixture(
            monkeypatch,
            seeded_database_url,
            contacts=contact_rows,
            suffix=suffix,
            target_flags=flags,
        )
        accounts = _post_registry(
            ALPHA_PROJECT, ALPHA_ANALYST, _account_registry(fixture)
        )
        contacts = _post_registry(
            ALPHA_PROJECT, ALPHA_ANALYST, _contact_registry(fixture)
        )
        assert accounts.status_code == 201, accounts.text
        assert contacts.status_code == 201, contacts.text
        return _post_plan(
            ALPHA_PROJECT,
            ALPHA_ANALYST,
            fixture["version"]["id"],
            [accounts.json()["id"], contacts.json()["id"]],
            cycle_strategy=cycle_strategy,
        )

    # Self-reference without an approved strategy blocks and shows evidence.
    blocked = build_and_plan(
        "self-reject", "REJECT", self_reference=True, self_reference_nullable=True
    )
    assert blocked.status_code == 201, blocked.text
    blocked_body = blocked.json()
    assert blocked_body["status"] == "BLOCKED_CYCLE"
    cycle_exceptions = [
        item
        for item in blocked_body["artifact"]["exceptions"]
        if item["exception_type"] == "CYCLE_UNSUPPORTED"
    ]
    assert cycle_exceptions
    assert any(item["entity"] == "organizations" for item in cycle_exceptions)
    detail = cycle_exceptions[0]["detail"]
    assert detail["cycle_entities"] == ["organizations"]
    assert detail["cycle_edges"][0]["constraint_name"] == "organizations_parent_fk"
    assert detail["cycle_edges"][0]["provenance"]["target_schema_hash"]
    assert "people" in blocked_body["artifact"]["ordered_entities"]

    # Explicit validated strategy allows only nullable self-references.
    deferred = build_and_plan(
        "self-defer",
        "DEFER_NULLABLE_SELF_REFERENCE",
        self_reference=True,
        self_reference_nullable=True,
    )
    assert deferred.status_code == 201, deferred.text
    deferred_body = deferred.json()
    assert deferred_body["status"] == "ORDERED_PLAN_READY"
    assert deferred_body["artifact"]["ordered_entities"] == [
        "organizations",
        "people",
    ]
    deferred_cycles = deferred_body["artifact"]["deferred_cycles"]
    assert len(deferred_cycles) == 1
    assert deferred_cycles[0]["entity"] == "organizations"
    assert deferred_cycles[0]["strategy"] == "DEFER_NULLABLE_SELF_REFERENCE"
    assert deferred_cycles[0]["evidence"]["nullable_columns"] == {"parent_id": True}
    self_edge = next(
        edge
        for edge in deferred_body["artifact"]["edges"]
        if edge["constraint_name"] == "organizations_parent_fk"
    )
    assert self_edge["status"] == "DEFERRED_VALIDATED_STRATEGY"
    assert self_edge["deferred"] is True

    # Non-nullable self-reference blocks even when the strategy is requested.
    non_nullable = build_and_plan(
        "self-nonnull",
        "DEFER_NULLABLE_SELF_REFERENCE",
        self_reference=True,
        self_reference_nullable=False,
    )
    assert non_nullable.status_code == 201, non_nullable.text
    assert non_nullable.json()["status"] == "BLOCKED_CYCLE"
    non_nullable_exception = next(
        item
        for item in non_nullable.json()["artifact"]["exceptions"]
        if item["exception_type"] == "CYCLE_UNSUPPORTED"
    )
    assert "SELF_REFERENCE_COLUMN_NOT_NULLABLE" in non_nullable_exception["detail"]["reasons"]
    assert non_nullable_exception["detail"]["cycle_edges"][0]["child_columns"] == ["parent_id"]

    # Multi-entity circular reference blocks even with the self-reference strategy.
    circular = build_and_plan(
        "multi-cycle",
        "DEFER_NULLABLE_SELF_REFERENCE",
        multi_cycle=True,
    )
    assert circular.status_code == 201, circular.text
    assert circular.json()["status"] == "BLOCKED_CYCLE"
    circular_exception = next(
        item
        for item in circular.json()["artifact"]["exceptions"]
        if item["exception_type"] == "CYCLE_UNSUPPORTED"
    )
    assert set(circular_exception["detail"]["cycle_entities"]) == {
        "organizations",
        "people",
    }
    assert "MULTI_ENTITY_CYCLE" in circular_exception["detail"]["reasons"]

    # Unsupported strategy value is rejected before any plan is stored.
    invalid = build_and_plan(
        "invalid-strategy",
        "FORCE_WRITE",
        self_reference=True,
        self_reference_nullable=True,
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "CYCLE_STRATEGY_INVALID"


def test_v06_03_competing_natural_key_held_without_merge(monkeypatch, seeded_database_url):
    accounts = [
        {"account_id": "A01", "name": "Same Natural Name", "created_on": "2025-01-02"},
        {"account_id": "A02", "name": "Same Natural Name", "created_on": "2025-02-03"},
    ]
    fixture = _build_alpha_fixture(
        monkeypatch, seeded_database_url, accounts=accounts, contacts=CONTACT_ROWS[:2], suffix="v0603"
    )
    response = _post_registry(
        ALPHA_PROJECT,
        ALPHA_ANALYST,
        {
            **_account_registry(fixture),
            "alternate_keys": [
                {
                    "name": "natural_name",
                    "parts": [
                        {
                            "source_column": "name",
                            "target_column": "organization_name",
                            "type": "text",
                        }
                    ],
                }
            ],
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    entries = body["entries"]
    assert len(entries) == 2
    assert all(entry["status"] == "HELD" for entry in entries)
    assert all(entry["exception_type"] == "COMPETING_NATURAL_KEY" for entry in entries)
    assert all(entry["target_identity_key"] is None for entry in entries)
    assert body["artifact"]["no_automatic_merge"] is True
    assert body["summary"]["resolved"] == 0
    assert body["summary"]["held"] == 2
    queue = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/identity-exceptions"
        f"?source_type=IDENTITY_REGISTRY&source_id={body['id']}",
        headers={HEADER: ALPHA_REVIEWER},
    )
    assert queue.status_code == 200
    rows = queue.json()["items"]
    assert len(rows) == 2
    assert {item["exception_type"] for item in rows} == {"COMPETING_NATURAL_KEY"}
    assert all(item["reference_key_sha256"] for item in rows)


# ------------------------------------------------------- V06-04 / R06-04


def test_v06_04_cross_scope_denial_roles_immutability_and_colliding_keys(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    alpha = _build_alpha_fixture(
        monkeypatch, seeded_database_url, contacts=CONTACT_ROWS, suffix="alpha-scope"
    )
    alpha_accounts = _post_registry(
        ALPHA_PROJECT, ALPHA_ANALYST, _account_registry(alpha)
    )
    alpha_contacts = _post_registry(
        ALPHA_PROJECT, ALPHA_ANALYST, _contact_registry(alpha)
    )
    assert alpha_accounts.status_code == 201 and alpha_contacts.status_code == 201
    alpha_plan = _post_plan(
        ALPHA_PROJECT,
        ALPHA_ANALYST,
        alpha["version"]["id"],
        [alpha_accounts.json()["id"], alpha_contacts.json()["id"]],
    )
    assert alpha_plan.status_code == 201, alpha_plan.text

    # Build the same keys inside the Beta tenant/project.
    beta_dataset = _source_dataset(
        monkeypatch,
        seeded_database_url,
        project_id=BETA_PROJECT,
        tenant_id=BETA_TENANT,
        subject=BETA_ANALYST,
        membership_id=BETA_ANALYST_MEMBERSHIP,
        suffix="beta",
        accounts=ACCOUNT_ROWS,
        contacts=CONTACT_ROWS[:2],
    )
    beta_target = _target_schema(
        monkeypatch,
        seeded_database_url,
        project_id=BETA_PROJECT,
        tenant_id=BETA_TENANT,
        subject=BETA_ANALYST,
        membership_id=BETA_ANALYST_MEMBERSHIP,
        suffix="beta",
    )
    beta_version = _mapping_version(
        BETA_PROJECT, BETA_ANALYST, beta_dataset["schema_snapshot_id"], beta_target["id"]
    )
    beta_fixture = {"dataset": beta_dataset, "target": beta_target, "version": beta_version}
    beta_accounts = _post_registry(
        BETA_PROJECT, BETA_ANALYST, _account_registry(beta_fixture)
    )
    beta_contacts = _post_registry(
        BETA_PROJECT, BETA_ANALYST, _contact_registry(beta_fixture)
    )
    assert beta_accounts.status_code == 201 and beta_contacts.status_code == 201
    beta_plan = _post_plan(
        BETA_PROJECT,
        BETA_ANALYST,
        beta_version["id"],
        [beta_accounts.json()["id"], beta_contacts.json()["id"]],
    )
    assert beta_plan.status_code == 201, beta_plan.text
    assert beta_plan.json()["status"] == "ORDERED_PLAN_READY"

    # Colliding keys produce different scoped target identities.
    alpha_entry = alpha_accounts.json()["entries"][0]
    beta_entry = beta_accounts.json()["entries"][0]
    assert alpha_entry["source_key_parts"][0]["value"] == "A01"
    assert beta_entry["source_key_parts"][0]["value"] == "A01"
    assert alpha_entry["target_identity_key"] != beta_entry["target_identity_key"]
    assert alpha_entry["namespace_key"] != beta_entry["namespace_key"]

    # Cross-project references through the API are denied.
    cross_snapshot = _post_registry(
        ALPHA_PROJECT,
        ALPHA_ANALYST,
        _account_registry(
            {
                **alpha,
                "dataset": {
                    **alpha["dataset"],
                    "snapshot_id": beta_dataset["snapshot_id"],
                },
            }
        ),
    )
    assert cross_snapshot.status_code == 404
    assert cross_snapshot.json()["error"]["code"] == "SNAPSHOT_NOT_FOUND"
    cross_schema = _post_registry(
        ALPHA_PROJECT,
        ALPHA_ANALYST,
        _account_registry(
            {
                **alpha,
                "dataset": {
                    **alpha["dataset"],
                    "schema_snapshot_id": beta_dataset["schema_snapshot_id"],
                },
            }
        ),
    )
    assert cross_schema.status_code == 404
    cross_target = _post_registry(
        ALPHA_PROJECT,
        ALPHA_ANALYST,
        _account_registry(
            {**alpha, "target": {**alpha["target"], "id": beta_target["id"]}}
        ),
    )
    assert cross_target.status_code == 404
    cross_registry_plan = _post_plan(
        ALPHA_PROJECT,
        ALPHA_ANALYST,
        alpha["version"]["id"],
        [beta_accounts.json()["id"]],
    )
    assert cross_registry_plan.status_code == 404
    assert cross_registry_plan.json()["error"]["code"] == "IDENTITY_REGISTRY_NOT_FOUND"
    cross_mapping_plan = _post_plan(
        ALPHA_PROJECT,
        ALPHA_ANALYST,
        beta_version["id"],
        [alpha_accounts.json()["id"]],
    )
    assert cross_mapping_plan.status_code == 404
    assert cross_mapping_plan.json()["error"]["code"] == "MAPPING_VERSION_NOT_FOUND"
    cross_source_connection = _post_plan(
        ALPHA_PROJECT,
        ALPHA_ANALYST,
        alpha["version"]["id"],
        [alpha_accounts.json()["id"], beta_contacts.json()["id"]],
    )
    assert cross_source_connection.status_code == 404

    # Direct-ID reads and exception listings do not cross tenant/project scope.
    for subject in (BETA_ANALYST,):
        assert (
            client.get(
                f"/api/v1/projects/{ALPHA_PROJECT}/identity-registries/{alpha_accounts.json()['id']}",
                headers={HEADER: subject},
            ).status_code
            in (403, 404)
        )
        assert (
            client.get(
                f"/api/v1/projects/{ALPHA_PROJECT}/relationship-plans/{alpha_plan.json()['id']}",
                headers={HEADER: subject},
            ).status_code
            in (403, 404)
        )
        assert (
            client.get(
                f"/api/v1/projects/{ALPHA_PROJECT}/identity-exceptions",
                headers={HEADER: subject},
            ).status_code
            in (403, 404)
        )
    # Beta exceptions stay project-scoped and do not contain Alpha identities.
    beta_exceptions = client.get(
        f"/api/v1/projects/{BETA_PROJECT}/identity-exceptions",
        headers={HEADER: BETA_ANALYST},
    )
    assert beta_exceptions.status_code == 200
    assert all(item["project_id"] == BETA_PROJECT for item in beta_exceptions.json()["items"])

    # Role separation: only ANALYST can create; REVIEWER and OPERATOR read only.
    reviewer_create = _post_registry(
        ALPHA_PROJECT, ALPHA_REVIEWER, _account_registry(alpha)
    )
    assert reviewer_create.status_code == 403
    assert reviewer_create.json()["error"]["code"] == "ROLE_NOT_ALLOWED"
    operator_plan = _post_plan(
        ALPHA_PROJECT,
        ALPHA_OPERATOR,
        alpha["version"]["id"],
        [alpha_accounts.json()["id"]],
    )
    assert operator_plan.status_code == 403
    reviewer_read = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/identity-registries",
        headers={HEADER: ALPHA_REVIEWER},
    )
    assert reviewer_read.status_code == 200
    assert reviewer_read.json()["total"] >= 2
    replay = _post_plan(
        ALPHA_PROJECT,
        ALPHA_ANALYST,
        alpha["version"]["id"],
        [alpha_accounts.json()["id"], alpha_contacts.json()["id"]],
    )
    assert replay.status_code == 201
    assert replay.json()["artifact_sha256"] == alpha_plan.json()["artifact_sha256"]

    # Evidence is immutable at database level.
    with psycopg.connect(seeded_database_url) as db:
        with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
            db.execute(
                "UPDATE identity_registries SET artifact_sha256 = %s WHERE id = %s",
                ("f" * 64, alpha_accounts.json()["id"]),
            )
        db.rollback()
        with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
            db.execute(
                "DELETE FROM identity_entries WHERE registry_id = %s",
                (alpha_accounts.json()["id"],),
            )
        db.rollback()
        with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
            db.execute(
                "UPDATE relationship_plans SET status = 'ORDERED_PLAN_READY' WHERE id = %s",
                (alpha_plan.json()["id"],),
            )
        db.rollback()
        with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
            db.execute(
                "DELETE FROM identity_exceptions WHERE project_id = %s",
                (ALPHA_PROJECT,),
            )
        db.rollback()

    # Archived project blocks new identity or plan work.
    archive = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/archive",
        headers={HEADER: ALPHA_ADMIN},
        json={"reason": "P06 archived project negative test"},
    )
    assert archive.status_code == 200, archive.text
    archived_registry = _post_registry(
        ALPHA_PROJECT, ALPHA_ANALYST, _account_registry(alpha)
    )
    assert archived_registry.status_code == 409
    assert archived_registry.json()["error"]["code"] == "PROJECT_ARCHIVED"
    archived_plan = _post_plan(
        ALPHA_PROJECT,
        ALPHA_ANALYST,
        alpha["version"]["id"],
        [alpha_accounts.json()["id"]],
    )
    assert archived_plan.status_code == 409
    assert archived_plan.json()["error"]["code"] == "PROJECT_ARCHIVED"


# ------------------------------------------------------- RF-P06 corrections

def test_rf_p06_01_transform_relationship_is_held_not_resolved(monkeypatch, seeded_database_url):
    fixture = _build_alpha_fixture(monkeypatch, seeded_database_url)
    dispositions = []
    for item in fixture["version"]["fields"]:
        entry = {
            "target_field": item["target_field"],
            "disposition": item["disposition"],
            "source_field": item["source_field"],
        }
        if item["target_field"] == "people.organization_id":
            entry["disposition"] = "TRANSFORM"
            entry["source_field"] = "crm_source_contacts.account_id"
            entry["transform"] = "trim"
        dispositions.append(entry)
    edited = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{fixture['version']['mapping_set_id']}/versions",
        headers={HEADER: ALPHA_ANALYST},
        json={"expected_parent_version_id": fixture["version"]["id"], "dispositions": dispositions},
    )
    assert edited.status_code == 201, edited.text
    account_registry = _post_registry(ALPHA_PROJECT, ALPHA_ANALYST, _account_registry(fixture))
    contact_registry = _post_registry(ALPHA_PROJECT, ALPHA_ANALYST, _contact_registry(fixture))
    assert account_registry.status_code == 201 and contact_registry.status_code == 201
    plan = _post_plan(
        ALPHA_PROJECT,
        ALPHA_ANALYST,
        edited.json()["id"],
        [account_registry.json()["id"], contact_registry.json()["id"]],
    )
    assert plan.status_code == 201, plan.text
    body = plan.json()
    assert body["status"] == "BLOCKED_UNRESOLVED"
    assert body["artifact"]["relations"] == []
    assert any(
        item["exception_type"] == "UNSUPPORTED_RELATIONSHIP_SEMANTIC"
        for item in body["artifact"]["exceptions"]
    )


def test_rf_p06_02_missing_mandatory_reference_component_is_held(monkeypatch, seeded_database_url):
    contacts = [
        {
            "contact_id": "C01",
            "account_id": None,
            "email": "alpha@example.test",
            "created_on": "2025-03-01",
        },
        CONTACT_ROWS[1],
    ]
    fixture = _build_alpha_fixture(
        monkeypatch, seeded_database_url, contacts=contacts, suffix="rf0602"
    )
    account_registry = _post_registry(
        ALPHA_PROJECT, ALPHA_ANALYST, _account_registry(fixture)
    )
    contact_registry = _post_registry(
        ALPHA_PROJECT, ALPHA_ANALYST, _contact_registry(fixture)
    )
    assert account_registry.status_code == 201 and contact_registry.status_code == 201
    plan = _post_plan(
        ALPHA_PROJECT,
        ALPHA_ANALYST,
        fixture["version"]["id"],
        [account_registry.json()["id"], contact_registry.json()["id"]],
    )
    assert plan.status_code == 201, plan.text
    body = plan.json()
    assert body["status"] == "BLOCKED_UNRESOLVED"
    orphan_exceptions = [
        item
        for item in body["artifact"]["exceptions"]
        if item["exception_type"] == "ORPHAN_REFERENCE"
    ]
    assert any(
        item["detail"].get("reason") == "MISSING_MANDATORY_REFERENCE_COMPONENT"
        for item in orphan_exceptions
    )
    assert all(
        item["status"] != "OPTIONAL_NULL"
        for item in body["artifact"].get("relations", [])
    )


def test_rf_p06_04_same_connection_different_source_schema_revision_is_rejected(
    monkeypatch, seeded_database_url
):
    fixture = _build_alpha_fixture(monkeypatch, seeded_database_url)
    connection_id = fixture["dataset"]["connection_id"]
    second_schema = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/connections/{connection_id}/schema-snapshots",
        headers={HEADER: ALPHA_ANALYST},
        json={"options": {}},
    )
    assert second_schema.status_code == 201, second_schema.text
    mapping = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "source_schema_snapshot_id": second_schema.json()["id"],
            "target_schema_snapshot_id": fixture["target"]["id"],
        },
    )
    assert mapping.status_code == 201, mapping.text
    account_registry = _post_registry(
        ALPHA_PROJECT, ALPHA_ANALYST, _account_registry(fixture)
    )
    contact_registry = _post_registry(
        ALPHA_PROJECT, ALPHA_ANALYST, _contact_registry(fixture)
    )
    assert account_registry.status_code == 201 and contact_registry.status_code == 201
    plan = _post_plan(
        ALPHA_PROJECT,
        ALPHA_ANALYST,
        mapping.json()["id"],
        [account_registry.json()["id"], contact_registry.json()["id"]],
    )
    assert plan.status_code == 422, plan.text
    assert plan.json()["error"]["code"] == "IDENTITY_REGISTRY_SOURCE_SCHEMA_MISMATCH"


def test_rf_p06_05_same_tenant_different_project_denied(monkeypatch, seeded_database_url):
    _enable(monkeypatch, seeded_database_url)
    fixture = _build_alpha_fixture(monkeypatch, seeded_database_url)
    registry = _post_registry(ALPHA_PROJECT, ALPHA_ANALYST, _account_registry(fixture))
    assert registry.status_code == 201, registry.text
    project2 = client.post(
        f"/api/v1/projects",
        headers={HEADER: ALPHA_ANALYST},
        json={"external_id": "alpha-p06-rf05", "name": "Alpha P06 RF05"},
    )
    assert project2.status_code == 201, project2.text
    project2_id = project2.json()["id"]
    read_response = client.get(
        f"/api/v1/projects/{project2_id}/identity-registries/{registry.json()['id']}",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert read_response.status_code in (403, 404)
    list_response = client.get(
        f"/api/v1/projects/{project2_id}/identity-registries",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert list_response.status_code in (403, 404, 200)
    if list_response.status_code == 200:
        assert all(item["id"] != registry.json()["id"] for item in list_response.json()["items"])


def test_rf_p06_05_same_project_different_source_denied(monkeypatch, seeded_database_url):
    fixture = _build_alpha_fixture(monkeypatch, seeded_database_url)
    first_registry = _post_registry(
        ALPHA_PROJECT, ALPHA_ANALYST, _account_registry(fixture)
    )
    assert first_registry.status_code == 201, first_registry.text
    second_dataset = _source_dataset(
        monkeypatch,
        seeded_database_url,
        project_id=ALPHA_PROJECT,
        tenant_id=ALPHA_TENANT,
        subject=ALPHA_ANALYST,
        membership_id=ALPHA_ANALYST_MEMBERSHIP,
        suffix="rf0605-source2",
        accounts=ACCOUNT_ROWS,
        contacts=CONTACT_ROWS[:2],
    )
    second_registry_payload = {
        "source_snapshot_id": second_dataset["snapshot_id"],
        "source_schema_snapshot_id": second_dataset["schema_snapshot_id"],
        "source_object": "crm_source_accounts",
        "target_schema_snapshot_id": fixture["target"]["id"],
        "target_entity": "organizations",
        "key_definition": [{"source_column": "account_id", "target_column": "id", "type": "text"}],
    }
    second_registry = _post_registry(ALPHA_PROJECT, ALPHA_ANALYST, second_registry_payload)
    assert second_registry.status_code == 201, second_registry.text
    plan = _post_plan(
        ALPHA_PROJECT,
        ALPHA_ANALYST,
        fixture["version"]["id"],
        [first_registry.json()["id"], second_registry.json()["id"]],
    )
    assert plan.status_code == 422, plan.text
    assert plan.json()["error"]["code"] == "IDENTITY_REGISTRY_SOURCE_CONNECTION_MISMATCH"
