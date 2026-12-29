from __future__ import annotations

import json
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.discovery.schema import normalize_discovered_schema, normalized_schema_hash
from app.main import app
from app.simulation.engine import canonical_package_hash
from app.transformation.engine import canonical_json, sha256_json
from test_p04_mapping import (
    ALPHA_ANALYST,
    ALPHA_ANALYST_MEMBERSHIP,
    ALPHA_PROJECT,
    ALPHA_REVIEWER,
    ALPHA_TENANT,
    BETA_ANALYST,
    HEADER,
    _enable,
)

client = TestClient(app)
P03_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "p03"
P08_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "p08"


def _post_connection(subject: str, name: str, connector_type: str, direction: str, config: dict, secret_ref: str | None = None):
    payload = {
        "name": name,
        "connector_type": connector_type,
        "direction": direction,
        "config": config,
    }
    if secret_ref:
        payload["secret_ref"] = secret_ref
    return client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/connections",
        headers={HEADER: subject},
        json=payload,
    )


def _discover_and_acquire(monkeypatch, database_url: str, name: str, fixture_dir: Path, fixture_file: str) -> dict:
    monkeypatch.setenv("P02_FIXTURE_DIR", str(fixture_dir))
    connection = _post_connection(
        ALPHA_ANALYST,
        name,
        "CSV",
        "SOURCE",
        {"fixture": fixture_file},
    )
    assert connection.status_code == 201, connection.text
    connection_id = connection.json()["id"]
    schema = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/connections/{connection_id}/schema-snapshots",
        headers={HEADER: ALPHA_ANALYST},
        json={"options": {}},
    )
    assert schema.status_code == 201, schema.text
    job = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/connections/{connection_id}/acquisitions",
        headers={HEADER: ALPHA_ANALYST},
        json={"options": {}},
    )
    assert job.status_code == 202, job.text
    run = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/acquisitions/{job.json()['id']}/run",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert run.status_code == 200, run.text
    snapshot_id = run.json()["snapshot_id"]
    assert snapshot_id is not None
    with psycopg.connect(database_url) as db:
        rows = db.execute(
            """
            SELECT object_name, row_index, row_data FROM snapshot_rows
            WHERE tenant_id = %s AND project_id = %s AND snapshot_id = %s
            ORDER BY object_name, row_index
            """,
            (ALPHA_TENANT, ALPHA_PROJECT, snapshot_id),
        ).fetchall()
    return {
        "connection_id": connection_id,
        "schema": schema.json(),
        "object": schema.json()["normalized_schema"]["objects"][0],
        "rows": [(str(row[0]), int(row[1]), row[2]) for row in rows],
    }


def _combined_source(
    monkeypatch,
    database_url: str,
    *,
    files: list[tuple[str, Path, str]],
    overrides: dict[str, list[dict]] | None = None,
    extra_rows: list[tuple[str, int, dict]] | None = None,
) -> dict:
    parts = [
        _discover_and_acquire(monkeypatch, database_url, name, fixture_dir, fixture_file)
        for name, fixture_dir, fixture_file in files
    ]
    objects = [part["object"] for part in parts]
    normalized = normalize_discovered_schema(
        {"objects": objects}, connector_type="CSV", direction="SOURCE"
    )
    schema_hash = normalized_schema_hash(normalized)
    connection_id = parts[0]["connection_id"]
    selected_objects = sorted({object_name for part in parts for object_name, _i, _r in part["rows"]})
    all_rows: list[tuple[str, int, dict]] = []
    for part in parts:
        for object_name, row_index, row_data in part["rows"]:
            if overrides and object_name in overrides:
                continue
            all_rows.append((object_name, row_index, row_data))
    if overrides:
        for object_name, rows in overrides.items():
            for index, row in enumerate(rows, start=1):
                all_rows.append((object_name, index, row))
    if extra_rows:
        all_rows.extend(extra_rows)
    content_hash = sha256_json(
        {
            "objects": {
                object_name: [row for obj, _i, row in all_rows if obj == object_name]
                for object_name in sorted({obj for obj, _i, _r in all_rows})
            }
        }
    )
    manifest_sha256 = sha256_json(
        {
            "connector_type": "CSV",
            "selected_objects": selected_objects,
            "row_count": len(all_rows),
        }
    )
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
                ALPHA_TENANT,
                ALPHA_PROJECT,
                connection_id,
                normalized["registry_version"],
                schema_hash,
                json.dumps(normalized),
                json.dumps({"connector_type": "CSV"}),
                ALPHA_ANALYST_MEMBERSHIP,
            ),
        ).fetchone()
        next_version = db.execute(
            """
            SELECT COALESCE(MAX(version), 0) + 1 FROM connector_snapshots
            WHERE tenant_id = %s AND project_id = %s AND connection_id = %s
            """,
            (ALPHA_TENANT, ALPHA_PROJECT, connection_id),
        ).fetchone()[0]
        snapshot_row = db.execute(
            """
            INSERT INTO connector_snapshots (
                tenant_id, project_id, connection_id, version, connector_type,
                direction, source_identity, selected_objects, captured_at, manifest,
                schema_hash, content_hash, manifest_sha256, row_count,
                created_by_membership_id
            )
            VALUES (%s, %s, %s, %s, 'CSV', 'SOURCE', '{}'::jsonb, %s, now(),
                    '{}'::jsonb, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                ALPHA_TENANT,
                ALPHA_PROJECT,
                connection_id,
                next_version,
                json.dumps(selected_objects),
                schema_hash,
                content_hash,
                manifest_sha256,
                len(all_rows),
                ALPHA_ANALYST_MEMBERSHIP,
            ),
        ).fetchone()
        snapshot_id = snapshot_row[0]
        for object_name, row_index, row_data in all_rows:
            db.execute(
                """
                INSERT INTO snapshot_rows (
                    tenant_id, project_id, snapshot_id, object_name, row_index, row_data
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    ALPHA_TENANT,
                    ALPHA_PROJECT,
                    snapshot_id,
                    object_name,
                    row_index,
                    json.dumps(row_data),
                ),
            )
    return {
        "schema_snapshot_id": str(schema_row[0]),
        "snapshot_id": str(snapshot_id),
        "connection_id": connection_id,
        "objects": normalized["objects"],
        "rows": all_rows,
    }


def _target_objects(domain: str) -> list[dict]:
    if domain == "crm":
        return [
            {
                "name": "organizations",
                "schema": "public",
                "table": "organizations",
                "columns": [
                    {"name": "id", "type": "text", "nullable": False, "primary_key": True},
                    {"name": "organization_name", "type": "text", "nullable": False, "primary_key": False},
                    {"name": "created_at", "type": "date", "nullable": False, "primary_key": False},
                ],
                "primary_key": ["id"],
                "unique_keys": [],
                "foreign_keys": [],
                "check_constraints": [],
            },
            {
                "name": "people",
                "schema": "public",
                "table": "people",
                "columns": [
                    {"name": "id", "type": "text", "nullable": False, "primary_key": True},
                    {"name": "organization_id", "type": "text", "nullable": False, "primary_key": False},
                    {"name": "email_address", "type": "text", "nullable": False, "primary_key": False},
                    {"name": "created_at", "type": "date", "nullable": False, "primary_key": False},
                ],
                "primary_key": ["id"],
                "unique_keys": [],
                "foreign_keys": [
                    {
                        "name": "people_organization_fk",
                        "columns": ["organization_id"],
                        "ref_schema": None,
                        "ref_table": "organizations",
                        "ref_columns": ["id"],
                    }
                ],
                "check_constraints": [],
            },
        ]
    return [
        {
            "name": "students",
            "schema": "public",
            "table": "students",
            "columns": [
                {"name": "id", "type": "text", "nullable": False, "primary_key": True},
                {"name": "name", "type": "text", "nullable": False, "primary_key": False},
                {"name": "start_date", "type": "date", "nullable": False, "primary_key": False},
            ],
            "primary_key": ["id"],
            "unique_keys": [],
            "foreign_keys": [],
            "check_constraints": [],
        },
        {
            "name": "registrations",
            "schema": "public",
            "table": "registrations",
            "columns": [
                {"name": "id", "type": "text", "nullable": False, "primary_key": True},
                {"name": "student_id", "type": "text", "nullable": False, "primary_key": False},
                {"name": "course_id", "type": "text", "nullable": False, "primary_key": False},
            ],
            "primary_key": ["id"],
            "unique_keys": [],
            "foreign_keys": [
                {
                    "name": "registrations_student_fk",
                    "columns": ["student_id"],
                    "ref_schema": None,
                    "ref_table": "students",
                    "ref_columns": ["id"],
                }
            ],
            "check_constraints": [],
        },
    ]


def _insert_target(database_url: str, domain: str, suffix: str) -> dict:
    connection = _post_connection(
        ALPHA_ANALYST,
        f"p08-target-{domain}-{suffix}",
        "POSTGRESQL",
        "DESTINATION",
        {
            "host": "127.0.0.1",
            "port": 5432,
            "database": f"p08_{domain}_target",
            "username": "p26_ro",
            "sslmode": "disable",
        },
        secret_ref="env:P03_SECRET_TEST",
    )
    assert connection.status_code == 201, connection.text
    connection_id = connection.json()["id"]
    normalized = normalize_discovered_schema(
        {
            "connector_type": "POSTGRESQL",
            "source_identity": {
                "connector_type": "POSTGRESQL",
                "database": f"p08_{domain}_target",
            },
            "objects": _target_objects(domain),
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
                ALPHA_TENANT,
                ALPHA_PROJECT,
                connection_id,
                normalized["registry_version"],
                schema_hash,
                json.dumps(normalized),
                json.dumps({"connector_type": "POSTGRESQL"}),
                ALPHA_ANALYST_MEMBERSHIP,
            ),
        ).fetchone()
    return {
        "id": str(row[0]),
        "connection_id": connection_id,
        "normalized_schema": normalized,
        "schema_hash": schema_hash,
    }


CRM_DISPOSITIONS = {
    "organizations.id": ("AUTO_DIRECT", "crm_source_accounts.account_id", None),
    "organizations.organization_name": ("TRANSFORM", "crm_source_accounts.name", "trim"),
    "organizations.created_at": ("TRANSFORM", "crm_source_accounts.created_on", "parse_date"),
    "people.id": ("AUTO_DIRECT", "crm_source_contacts.contact_id", None),
    "people.organization_id": ("AUTO_DIRECT", "crm_source_contacts.account_id", None),
    "people.email_address": ("TRANSFORM", "crm_source_contacts.email", "trim"),
    "people.created_at": ("TRANSFORM", "crm_source_contacts.created_on", "parse_date"),
}
ACADEMIC_DISPOSITIONS = {
    "students.id": ("AUTO_DIRECT", "academic_source_students.learner_code", None),
    "students.name": ("TRANSFORM", "academic_source_students.display_name", "trim"),
    "students.start_date": ("TRANSFORM", "academic_source_students.joined_on", "parse_date"),
    "registrations.id": ("AUTO_DIRECT", "academic_source_enrolments.enrolment_code", None),
    "registrations.student_id": ("AUTO_DIRECT", "academic_source_enrolments.learner_code", None),
    "registrations.course_id": ("TRANSFORM", "academic_source_enrolments.course_code", "trim"),
}
REGISTRIES = {
    "crm": [
        ("crm_source_accounts", "organizations", "account_id", "id"),
        ("crm_source_contacts", "people", "contact_id", "id"),
    ],
    "academic": [
        ("academic_source_students", "students", "learner_code", "id"),
        ("academic_source_enrolments", "registrations", "enrolment_code", "id"),
    ],
}


def _build_mapping(project_id: str, source_schema_id: str, target_schema_id: str):
    response = client.post(
        f"/api/v1/projects/{project_id}/mapping-sets",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "source_schema_snapshot_id": source_schema_id,
            "target_schema_snapshot_id": target_schema_id,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _edit_mapping(project_id: str, version: dict, dispositions_map: dict):
    dispositions = []
    for field in version["fields"]:
        target_field = field["target_field"]
        disposition, source_field, transform = dispositions_map[target_field]
        entry = {
            "target_field": target_field,
            "disposition": disposition,
            "source_field": source_field,
        }
        if transform:
            entry["transform"] = transform
        dispositions.append(entry)
    response = client.post(
        f"/api/v1/projects/{project_id}/mapping-sets/{version['mapping_set_id']}/versions",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "expected_parent_version_id": version["id"],
            "dispositions": dispositions,
        },
    )
    assert response.status_code == 201, response.text
    return response.json(), dispositions


def _approve_mapping(project_id: str, version_id: str, artifact_sha256: str):
    response = client.post(
        f"/api/v1/projects/{project_id}/mapping-versions/{version_id}/approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "APPROVED",
            "reason": "P08 synthetic mapping approval",
            "expected_artifact_sha256": artifact_sha256,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_registry(project_id: str, source: dict, target: dict, source_object: str, target_entity: str, source_column: str, target_column: str):
    response = client.post(
        f"/api/v1/projects/{project_id}/identity-registries",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "source_snapshot_id": source["snapshot_id"],
            "source_schema_snapshot_id": source["schema_snapshot_id"],
            "source_object": source_object,
            "target_schema_snapshot_id": target["id"],
            "target_entity": target_entity,
            "key_definition": [
                {
                    "source_column": source_column,
                    "target_column": target_column,
                    "type": "text",
                }
            ],
            "alternate_keys": [],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_plan(project_id: str, version_id: str, registry_ids: list[str]):
    response = client.post(
        f"/api/v1/projects/{project_id}/relationship-plans",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "mapping_version_id": version_id,
            "identity_registry_ids": registry_ids,
            "cycle_strategy": "REJECT",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_fixture(
    monkeypatch,
    database_url: str,
    *,
    domain: str,
    suffix: str,
    fixture_dir: Path | None = None,
    overrides: dict[str, list[dict]] | None = None,
    extra_rows: list[tuple[str, int, dict]] | None = None,
    edit_mapping: bool = True,
    approve_mapping: bool = True,
) -> dict:
    _enable(monkeypatch, database_url)
    if domain == "crm":
        files = [
            (f"p08-{suffix}-accounts", fixture_dir or P08_FIXTURES, "crm_source_accounts.csv"),
            (f"p08-{suffix}-contacts", fixture_dir or P08_FIXTURES, "crm_source_contacts.csv"),
        ]
        dispositions_map = CRM_DISPOSITIONS
    else:
        files = [
            (f"p08-{suffix}-students", fixture_dir or P08_FIXTURES, "academic_source_students.csv"),
            (f"p08-{suffix}-enrolments", fixture_dir or P08_FIXTURES, "academic_source_enrolments.csv"),
        ]
        dispositions_map = ACADEMIC_DISPOSITIONS
    source = _combined_source(
        monkeypatch,
        database_url,
        files=files,
        overrides=overrides,
        extra_rows=extra_rows,
    )
    target = _insert_target(database_url, domain, suffix)
    version_v1 = _build_mapping(ALPHA_PROJECT, source["schema_snapshot_id"], target["id"])
    version = version_v1
    dispositions: list[dict] = []
    if edit_mapping:
        version, dispositions = _edit_mapping(ALPHA_PROJECT, version_v1, dispositions_map)
    if approve_mapping:
        _approve_mapping(ALPHA_PROJECT, version["id"], version["artifact_sha256"])
    registries = [
        _create_registry(
            ALPHA_PROJECT,
            source,
            target,
            source_object,
            target_entity,
            source_column,
            target_column,
        )
        for source_object, target_entity, source_column, target_column in REGISTRIES[domain]
    ]
    plan = _create_plan(
        ALPHA_PROJECT,
        version["id"],
        [item["id"] for item in registries],
    )
    return {
        "domain": domain,
        "source": source,
        "target": target,
        "version": version,
        "dispositions": dispositions,
        "registries": registries,
        "plan": plan,
    }


def _create_simulation(fixture: dict, *, excluded_rows: list[dict] | None = None, subject: str = ALPHA_ANALYST):
    response = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations",
        headers={HEADER: subject},
        json={
            "mapping_version_id": fixture["version"]["id"],
            "source_snapshot_id": fixture["source"]["snapshot_id"],
            "source_schema_snapshot_id": fixture["source"]["schema_snapshot_id"],
            "target_schema_snapshot_id": fixture["target"]["id"],
            "relationship_plan_id": fixture["plan"]["id"],
            "transform_parameters": {},
            "enum_lookups": {},
            "excluded_rows": excluded_rows or [],
        },
    )
    return response


def _signoff_and_export(simulation: dict):
    signoff = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/signoffs",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "APPROVED",
            "reason": "P08 synthetic reviewer signoff",
            "expected_package_sha256": simulation["package_sha256"],
        },
    )
    assert signoff.status_code == 201, signoff.text
    export = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/exports",
        headers={HEADER: ALPHA_REVIEWER},
        json={"expected_package_sha256": simulation["package_sha256"]},
    )
    assert export.status_code == 201, export.text
    return signoff.json(), export.json()


# ------------------------------------------------------- V08-01 / V08-03 / V08-05


def test_v08_01_v08_03_v08_05_end_to_end_ready_export_for_crm_and_second_domain(
    monkeypatch, seeded_database_url
):
    for domain in ("crm", "academic"):
        fixture = _create_fixture(
            monkeypatch, seeded_database_url, domain=domain, suffix=f"e2e-{domain}"
        )
        assert fixture["plan"]["status"] == "ORDERED_PLAN_READY"
        with psycopg.connect(seeded_database_url) as db:
            before = {
                "connector_snapshots": db.execute("SELECT count(*) FROM connector_snapshots").fetchone()[0],
                "connector_connections": db.execute("SELECT count(*) FROM connector_connections").fetchone()[0],
                "schema_snapshots": db.execute("SELECT count(*) FROM schema_snapshots").fetchone()[0],
            }
        response = _create_simulation(fixture)
        assert response.status_code == 201, response.text
        simulation = response.json()
        assert simulation["status"] == "READY_FOR_APPROVAL", simulation["readiness"]
        assert simulation["readiness"]["blockers"] == []
        assert simulation["summary"]["zero_destination_writes"] is True
        assert simulation["zero_write"]["destination_writes_observed"] == 0
        assert simulation["zero_write"]["no_destination_write"] is True
        assert simulation["migration_execution_authorized"] is False
        assert simulation["execution_authorization"]["migration_execution_authorized"] is False
        assert simulation["execution_authorization"]["production_authorized"] is False

        accounting = simulation["accounting"]
        assert accounting["reconciled"] is True
        assert accounting["unexplained_rows"] == 0
        assert (
            accounting["selected_source_rows"]
            == accounting["transformed"]
            + accounting["held"]
            + accounting["rejected"]
            + accounting["excluded"]
        )
        assert accounting["transformed"] == accounting["selected_source_rows"]

        # Manifest and row hashes.
        manifest = simulation["manifest"]
        assert manifest["files"]
        for entry in manifest["files"]:
            assert len(entry["sha256"]) == 64
            assert entry["bytes"] >= 0
        assert len(manifest["row_manifest"]) == accounting["transformed"]

        # Reviewer masked evidence and known limitations.
        masked_blob = canonical_json(simulation["masked_row_evidence"])
        assert "alpha@example.test" not in masked_blob if domain == "crm" else True
        assert "beta@example.test" not in masked_blob if domain == "crm" else True
        assert simulation["known_limitations"]
        assert "exclusions" in simulation

        # Penalty-free zero write observation: no operational metadata increased.
        with psycopg.connect(seeded_database_url) as db:
            after = {
                "connector_snapshots": db.execute("SELECT count(*) FROM connector_snapshots").fetchone()[0],
                "connector_connections": db.execute("SELECT count(*) FROM connector_connections").fetchone()[0],
                "schema_snapshots": db.execute("SELECT count(*) FROM schema_snapshots").fetchone()[0],
            }
            write_audit = db.execute(
                """
                SELECT count(*) FROM audit_events
                WHERE action ILIKE '%DESTINATION_WRITE%' OR action ILIKE '%MIGRATION_EXECUTED%'
                """
            ).fetchone()[0]
        assert before == after
        assert write_audit == 0

        # Signoff and export restrictions.
        analyst_signoff = client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/signoffs",
            headers={HEADER: ALPHA_ANALYST},
            json={
                "decision": "APPROVED",
                "reason": "not allowed",
                "expected_package_sha256": simulation["package_sha256"],
            },
        )
        assert analyst_signoff.status_code == 403
        tampered = client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/signoffs",
            headers={HEADER: ALPHA_REVIEWER},
            json={
                "decision": "APPROVED",
                "reason": "tampered checksum",
                "expected_package_sha256": "0" * 64,
            },
        )
        assert tampered.status_code == 409
        assert tampered.json()["error"]["code"] == "PACKAGE_CHECKSUM_MISMATCH"

        signoff, export = _signoff_and_export(simulation)
        assert signoff["signoff_status"] == "SIGNED_OFF_VALID", signoff
        assert signoff["signoff"]["decision"] == "APPROVED"
        assert signoff["signoff"]["package_sha256"] == simulation["package_sha256"]
        export_manifest = export["export_manifest"]
        assert export["row_count"] == accounting["transformed"]
        assert export_manifest["exports_only_transformed_eligible"] is True
        assert len(export_manifest["staging_rows"]) == export["row_count"]
        for row in export_manifest["staging_rows"]:
            assert row["destination_row"]
            assert row["source_key"]
            assert len(row["source_key_sha256"]) == 64
            assert row["mapping_version_id"] == fixture["version"]["id"]
            assert row["mapping_artifact_sha256"] == fixture["version"]["artifact_sha256"]
            assert row["source_snapshot_id"] == fixture["source"]["snapshot_id"]
            assert row["transformation_run_id"] == simulation["transformation_run_id"]
            assert row["engine_version"]
            assert row["rules_version"]
            assert len(row["row_hash"]) == 64
        assert export_manifest["execution_authorization"]["migration_execution_authorized"] is False
        assert export_manifest["migration_execution_authorized"] is False
        assert export_manifest["zero_write"]["destination_writes_observed"] == 0
        assert len(export_manifest["export_sha256"]) == 64

        # Analyst cannot export. Wrong checksum is rejected.
        analyst_export = client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/exports",
            headers={HEADER: ALPHA_ANALYST},
            json={"expected_package_sha256": simulation["package_sha256"]},
        )
        assert analyst_export.status_code == 403
        tamper_export = client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/exports",
            headers={HEADER: ALPHA_REVIEWER},
            json={"expected_package_sha256": "f" * 64},
        )
        assert tamper_export.status_code == 409
        assert tamper_export.json()["error"]["code"] == "PACKAGE_CHECKSUM_MISMATCH"

        # Export is recorded and cannot execute migration.
        exports = client.get(
            f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/exports",
            headers={HEADER: ALPHA_REVIEWER},
        )
        assert exports.status_code == 200
        assert exports.json()["total"] == 1

        # RF-P08-02: export listing and retrieval are reviewer-only too.
        analyst_list = client.get(
            f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/exports",
            headers={HEADER: ALPHA_ANALYST},
        )
        assert analyst_list.status_code == 403
        assert analyst_list.json()["error"]["code"] == "ROLE_NOT_ALLOWED"
        analyst_get = client.get(
            f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/exports/{export['id']}",
            headers={HEADER: ALPHA_ANALYST},
        )
        assert analyst_get.status_code == 403
        assert analyst_get.json()["error"]["code"] == "ROLE_NOT_ALLOWED"
        reviewer_get = client.get(
            f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/exports/{export['id']}",
            headers={HEADER: ALPHA_REVIEWER},
        )
        assert reviewer_get.status_code == 200
        assert reviewer_get.json()["export_sha256"] == export["export_sha256"]
        beta_list = client.get(
            f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/exports",
            headers={HEADER: BETA_ANALYST},
        )
        assert beta_list.status_code in (403, 404)
        with psycopg.connect(seeded_database_url) as db:
            denied_audit = db.execute(
                "SELECT count(*) FROM audit_events WHERE action = 'PROJECT_ACTION_DENIED' "
                "AND metadata->>'attempted_action' = 'SIMULATION_EXPORT_READ'"
                "AND metadata->>'reason_code' = 'ROLE_NOT_ALLOWED'"
            ).fetchone()[0]
            read_audit = db.execute(
                "SELECT count(*) FROM audit_events WHERE action = 'SIMULATION_EXPORT_READ'"
            ).fetchone()[0]
        assert denied_audit >= 1
        assert read_audit >= 1
        execute = client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/execute",
            headers={HEADER: ALPHA_REVIEWER},
            json={},
        )
        assert execute.status_code == 404
        with psycopg.connect(seeded_database_url) as db:
            audit_metadata = db.execute(
                "SELECT metadata FROM audit_events WHERE action = 'SIMULATION_EXPORTED' "
                "ORDER BY created_at DESC LIMIT 1"
            ).fetchone()[0]
        assert audit_metadata["migration_execution_authorized"] is False
        assert audit_metadata["package_sha256"] == simulation["package_sha256"]
        assert audit_metadata["export_sha256"] == export["export_sha256"]

        # Cross-tenant isolation for simulation evidence.
        cross = client.get(
            f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}",
            headers={HEADER: BETA_ANALYST},
        )
        assert cross.status_code in (403, 404)


# ------------------------------------------------------- V08-02 readiness gate


def test_v08_02_blocked_fixture_unresolved_relationship_blocks_ready_and_signoff(
    monkeypatch, seeded_database_url
):
    fixture = _create_fixture(
        monkeypatch,
        seeded_database_url,
        domain="academic",
        suffix="blocked-academic",
        fixture_dir=P03_FIXTURES,
    )
    # Existing academic fixture contains enrolment E03 -> unknown learner L99.
    assert fixture["plan"]["status"] != "ORDERED_PLAN_READY"
    response = _create_simulation(fixture)
    assert response.status_code == 201, response.text
    simulation = response.json()
    assert simulation["status"] == "BLOCKED"
    assert simulation["stored_status"] == "BLOCKED"
    codes = simulation["readiness"]["blocker_codes"]
    assert "UNRESOLVED_RELATIONSHIP" in codes
    assert simulation["readiness"]["blockers"]
    signoff = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/signoffs",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "APPROVED",
            "reason": "blocked fixture must not be approved",
            "expected_package_sha256": simulation["package_sha256"],
        },
    )
    assert signoff.status_code == 409
    assert signoff.json()["error"]["code"] == "SIMULATION_NOT_READY"
    export = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/exports",
        headers={HEADER: ALPHA_REVIEWER},
        json={"expected_package_sha256": simulation["package_sha256"]},
    )
    assert export.status_code == 409
    assert export.json()["error"]["code"] == "SIMULATION_NOT_READY"


def test_v08_02_invalid_row_blocks_until_approved_exclusion(monkeypatch, seeded_database_url):
    fixture = _create_fixture(
        monkeypatch,
        seeded_database_url,
        domain="crm",
        suffix="invalid-row",
        overrides={
            "crm_source_contacts": [
                {
                    "contact_id": "C01",
                    "account_id": "A01",
                    "email": "alpha@example.test",
                    "created_on": "not-a-date",
                },
                {
                    "contact_id": "C02",
                    "account_id": "A02",
                    "email": "beta@example.test",
                    "created_on": "2025-03-02",
                },
            ]
        },
    )
    blocked = _create_simulation(fixture)
    assert blocked.status_code == 201, blocked.text
    body = blocked.json()
    assert body["status"] == "BLOCKED"
    assert "INVALID_ROWS_WITHOUT_APPROVED_EXCLUSION" in body["readiness"]["blocker_codes"]
    assert body["accounting"]["rejected"] >= 1

    excluded = _create_simulation(
        fixture,
        excluded_rows=[
            {
                "source_object": "crm_source_contacts",
                "source_row_index": 1,
                "reason": "Approved synthetic exclusion for invalid date",
            }
        ],
    )
    assert excluded.status_code == 201, excluded.text
    excluded_body = excluded.json()
    # RF-P08-01: a proposed exclusion alone must not satisfy readiness.
    assert excluded_body["status"] == "BLOCKED", excluded_body["readiness"]
    assert "EXCLUSION_APPROVAL_REQUIRED" in excluded_body["readiness"]["blocker_codes"]
    assert excluded_body["accounting"]["excluded"] == 1
    assert excluded_body["accounting"]["rejected"] == 0
    assert excluded_body["accounting"]["reconciled"] is True
    assert len(excluded_body["exclusions"]) == 1
    assert (
        excluded_body["exclusions"][0]["source_row_index"] == 1
        and "Approved synthetic exclusion" in (excluded_body["exclusions"][0]["reason"] or "")
    )
    exclusion_state = excluded_body["exclusion_approval"]
    assert exclusion_state["status"] == "NOT_SUBMITTED"
    assert exclusion_state["approved"] is False
    assert exclusion_state["required"] is True
    assert len(exclusion_state["exclusion_set_sha256"]) == 64
    # Signoff is blocked until the reviewer approves the exact exclusion set.
    blocked_signoff = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{excluded_body['id']}/signoffs",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "APPROVED",
            "reason": "proposed exclusion must not satisfy readiness",
            "expected_package_sha256": excluded_body["package_sha256"],
        },
    )
    assert blocked_signoff.status_code == 409
    assert blocked_signoff.json()["error"]["code"] == "SIMULATION_NOT_READY"
    # Analyst cannot approve exclusions.
    analyst_approval = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{excluded_body['id']}/exclusion-approvals",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "decision": "APPROVED",
            "reason": "analyst cannot approve own proposals",
            "expected_package_sha256": excluded_body["package_sha256"],
            "expected_exclusion_set_sha256": exclusion_state["exclusion_set_sha256"],
        },
    )
    assert analyst_approval.status_code == 403
    # Wrong exclusion set digest or package digest is rejected.
    wrong_set = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{excluded_body['id']}/exclusion-approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "APPROVED",
            "reason": "wrong set digest",
            "expected_package_sha256": excluded_body["package_sha256"],
            "expected_exclusion_set_sha256": "0" * 64,
        },
    )
    assert wrong_set.status_code == 409
    assert wrong_set.json()["error"]["code"] == "EXCLUSION_SET_MISMATCH"
    wrong_package = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{excluded_body['id']}/exclusion-approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "APPROVED",
            "reason": "wrong package digest",
            "expected_package_sha256": "1" * 64,
            "expected_exclusion_set_sha256": exclusion_state["exclusion_set_sha256"],
        },
    )
    assert wrong_package.status_code == 409
    assert wrong_package.json()["error"]["code"] == "PACKAGE_CHECKSUM_MISMATCH"
    # Reviewer approval bound to the exact package and exclusion set unblocks readiness.
    approval = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{excluded_body['id']}/exclusion-approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "APPROVED",
            "reason": "P08 synthetic exclusion approval",
            "expected_package_sha256": excluded_body["package_sha256"],
            "expected_exclusion_set_sha256": exclusion_state["exclusion_set_sha256"],
        },
    )
    assert approval.status_code == 201, approval.text
    approval_body = approval.json()
    assert approval_body["status"] == "APPROVED_VALID"
    assert approval_body["approved"] is True
    assert approval_body["valid"] is True
    assert approval_body["approval"]["package_sha256"] == excluded_body["package_sha256"]
    assert approval_body["approval"]["exclusion_set_sha256"] == exclusion_state["exclusion_set_sha256"]
    assert approval_body["approval"]["exclusions"][0]["reason"] == (
        excluded_body["exclusions"][0]["reason"]
    )
    readiness = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{excluded_body['id']}/readiness",
        headers={HEADER: ALPHA_REVIEWER},
    )
    assert readiness.status_code == 200
    assert readiness.json()["status"] == "READY_FOR_APPROVAL", readiness.json()
    assert readiness.json()["exclusion_approval"]["status"] == "APPROVED_VALID"
    # Only eligible transformed rows can be exported.
    assert all(
        not (
            row["source_object"] == "crm_source_contacts"
            and row["source_row_index"] == 1
        )
        for row in excluded_body["manifest"]["row_manifest"]
    )
    signoff, export = _signoff_and_export(excluded_body)
    assert signoff["signoff_status"] == "SIGNED_OFF_VALID"
    assert export["row_count"] == excluded_body["accounting"]["transformed"]
    assert export["export_manifest"]["exclusion_approval"]["status"] == "APPROVED_VALID", export["export_manifest"]


def test_rf_p08_01_returned_exclusion_approval_blocks_and_approval_is_immutable(
    monkeypatch, seeded_database_url
):
    fixture = _create_fixture(
        monkeypatch,
        seeded_database_url,
        domain="crm",
        suffix="exclusion-returned",
        overrides={
            "crm_source_contacts": [
                {
                    "contact_id": "C01",
                    "account_id": "A01",
                    "email": "alpha@example.test",
                    "created_on": "not-a-date",
                },
                {
                    "contact_id": "C02",
                    "account_id": "A02",
                    "email": "beta@example.test",
                    "created_on": "2025-03-02",
                },
            ]
        },
    )
    excluded_rows = [
        {
            "source_object": "crm_source_contacts",
            "source_row_index": 1,
            "reason": "Proposed exclusion to be returned",
        }
    ]
    simulation = _create_simulation(fixture, excluded_rows=excluded_rows).json()
    assert simulation["status"] == "BLOCKED"
    state = simulation["exclusion_approval"]
    returned = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/exclusion-approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "RETURNED",
            "reason": "Exclusion reason is not sufficient",
            "expected_package_sha256": simulation["package_sha256"],
            "expected_exclusion_set_sha256": state["exclusion_set_sha256"],
        },
    )
    assert returned.status_code == 201, returned.text
    returned_body = returned.json()
    assert returned_body["status"] == "RETURNED"
    assert returned_body["approved"] is False
    assert returned_body["valid"] is False
    readiness = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/readiness",
        headers={HEADER: ALPHA_REVIEWER},
    ).json()
    assert readiness["status"] == "BLOCKED"
    assert "EXCLUSION_APPROVAL_REQUIRED" in readiness["blocker_codes"]
    assert readiness["exclusion_approval"]["status"] == "RETURNED"
    signoff = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/signoffs",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "APPROVED",
            "reason": "returned exclusion approval must block signoff",
            "expected_package_sha256": simulation["package_sha256"],
        },
    )
    assert signoff.status_code == 409
    assert signoff.json()["error"]["code"] == "SIMULATION_NOT_READY"
    # One exclusion decision per simulation; a new decision needs a new simulation.
    second = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/exclusion-approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "APPROVED",
            "reason": "cannot overwrite prior decision",
            "expected_package_sha256": simulation["package_sha256"],
            "expected_exclusion_set_sha256": state["exclusion_set_sha256"],
        },
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "EXCLUSION_APPROVAL_EXISTS"
    # Stored exclusion approvals are immutable.
    with psycopg.connect(seeded_database_url) as db:
        with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
            db.execute(
                "UPDATE simulation_exclusion_approvals SET decision = 'APPROVED' WHERE simulation_id = %s",
                (simulation["id"],),
            )
        db.rollback()
        with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
            db.execute(
                "DELETE FROM simulation_exclusion_approvals WHERE simulation_id = %s",
                (simulation["id"],),
            )
        db.rollback()
    # A second simulation with the same proposal can be approved and becomes ready.
    simulation2 = _create_simulation(fixture, excluded_rows=excluded_rows).json()
    state2 = simulation2["exclusion_approval"]
    approved = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation2['id']}/exclusion-approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "APPROVED",
            "reason": "Exclusion reason accepted",
            "expected_package_sha256": simulation2["package_sha256"],
            "expected_exclusion_set_sha256": state2["exclusion_set_sha256"],
        },
    )
    assert approved.status_code == 201, approved.text
    assert approved.json()["status"] == "APPROVED_VALID"
    signoff2, export2 = _signoff_and_export(simulation2)
    assert signoff2["signoff_status"] == "SIGNED_OFF_VALID"
    assert export2["export_manifest"]["exclusion_approval"]["status"] == "APPROVED_VALID"


def test_rf_p08_01_no_exclusion_approval_without_proposed_exclusions(monkeypatch, seeded_database_url):
    fixture = _create_fixture(
        monkeypatch, seeded_database_url, domain="crm", suffix="no-exclusions"
    )
    simulation = _create_simulation(fixture).json()
    assert simulation["exclusion_approval"]["required"] is False
    state = simulation["exclusion_approval"]
    response = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/exclusion-approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "APPROVED",
            "reason": "nothing to approve",
            "expected_package_sha256": simulation["package_sha256"],
            "expected_exclusion_set_sha256": state["exclusion_set_sha256"],
        },
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "NO_EXCLUSIONS_TO_APPROVE"


def test_v08_02_unresolved_mapping_and_mismatched_count_block(monkeypatch, seeded_database_url):
    fixture = _create_fixture(
        monkeypatch,
        seeded_database_url,
        domain="crm",
        suffix="mismatch",
        edit_mapping=False,
        approve_mapping=False,
        extra_rows=[("unmapped_extra_rows", 1, {"note": "not mapped"})],
    )
    response = _create_simulation(fixture)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "BLOCKED"
    codes = body["readiness"]["blocker_codes"]
    assert "UNRESOLVED_REQUIRED_MAPPING" in codes
    assert "MISMATCHED_ROW_COUNT" in codes
    assert "MAPPING_APPROVAL_REQUIRED" in codes
    assert body["accounting"]["reconciled"] is False
    assert body["accounting"]["unexplained_rows"] >= 1


# ------------------------------------------------------- V08-04 invalidation


def test_v08_04_checksum_tamper_rules_and_mapping_change_invalidate_package_and_approval(
    monkeypatch, seeded_database_url
):
    import app.services.simulation as simulation_service

    fixture = _create_fixture(
        monkeypatch, seeded_database_url, domain="crm", suffix="invalidate-core"
    )
    simulation = _create_simulation(fixture).json()
    assert simulation["status"] == "READY_FOR_APPROVAL"
    signoff, export = _signoff_and_export(simulation)
    assert signoff["valid"] is True
    assert export["row_count"] >= 1

    # Stored package checksum is independently recomputable and immutable.
    with psycopg.connect(seeded_database_url) as db:
        package, stored_sha = db.execute(
            "SELECT package, package_sha256 FROM simulation_runs WHERE id = %s",
            (simulation["id"],),
        ).fetchone()
        assert canonical_package_hash(package) == stored_sha
        with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
            db.execute(
                "UPDATE simulation_runs SET package_sha256 = %s WHERE id = %s",
                ("0" * 64, simulation["id"]),
            )
        db.rollback()

    # Tampered expected checksum is rejected on export.
    rejected_export = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/exports",
        headers={HEADER: ALPHA_REVIEWER},
        json={"expected_package_sha256": "1" * 64},
    )
    assert rejected_export.status_code == 409
    assert rejected_export.json()["error"]["code"] == "PACKAGE_CHECKSUM_MISMATCH"

    # Rules version change invalidates readiness and signoff.
    original_rules = simulation_service.SIMULATION_RULES_VERSION
    monkeypatch.setattr(simulation_service, "SIMULATION_RULES_VERSION", "p08-rules-v2")
    readiness = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/readiness",
        headers={HEADER: ALPHA_REVIEWER},
    )
    assert readiness.status_code == 200
    assert readiness.json()["status"] == "BLOCKED"
    assert "RULES_VERSION_CHANGED" in readiness.json()["blocker_codes"]
    assert readiness.json()["signoff"]["valid"] is False
    assert readiness.json()["signoff"]["signoff_status"] == "SIGNED_OFF_STALE"
    stale_export = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/exports",
        headers={HEADER: ALPHA_REVIEWER},
        json={"expected_package_sha256": simulation["package_sha256"]},
    )
    assert stale_export.status_code == 409
    assert stale_export.json()["error"]["code"] == "SIMULATION_NOT_READY"
    monkeypatch.setattr(simulation_service, "SIMULATION_RULES_VERSION", original_rules)

    # Changing one approved mapping version invalidates readiness and signoff.
    dispositions = []
    for field in fixture["version"]["fields"]:
        entry = {
            "target_field": field["target_field"],
            "disposition": field["disposition"],
            "source_field": field["source_field"],
        }
        if field.get("transform"):
            entry["transform"] = field["transform"]
        dispositions.append(entry)
    new_version = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{fixture['version']['mapping_set_id']}/versions",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "expected_parent_version_id": fixture["version"]["id"],
            "dispositions": dispositions,
        },
    )
    assert new_version.status_code == 201, new_version.text
    readiness = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/readiness",
        headers={HEADER: ALPHA_REVIEWER},
    )
    assert readiness.status_code == 200
    assert readiness.json()["status"] == "BLOCKED"
    assert "MAPPING_VERSION_SUPERSEDED" in readiness.json()["blocker_codes"]
    assert readiness.json()["signoff"]["valid"] is False
    stale_export = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/exports",
        headers={HEADER: ALPHA_REVIEWER},
        json={"expected_package_sha256": simulation["package_sha256"]},
    )
    assert stale_export.status_code == 409
    assert stale_export.json()["error"]["code"] == "SIMULATION_NOT_READY"


def test_v08_04_source_schema_and_plan_changes_invalidate_simulation(
    monkeypatch, seeded_database_url
):
    # Source data version change.
    fixture = _create_fixture(
        monkeypatch, seeded_database_url, domain="crm", suffix="invalidate-source"
    )
    simulation = _create_simulation(fixture).json()
    assert simulation["status"] == "READY_FOR_APPROVAL"
    signoff, _export = _signoff_and_export(simulation)
    assert signoff["valid"] is True
    with psycopg.connect(seeded_database_url) as db:
        connection_id = fixture["source"]["connection_id"]
        next_version = db.execute(
            """
            SELECT COALESCE(MAX(version), 0) + 1 FROM connector_snapshots
            WHERE tenant_id = %s AND project_id = %s AND connection_id = %s
            """,
            (ALPHA_TENANT, ALPHA_PROJECT, connection_id),
        ).fetchone()[0]
        db.execute(
            """
            INSERT INTO connector_snapshots (
                tenant_id, project_id, connection_id, version, connector_type,
                direction, source_identity, selected_objects, captured_at, manifest,
                schema_hash, content_hash, manifest_sha256, row_count,
                created_by_membership_id
            )
            VALUES (%s, %s, %s, %s, 'CSV', 'SOURCE', '{}'::jsonb, '[]'::jsonb, now(),
                    '{}'::jsonb, %s, %s, %s, 0, %s)
            """,
            (
                ALPHA_TENANT,
                ALPHA_PROJECT,
                connection_id,
                next_version,
                "b" * 64,
                "c" * 64,
                "d" * 64,
                ALPHA_ANALYST_MEMBERSHIP,
            ),
        )
    readiness = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation['id']}/readiness",
        headers={HEADER: ALPHA_REVIEWER},
    ).json()
    assert readiness["status"] == "BLOCKED"
    assert "INPUT_CHANGED_SOURCE_SNAPSHOT" in readiness["blocker_codes"]
    assert readiness["signoff"]["valid"] is False

    # Schema snapshot version change on the target connection.
    fixture_schema = _create_fixture(
        monkeypatch, seeded_database_url, domain="crm", suffix="invalidate-schema"
    )
    simulation_schema = _create_simulation(fixture_schema).json()
    assert simulation_schema["status"] == "READY_FOR_APPROVAL"
    signoff_schema, _export_schema = _signoff_and_export(simulation_schema)
    assert signoff_schema["valid"] is True
    with psycopg.connect(seeded_database_url) as db:
        db.execute(
            """
            INSERT INTO schema_snapshots (
                tenant_id, project_id, connection_id, snapshot_id, connector_type,
                direction, registry_version, schema_hash, normalized_schema,
                source_identity, created_by_membership_id
            )
            SELECT tenant_id, project_id, connection_id, NULL, connector_type,
                   direction, registry_version, schema_hash, normalized_schema,
                   source_identity, created_by_membership_id
            FROM schema_snapshots WHERE id = %s
            """,
            (fixture_schema["target"]["id"],),
        )
    readiness_schema = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation_schema['id']}/readiness",
        headers={HEADER: ALPHA_REVIEWER},
    ).json()
    assert readiness_schema["status"] == "BLOCKED"
    assert "STALE_SCHEMA" in readiness_schema["blocker_codes"]
    assert readiness_schema["signoff"]["valid"] is False

    # Relationship plan version change.
    fixture_plan = _create_fixture(
        monkeypatch, seeded_database_url, domain="academic", suffix="invalidate-plan"
    )
    simulation_plan = _create_simulation(fixture_plan).json()
    assert simulation_plan["status"] == "READY_FOR_APPROVAL"
    signoff_plan, _export_plan = _signoff_and_export(simulation_plan)
    assert signoff_plan["valid"] is True
    new_plan = _create_plan(
        ALPHA_PROJECT,
        fixture_plan["version"]["id"],
        [item["id"] for item in fixture_plan["registries"]],
    )
    assert new_plan["id"] != fixture_plan["plan"]["id"]
    readiness_plan = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/simulations/{simulation_plan['id']}/readiness",
        headers={HEADER: ALPHA_REVIEWER},
    ).json()
    assert readiness_plan["status"] == "BLOCKED"
    assert "INPUT_CHANGED_RELATIONSHIP_PLAN" in readiness_plan["blocker_codes"]
    assert readiness_plan["signoff"]["valid"] is False
