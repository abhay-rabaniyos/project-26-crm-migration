from __future__ import annotations

import csv
import json
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.connectors.base import sha256_hex
from app.discovery.schema import normalize_discovered_schema, normalized_schema_hash
from app.main import app
from app.mapping.engine import (
    ENGINE_VERSION,
    RULES_VERSION,
    SCORE_VERSION,
    build_mapping_artifact,
    mapping_artifact_hash,
)

client = TestClient(app)

HEADER = "X-Synthetic-User-Subject"
ALPHA_PROJECT = "20000000-0000-4000-8000-000000000001"
ARCHIVED_PROJECT = "20000000-0000-4000-8000-000000000002"
BETA_PROJECT = "20000000-0000-4000-8000-000000000003"
ALPHA_ANALYST = "dev.analyst.alpha"
ALPHA_REVIEWER = "dev.reviewer.alpha"
ALPHA_ADMIN = "dev.admin.alpha"
ALPHA_OPERATOR = "dev.operator.alpha"
BETA_ANALYST = "dev.analyst.beta"

ALPHA_TENANT = "11111111-1111-4111-8111-111111111111"
ALPHA_ANALYST_MEMBERSHIP = "10000000-0000-4000-8000-000000000001"

P03_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "p03"
P04_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "p04"
GOLDEN = json.loads((P04_FIXTURES / "golden_labels.json").read_text(encoding="utf-8"))


def _enable(monkeypatch, database_url: str) -> None:
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("APP_MODE", "enterprise")
    monkeypatch.setenv("DEV_SYNTHETIC_IDENTITY_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("P02_APPROVED_ENDPOINTS", "127.0.0.1:5432")
    monkeypatch.setenv("P02_ALLOW_PRIVATE_ENDPOINTS", "true")
    monkeypatch.setenv("P02_REQUIRE_TLS", "false")
    monkeypatch.setenv("P03_SECRET_TEST", "synthetic-not-used")
    for name in (
        "P02_FIXTURE_DIR",
        "P02_MAX_FILE_BYTES",
        "P02_MAX_ROWS",
        "P02_CHUNK_ROWS",
        "P02_PREVIEW_ROWS",
        "P02_MAX_PAGE_SIZE",
        "P03_EXACT_ROW_LIMIT",
        "P03_SAMPLE_ROWS",
    ):
        monkeypatch.delenv(name, raising=False)


def _target_discovered(domain: str) -> dict:
    objects = []
    for name, columns in GOLDEN["domains"][domain]["target_objects"].items():
        objects.append(
            {
                "name": name,
                "schema": "public",
                "table": name,
                "columns": [
                    {
                        "name": column["name"],
                        "type": column["type"],
                        "nullable": column["nullable"],
                        "primary_key": column["primary_key"],
                    }
                    for column in columns
                ],
                "primary_key": [col["name"] for col in columns if col["primary_key"]],
                "unique_keys": [],
                "foreign_keys": [],
                "check_constraints": [],
            }
        )
    return {
        "connector_type": "POSTGRESQL",
        "source_identity": {"connector_type": "POSTGRESQL", "database": f"p04_{domain}_target"},
        "objects": objects,
    }


def _normalized_target(domain: str) -> dict:
    discovered = _target_discovered(domain)
    normalized = normalize_discovered_schema(
        discovered, connector_type="POSTGRESQL", direction="DESTINATION"
    )
    return normalized


def _normalized_source(domain: str) -> dict:
    objects = []
    for object_name, fixture in GOLDEN["domains"][domain]["source_fixtures"].items():
        with open(P03_FIXTURES / fixture, encoding="utf-8") as handle:
            header = next(csv.reader(handle))
        objects.append(
            {
                "name": object_name,
                "columns": [
                    {"name": column, "type": "text", "nullable": True, "primary_key": False}
                    for column in header
                ],
            }
        )
    discovered = {
        "connector_type": "CSV",
        "source_identity": {"connector_type": "CSV"},
        "objects": objects,
    }
    return normalize_discovered_schema(discovered, connector_type="CSV", direction="SOURCE")


def _create_source_schema(monkeypatch, project_id: str, name: str, fixture: str) -> dict:
    monkeypatch.setenv("P02_FIXTURE_DIR", str(P03_FIXTURES))
    response = client.post(
        f"/api/v1/projects/{project_id}/connections",
        headers={HEADER: ALPHA_ANALYST},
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
        headers={HEADER: ALPHA_ANALYST},
        json={"options": {}},
    )
    assert snapshot.status_code == 201, snapshot.text
    return snapshot.json()


def _insert_target_schema(database_url: str, project_id: str, domain: str) -> dict:
    connection = client.post(
        f"/api/v1/projects/{project_id}/connections",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "name": f"p04-target-{domain}",
            "connector_type": "POSTGRESQL",
            "direction": "DESTINATION",
            "config": {
                "host": "127.0.0.1",
                "port": 5432,
                "database": f"p04_{domain}_target",
                "username": "p26_ro",
                "sslmode": "disable",
            },
            "secret_ref": "env:P03_SECRET_TEST",
        },
    )
    assert connection.status_code == 201, connection.text
    connection_id = connection.json()["id"]
    normalized = _normalized_target(domain)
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
                project_id,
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
        "schema_hash": schema_hash,
        "normalized_schema": normalized,
    }


# ------------------------------------------------------- V04-01 and V04-02


def test_v04_01_exact_alias_review_and_explicit_dispositions(monkeypatch, seeded_database_url):
    _enable(monkeypatch, seeded_database_url)
    source = _create_source_schema(
        monkeypatch, ALPHA_PROJECT, "p04-crm-contacts-source", "crm_source_contacts.csv"
    )
    accounts = _create_source_schema(
        monkeypatch, ALPHA_PROJECT, "p04-crm-accounts-source", "crm_source_accounts.csv"
    )
    target = _insert_target_schema(seeded_database_url, ALPHA_PROJECT, "crm")
    # Combine both CRM source objects into one source schema for this flow.
    combined = {
        "objects": [
            source["normalized_schema"]["objects"][0],
            accounts["normalized_schema"]["objects"][0],
        ]
    }
    with psycopg.connect(seeded_database_url) as db:
        normalized = normalize_discovered_schema(
            {"objects": combined["objects"]}, connector_type="CSV", direction="SOURCE"
        )
        schema_hash = normalized_schema_hash(normalized)
        row = db.execute(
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
                source["connection_id"],
                normalized["registry_version"],
                schema_hash,
                json.dumps(normalized),
                json.dumps({"connector_type": "CSV"}),
                ALPHA_ANALYST_MEMBERSHIP,
            ),
        ).fetchone()
        source_snapshot_id = str(row[0])

    created = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "source_schema_snapshot_id": source_snapshot_id,
            "target_schema_snapshot_id": target["id"],
        },
    )
    assert created.status_code == 201, created.text
    version = created.json()
    assert version["version"] == 1
    assert version["parent_version_id"] is None
    assert version["approval_inherited"] is False
    assert version["rules_version"] == RULES_VERSION
    assert version["engine_version"] == ENGINE_VERSION
    assert version["score_version"] == SCORE_VERSION
    assert version["source_schema_hash"] != version["target_schema_hash"]
    assert version["source_connection_id"] == source["connection_id"]
    assert version["target_connection_id"] == target["connection_id"]
    assert version["artifact"]["bindings"]["source_schema_snapshot_id"] == source_snapshot_id
    assert version["artifact"]["bindings"]["target_schema_snapshot_id"] == target["id"]

    fields = {item["target_field"]: item for item in version["fields"]}
    assert set(fields) == set(GOLDEN["domains"]["crm"]["required_target_fields"])
    for target_field, expected_source in {
        "organizations.id": "crm_source_accounts.account_id",
        "organizations.organization_name": "crm_source_accounts.name",
        "people.id": "crm_source_contacts.contact_id",
        "people.organization_id": "crm_source_contacts.account_id",
        "people.email_address": "crm_source_contacts.email",
    }.items():
        item = fields[target_field]
        assert item["disposition"] == "AUTO_DIRECT", (target_field, item)
        assert item["source_field"] == expected_source
        assert item["review_reasons"] == []
        assert item["reason_codes"]
        assert item["score"] >= 0 and item["score"] <= 1
        assert all("component" in c and "points" in c for c in item["score_components"])
    # text -> date is incompatible for auto direct; candidate stays explicit.
    for target_field in ("organizations.created_at", "people.created_at"):
        item = fields[target_field]
        assert item["disposition"] == "REVIEW_REQUIRED"
        assert "TYPE_INCOMPATIBLE" in item["review_reasons"]
        assert item["source_field"] is not None
    coverage = version["coverage"]
    assert coverage["required_fields"] == 7
    assert coverage["required_covered"] == 5
    assert coverage["auto_accepted"] == 5
    assert coverage["review_required"] == 2
    assert coverage["every_field_has_explicit_disposition"] is True
    assert sorted(coverage["uncovered_required_fields"]) == [
        "organizations.created_at",
        "people.created_at",
    ]

    # Explicit dispositions: review items become TRANSFORM; new immutable version.
    dispositions = []
    for target_field, item in fields.items():
        entry = {
            "target_field": target_field,
            "disposition": item["disposition"],
            "source_field": item["source_field"],
        }
        if target_field.endswith("created_at"):
            entry["disposition"] = "TRANSFORM"
            entry["transform"] = "parse_date"
            entry["reason"] = "Date parse is a typed transform resolved in P07."
        dispositions.append(entry)
    edited = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{version['mapping_set_id']}/versions",
        headers={HEADER: ALPHA_ANALYST},
        json={"expected_parent_version_id": version["id"], "dispositions": dispositions},
    )
    assert edited.status_code == 201, edited.text
    v2 = edited.json()
    assert v2["version"] == 2
    assert v2["parent_version_id"] == version["id"]
    assert v2["approval_inherited"] is False
    assert v2["artifact_sha256"] != version["artifact_sha256"]
    assert v2["coverage"]["required_covered"] == 7
    assert v2["coverage"]["required_coverage"] == 1.0

    # Readback: old version is unchanged; selected version matches stored artifact.
    old = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-versions/{version['id']}",
        headers={HEADER: ALPHA_REVIEWER},
    )
    assert old.status_code == 200
    assert old.json()["artifact_sha256"] == version["artifact_sha256"]
    assert old.json()["version"] == 1
    assert old.json()["coverage"]["required_covered"] == 5
    new = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-versions/{v2['id']}",
        headers={HEADER: ALPHA_REVIEWER},
    )
    assert new.status_code == 200
    assert mapping_artifact_hash(new.json()["artifact"]) == v2["artifact_sha256"]
    assert new.json()["artifact"]["version"] == 2
    assert new.json()["artifact"]["parent_version_id"] == version["id"]
    coverage_response = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-versions/{v2['id']}/coverage",
        headers={HEADER: ALPHA_REVIEWER},
    )
    assert coverage_response.status_code == 200
    assert coverage_response.json()["coverage"]["required_covered"] == 7

    # No raw source values leak into artifacts or audit.
    serialized = json.dumps(new.json()) + json.dumps(old.json())
    assert "alpha@example.test" not in serialized
    with psycopg.connect(seeded_database_url) as db:
        audit_blob = " ".join(
            str(row[0])
            for row in db.execute(
                "SELECT metadata::text FROM audit_events WHERE action LIKE 'MAPPING_%'"
            ).fetchall()
        )
    assert "alpha@example.test" not in audit_blob


def test_v04_01_negative_dispositions_roles_tenant_and_archived(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    source = _create_source_schema(
        monkeypatch, ALPHA_PROJECT, "p04-role-source", "crm_source_contacts.csv"
    )
    target = _insert_target_schema(seeded_database_url, ALPHA_PROJECT, "crm")
    created = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "source_schema_snapshot_id": source["id"],
            "target_schema_snapshot_id": target["id"],
        },
    )
    assert created.status_code == 201, created.text
    version = created.json()
    set_id = version["mapping_set_id"]
    base = [
        {
            "target_field": item["target_field"],
            "disposition": "UNMAPPED",
            "source_field": None,
        }
        for item in version["fields"]
    ]
    parent = version["id"]

    # Missing explicit disposition for a destination field is rejected.
    missing = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{set_id}/versions",
        headers={HEADER: ALPHA_ANALYST},
        json={"expected_parent_version_id": parent, "dispositions": base[:-1]},
    )
    assert missing.status_code == 422
    assert missing.json()["error"]["code"] == "MAPPING_DISPOSITION_MISSING"

    # IGNORE_WITH_REASON requires a reason.
    ignore = [dict(item) for item in base]
    ignore[0] = {
        "target_field": ignore[0]["target_field"],
        "disposition": "IGNORE_WITH_REASON",
    }
    response = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{set_id}/versions",
        headers={HEADER: ALPHA_ANALYST},
        json={"expected_parent_version_id": parent, "dispositions": ignore},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "MAPPING_REASON_REQUIRED"

    # DEFAULT requires a value; duplicate and unknown target fields are rejected.
    default_without_value = [dict(item) for item in base]
    default_without_value[0]["disposition"] = "DEFAULT"
    response = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{set_id}/versions",
        headers={HEADER: ALPHA_ANALYST},
        json={"expected_parent_version_id": parent, "dispositions": default_without_value},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "MAPPING_DEFAULT_REQUIRED"
    duplicate = [*base, base[0]]
    response = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{set_id}/versions",
        headers={HEADER: ALPHA_ANALYST},
        json={"expected_parent_version_id": parent, "dispositions": duplicate},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "MAPPING_DISPOSITION_DUPLICATE"
    unknown = [dict(item) for item in base]
    unknown[0]["target_field"] = "unknown.field"
    response = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{set_id}/versions",
        headers={HEADER: ALPHA_ANALYST},
        json={"expected_parent_version_id": parent, "dispositions": unknown},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "MAPPING_TARGET_FIELD_UNKNOWN"

    # Only an ANALYST on an active project can generate or edit.
    for subject in (ALPHA_REVIEWER, ALPHA_OPERATOR, ALPHA_ADMIN):
        response = client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets",
            headers={HEADER: subject},
            json={
                "source_schema_snapshot_id": source["id"],
                "target_schema_snapshot_id": target["id"],
            },
        )
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "ROLE_NOT_ALLOWED"
    reviewer_edit = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{set_id}/versions",
        headers={HEADER: ALPHA_REVIEWER},
        json={"expected_parent_version_id": parent, "dispositions": base},
    )
    assert reviewer_edit.status_code == 403
    # Reviewer can read.
    assert (
        client.get(
            f"/api/v1/projects/{ALPHA_PROJECT}/mapping-versions/{version['id']}",
            headers={HEADER: ALPHA_REVIEWER},
        ).status_code
        == 200
    )

    # Cross-tenant cannot read or edit by direct ID.
    assert (
        client.get(
            f"/api/v1/projects/{ALPHA_PROJECT}/mapping-versions/{version['id']}",
            headers={HEADER: BETA_ANALYST},
        ).status_code
        in (403, 404)
    )
    assert (
        client.get(
            f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{set_id}",
            headers={HEADER: BETA_ANALYST},
        ).status_code
        in (403, 404)
    )
    beta_edit = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{set_id}/versions",
        headers={HEADER: BETA_ANALYST},
        json={"expected_parent_version_id": parent, "dispositions": base},
    )
    assert beta_edit.status_code in (403, 404)

    # Wrong snapshot direction is rejected.
    wrong = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "source_schema_snapshot_id": target["id"],
            "target_schema_snapshot_id": target["id"],
        },
    )
    assert wrong.status_code == 422
    assert wrong.json()["error"]["code"] == "MAPPING_SCHEMA_INVALID"

    # Archived project blocks new mapping work.
    archive = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/archive",
        headers={HEADER: ALPHA_ADMIN},
        json={"reason": "P04 archived project negative test"},
    )
    assert archive.status_code == 200, archive.text
    archived_create = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "source_schema_snapshot_id": source["id"],
            "target_schema_snapshot_id": target["id"],
        },
    )
    assert archived_create.status_code == 409
    assert archived_create.json()["error"]["code"] == "PROJECT_ARCHIVED"
    archived_edit = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{set_id}/versions",
        headers={HEADER: ALPHA_ANALYST},
        json={"expected_parent_version_id": parent, "dispositions": base},
    )
    assert archived_edit.status_code == 409


def test_v04_02_scoring_versioned_deterministic_and_not_probability(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    source = _create_source_schema(
        monkeypatch, ALPHA_PROJECT, "p04-determinism-source", "crm_source_accounts.csv"
    )
    target = _insert_target_schema(seeded_database_url, ALPHA_PROJECT, "crm")
    payload = {
        "source_schema_snapshot_id": source["id"],
        "target_schema_snapshot_id": target["id"],
    }
    first = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets",
        headers={HEADER: ALPHA_ANALYST},
        json=payload,
    )
    second = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets",
        headers={HEADER: ALPHA_ANALYST},
        json=payload,
    )
    assert first.status_code == 201 and second.status_code == 201
    a, b = first.json(), second.json()
    assert a["mapping_set_id"] != b["mapping_set_id"]
    assert a["artifact_sha256"] == b["artifact_sha256"]
    assert a["artifact"]["fields"] == b["artifact"]["fields"]
    assert a["rules_version"] == RULES_VERSION
    assert a["score_version"] == SCORE_VERSION
    for item in a["fields"]:
        assert 0.0 <= item["score"] <= 1.0
        assert "not a probability" in item["evidence"]["note"].lower()
        for component in item["score_components"]:
            assert set(component) == {
                "component",
                "satisfied",
                "max_points",
                "points",
                "note",
            }
    # Rule outcomes are independent of the displayed score: same rule gives
    # the same disposition regardless of score ordering across fields.
    fields = {item["target_field"]: item for item in a["fields"]}
    assert fields["organizations.id"]["disposition"] == "AUTO_DIRECT"
    assert fields["organizations.created_at"]["disposition"] == "REVIEW_REQUIRED"


# ------------------------------------------------------- V04-01 unit cases


def test_v04_01_collision_misleading_alias_and_incompatible_type_unit():
    source = normalize_discovered_schema(
        {
            "objects": [
                {
                    "name": "crm_source_accounts",
                    "columns": [
                        {"name": "name", "type": "text"},
                        {"name": "full_name", "type": "text"},
                    ],
                },
                {
                    "name": "accounts",
                    "columns": [{"name": "name", "type": "text"}],
                },
            ]
        },
        connector_type="CSV",
        direction="SOURCE",
    )
    target = normalize_discovered_schema(
        {
            "objects": [
                {
                    "name": "organizations",
                    "columns": [
                        {"name": "organization_name", "type": "text", "nullable": False},
                        {"name": "name", "type": "text", "nullable": False},
                        {"name": "created_at", "type": "date", "nullable": False},
                    ],
                }
            ]
        },
        connector_type="POSTGRESQL",
        direction="DESTINATION",
    )
    artifact = build_mapping_artifact(
        source, target, bindings={"test": "unit"}
    )
    fields = {item["target_field"]: item for item in artifact["fields"]}
    # Two source objects map to organizations and both have exact `name`.
    assert fields["organizations.name"]["disposition"] == "REVIEW_REQUIRED"
    assert "CANDIDATE_COLLISION" in fields["organizations.name"]["review_reasons"]
    # Alias `name`/`full_name` -> organization_name competes with exact name;
    # exact-match source columns used elsewhere are flagged misleading aliases.
    org_name = fields["organizations.organization_name"]
    assert org_name["disposition"] == "REVIEW_REQUIRED"
    assert "MISLEADING_ALIAS" in org_name["review_reasons"]
    # No source created column exists -> UNMAPPED explicit with NO_CANDIDATE.
    assert fields["organizations.created_at"]["disposition"] == "UNMAPPED"
    assert fields["organizations.created_at"]["reason_codes"] == ["NO_CANDIDATE"]

    # Incompatible type on an exact-name match becomes REVIEW_REQUIRED.
    target_incompatible = normalize_discovered_schema(
        {
            "objects": [
                {
                    "name": "organizations",
                    "columns": [
                        {"name": "name", "type": "date", "nullable": False},
                    ],
                }
            ]
        },
        connector_type="POSTGRESQL",
        direction="DESTINATION",
    )
    artifact2 = build_mapping_artifact(
        source, target_incompatible, bindings={"test": "unit-incompatible"}
    )
    field = artifact2["fields"][0]
    assert field["disposition"] == "REVIEW_REQUIRED"
    assert "TYPE_INCOMPATIBLE" in field["review_reasons"]
    assert artifact2["coverage"]["required_covered"] == 0
    assert artifact2["coverage"]["required_coverage"] == 0.0


# ------------------------------------------------------- V04-03


def test_v04_03_provisional_golden_metrics_zero_wrong_auto():
    assert GOLDEN["status"] == "PROVISIONAL_NOT_INDEPENDENT"
    metrics: dict[str, dict] = {}
    for domain in ("crm", "academic"):
        spec = GOLDEN["domains"][domain]
        source = _normalized_source(domain)
        target = _normalized_target(domain)
        artifact = build_mapping_artifact(
            source, target, bindings={"domain": domain, "rules_version": RULES_VERSION}
        )
        labels = {
            (item["source_field"], item["target_field"]) for item in spec["labels"]
        }
        auto = [
            item
            for item in artifact["fields"]
            if item["disposition"] == "AUTO_DIRECT" and item["source_field"]
        ]
        correct_auto = [item for item in auto if (item["source_field"], item["target_field"]) in labels]
        wrong_auto = [item for item in auto if (item["source_field"], item["target_field"]) not in labels]
        proposed = [item for item in artifact["fields"] if item["source_field"]]
        correct_proposed = [
            item for item in proposed if (item["source_field"], item["target_field"]) in labels
        ]
        review = [
            item for item in artifact["fields"] if item["disposition"] == "REVIEW_REQUIRED"
        ]
        required_fields = spec["required_target_fields"]
        metrics[domain] = {
            "auto_accepted": len(auto),
            "correct_auto_accepted": len(correct_auto),
            "wrong_auto_accepted": len(wrong_auto),
            "precision": (len(correct_auto) / len(auto)) if auto else None,
            "recall": len(correct_proposed) / len(labels) if labels else None,
            "auto_coverage": len(auto) / len(required_fields) if required_fields else None,
            "review_required": len(review),
            "required_fields": len(required_fields),
            "gold_pairs": len(labels),
            "proposed_pairs": len(proposed),
            "correct_proposed": len(correct_proposed),
            "wrong_auto_examples": [
                {
                    "source_field": item["source_field"],
                    "target_field": item["target_field"],
                }
                for item in wrong_auto
            ],
        }
        assert len(wrong_auto) == 0, metrics[domain]
        assert len(auto) > 0
        covered = artifact["coverage"]["required_covered"]
        assert covered == len(auto) + sum(
            1
            for item in artifact["fields"]
            if item["target_required"]
            and item["disposition"] in ("DEFAULT", "TRANSFORM", "LOOKUP")
        )
    assert metrics["crm"]["gold_pairs"] == 7
    assert metrics["academic"]["gold_pairs"] == 6
    assert metrics["crm"]["precision"] == 1.0
    assert metrics["academic"]["precision"] == 1.0
    assert metrics["crm"]["wrong_auto_accepted"] == 0
    assert metrics["academic"]["wrong_auto_accepted"] == 0


# ------------------------------------------------------- V04-04 invariants


def test_v04_04_immutability_audit_and_no_destination_or_ai_use(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    source = _create_source_schema(
        monkeypatch, ALPHA_PROJECT, "p04-integrity-source", "crm_source_contacts.csv"
    )
    target = _insert_target_schema(seeded_database_url, ALPHA_PROJECT, "crm")

    # Mapping must not open any connector adapter or LLM provider.
    import app.connectors.registry as registry
    import app.services.llm_service as llm_service

    def _forbidden(*args, **kwargs):
        raise AssertionError("P04 mapping must not call connectors or LLM providers")

    monkeypatch.setattr(registry, "build_adapter", _forbidden)
    monkeypatch.setattr(llm_service, "generate_explanation", _forbidden, raising=False)
    monkeypatch.setattr(llm_service, "annotate_result", _forbidden, raising=False)

    created = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "source_schema_snapshot_id": source["id"],
            "target_schema_snapshot_id": target["id"],
        },
    )
    assert created.status_code == 201, created.text
    version = created.json()

    with psycopg.connect(seeded_database_url) as db:
        with pytest.raises(psycopg.errors.RaiseException, match="mapping_versions is immutable"):
            db.execute(
                "UPDATE mapping_versions SET artifact_sha256 = %s WHERE id = %s",
                ("f" * 64, version["id"]),
            )
        db.rollback()
        with pytest.raises(psycopg.errors.RaiseException, match="mapping_versions is immutable"):
            db.execute("DELETE FROM mapping_versions WHERE id = %s", (version["id"],))
        db.rollback()
        # Audit records the version creation with hashes only.
        rows = db.execute(
            "SELECT action, metadata FROM audit_events WHERE action = 'MAPPING_VERSION_CREATED'"
        ).fetchall()
        assert rows
        metadata = rows[0][1]
        assert metadata["artifact_sha256"] == version["artifact_sha256"]
        assert "alpha@example.test" not in json.dumps(metadata)
        # Duplicate version number is rejected by the database.
        with pytest.raises(psycopg.errors.UniqueViolation):
            db.execute(
                """
                INSERT INTO mapping_versions (
                    tenant_id, project_id, mapping_set_id, version,
                    source_connection_id, target_connection_id,
                    source_schema_snapshot_id, target_schema_snapshot_id,
                    source_schema_hash, target_schema_hash, rules_version,
                    engine_version, score_version, artifact_sha256, artifact,
                    created_by_membership_id
                )
                SELECT tenant_id, project_id, mapping_set_id, version,
                       source_connection_id, target_connection_id,
                       source_schema_snapshot_id, target_schema_snapshot_id,
                       source_schema_hash, target_schema_hash, rules_version,
                       engine_version, score_version, artifact_sha256, artifact,
                       created_by_membership_id
                FROM mapping_versions WHERE id = %s
                """,
                (version["id"],),
            )
        db.rollback()

    # The source CSV file and stored schema snapshots are unchanged.
    assert sha256_hex(source["normalized_schema"]) == sha256_hex(
        client.get(
            f"/api/v1/projects/{ALPHA_PROJECT}/schema-snapshots/{source['id']}",
            headers={HEADER: ALPHA_ANALYST},
        ).json()["normalized_schema"]
    )


# ------------------------------------------------------- RF-P04 corrections


def _base_dispositions(fields: list[dict]) -> list[dict]:
    return [
        {
            "target_field": item["target_field"],
            "disposition": "UNMAPPED",
            "source_field": None,
        }
        for item in fields
    ]


def test_rf_p04_01_blocked_candidate_auto_direct_rejected_api(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    source = _create_source_schema(
        monkeypatch, ALPHA_PROJECT, "rf01-blocked-source", "crm_source_contacts.csv"
    )
    target = _insert_target_schema(seeded_database_url, ALPHA_PROJECT, "crm")
    created = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "source_schema_snapshot_id": source["id"],
            "target_schema_snapshot_id": target["id"],
        },
    )
    assert created.status_code == 201, created.text
    version = created.json()
    fields = {item["target_field"]: item for item in version["fields"]}
    blocked = fields["people.created_at"]
    assert blocked["disposition"] == "REVIEW_REQUIRED"
    assert "TYPE_INCOMPATIBLE" in blocked["review_reasons"]
    payload = _base_dispositions(version["fields"])
    for entry in payload:
        if entry["target_field"] == "people.created_at":
            entry["disposition"] = "AUTO_DIRECT"
            entry["source_field"] = blocked["source_field"]
    response = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{version['mapping_set_id']}/versions",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "expected_parent_version_id": version["id"],
            "dispositions": payload,
        },
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "MAPPING_AUTO_CANDIDATE_INELIGIBLE"
    with psycopg.connect(seeded_database_url) as db:
        count = db.execute(
            "SELECT COUNT(*) FROM mapping_versions WHERE mapping_set_id = %s",
            (version["mapping_set_id"],),
        ).fetchone()[0]
    assert count == 1
    # The same candidate remains valid for explicit REVIEW_REQUIRED.
    payload_for_review = _base_dispositions(version["fields"])
    for entry in payload_for_review:
        if entry["target_field"] == "people.created_at":
            entry["disposition"] = "REVIEW_REQUIRED"
            entry["source_field"] = blocked["source_field"]
    accepted = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{version['mapping_set_id']}/versions",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "expected_parent_version_id": version["id"],
            "dispositions": payload_for_review,
        },
    )
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["coverage"]["auto_accepted"] == 0
    assert accepted.json()["coverage"]["required_covered"] == 0


def test_rf_p04_01_auto_source_collision_rejected_unit():
    from app.mapping.engine import MappingValidationError, validate_dispositions

    source = normalize_discovered_schema(
        {
            "objects": [
                {
                    "name": "organizations",
                    "columns": [{"name": "display_name", "type": "text"}],
                }
            ]
        },
        connector_type="CSV",
        direction="SOURCE",
    )
    target = normalize_discovered_schema(
        {
            "objects": [
                {
                    "name": "organizations",
                    "columns": [
                        {"name": "name", "type": "text", "nullable": False},
                        {"name": "organization_name", "type": "text", "nullable": False},
                    ],
                }
            ]
        },
        connector_type="POSTGRESQL",
        direction="DESTINATION",
    )
    artifact = build_mapping_artifact(source, target, bindings={"test": "rf01-collision"})
    fields = {item["target_field"]: item for item in artifact["fields"]}
    for item in fields.values():
        assert item["disposition"] == "REVIEW_REQUIRED"
    supplied = [
        {
            "target_field": "organizations.name",
            "disposition": "AUTO_DIRECT",
            "source_field": "organizations.display_name",
        },
        {
            "target_field": "organizations.organization_name",
            "disposition": "AUTO_DIRECT",
            "source_field": "organizations.display_name",
        },
    ]
    with pytest.raises(MappingValidationError) as error:
        validate_dispositions(
            artifact=artifact, supplied=supplied, source_schema=source
        )
    assert error.value.code == "MAPPING_AUTO_SOURCE_COLLISION"


def test_rf_p04_02_coverage_consistency_unit():
    from app.mapping.engine import compute_coverage

    note = "Score is an explainable deterministic rank, not a probability."
    fields = [
        {
            "target_field": "a.auto_blocked",
            "target_object": "a",
            "target_required": True,
            "disposition": "AUTO_DIRECT",
            "source_field": "s.x",
            "review_reasons": ["TYPE_INCOMPATIBLE"],
            "auto_eligible": False,
        },
        {
            "target_field": "a.default_empty",
            "target_object": "a",
            "target_required": True,
            "disposition": "DEFAULT",
            "default_value": "   ",
        },
        {
            "target_field": "a.transform_bad",
            "target_object": "a",
            "target_required": True,
            "disposition": "TRANSFORM",
            "source_field": "s.x",
            "transform": "os.system('rm -rf /')",
        },
        {
            "target_field": "a.lookup_bad",
            "target_object": "a",
            "target_required": True,
            "disposition": "LOOKUP",
            "source_field": "s.x",
            "lookup": "SELECT * FROM users; --",
        },
        {
            "target_field": "a.review",
            "target_object": "a",
            "target_required": True,
            "disposition": "REVIEW_REQUIRED",
            "source_field": "s.x",
            "review_reasons": ["CANDIDATE_COLLISION"],
        },
        {
            "target_field": "a.default_ok",
            "target_object": "a",
            "target_required": True,
            "disposition": "DEFAULT",
            "default_value": "Unknown",
        },
        {
            "target_field": "a.transform_ok",
            "target_object": "a",
            "target_required": True,
            "disposition": "TRANSFORM",
            "source_field": "s.x",
            "transform": "parse_date",
        },
        {
            "target_field": "a.lookup_ok",
            "target_object": "a",
            "target_required": True,
            "disposition": "LOOKUP",
            "source_field": "s.x",
            "lookup": "status_lookup",
        },
        {
            "target_field": "a.auto_ok",
            "target_object": "a",
            "target_required": True,
            "disposition": "AUTO_DIRECT",
            "source_field": "s.x",
            "review_reasons": [],
            "auto_eligible": True,
        },
    ]
    for field in fields:
        field["evidence"] = {"note": note}
    coverage = compute_coverage(fields)
    assert coverage["required_fields"] == 9
    assert coverage["required_covered"] == 4
    assert coverage["auto_accepted"] == 1
    assert sorted(coverage["uncovered_required_fields"]) == [
        "a.auto_blocked",
        "a.default_empty",
        "a.lookup_bad",
        "a.review",
        "a.transform_bad",
    ]
    assert coverage["required_covered"] == (
        coverage["required_fields"] - len(coverage["uncovered_required_fields"])
    )
    assert coverage["draft_only"] is True
    assert coverage["approval_status"] == "NOT_APPLICABLE_P04"
    assert coverage["migration_readiness"] == "NOT_EVALUATED"


def test_rf_p04_03_stale_conflict_invalid_ids_and_concurrent_edit(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    source = _create_source_schema(
        monkeypatch, ALPHA_PROJECT, "rf03-concurrency-source", "crm_source_contacts.csv"
    )
    target = _insert_target_schema(seeded_database_url, ALPHA_PROJECT, "crm")
    created = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "source_schema_snapshot_id": source["id"],
            "target_schema_snapshot_id": target["id"],
        },
    )
    assert created.status_code == 201, created.text
    v1 = created.json()
    set_id = v1["mapping_set_id"]
    base = _base_dispositions(v1["fields"])
    path = f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{set_id}/versions"

    missing_parent = client.post(
        path, headers={HEADER: ALPHA_ANALYST}, json={"dispositions": base}
    )
    assert missing_parent.status_code == 422
    bad_parent = client.post(
        path,
        headers={HEADER: ALPHA_ANALYST},
        json={"expected_parent_version_id": "not-a-uuid", "dispositions": base},
    )
    assert bad_parent.status_code == 422

    v2 = client.post(
        path,
        headers={HEADER: ALPHA_ANALYST},
        json={"expected_parent_version_id": v1["id"], "dispositions": base},
    )
    assert v2.status_code == 201, v2.text
    v2_body = v2.json()
    assert v2_body["version"] == 2
    assert v2_body["parent_version_id"] == v1["id"]

    stale = client.post(
        path,
        headers={HEADER: ALPHA_ANALYST},
        json={"expected_parent_version_id": v1["id"], "dispositions": base},
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "MAPPING_VERSION_CONFLICT"

    unknown_parent = client.post(
        path,
        headers={HEADER: ALPHA_ANALYST},
        json={
            "expected_parent_version_id": "aaaaaaaa-0000-4000-8000-000000000000",
            "dispositions": base,
        },
    )
    assert unknown_parent.status_code == 409
    unknown_set = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/aaaaaaaa-0000-4000-8000-000000000000/versions",
        headers={HEADER: ALPHA_ANALYST},
        json={"expected_parent_version_id": v2_body["id"], "dispositions": base},
    )
    assert unknown_set.status_code == 404
    cross_scope = client.post(
        path,
        headers={HEADER: BETA_ANALYST},
        json={"expected_parent_version_id": v2_body["id"], "dispositions": base},
    )
    assert cross_scope.status_code in (403, 404)

    with psycopg.connect(seeded_database_url) as db:
        count = db.execute(
            "SELECT COUNT(*) FROM mapping_versions WHERE mapping_set_id = %s", (set_id,)
        ).fetchone()[0]
    assert count == 2

    from concurrent.futures import ThreadPoolExecutor

    def worker(transform: str):
        local_client = TestClient(app)
        payload = _base_dispositions(v2_body["fields"])
        for entry in payload:
            if entry["target_field"] == "people.email_address":
                entry["disposition"] = "TRANSFORM"
                entry["source_field"] = "crm_source_contacts.email"
                entry["transform"] = transform
        return local_client.post(
            path,
            headers={HEADER: ALPHA_ANALYST},
            json={"expected_parent_version_id": v2_body["id"], "dispositions": payload},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(worker, ["trim", "parse_date"]))
    assert statuses == [201, 409], statuses
    with psycopg.connect(seeded_database_url) as db:
        count = db.execute(
            "SELECT COUNT(*) FROM mapping_versions WHERE mapping_set_id = %s", (set_id,)
        ).fetchone()[0]
    assert count == 3


def test_rf_p04_04_disposition_parameter_validation(monkeypatch, seeded_database_url):
    _enable(monkeypatch, seeded_database_url)
    source = _create_source_schema(
        monkeypatch, ALPHA_PROJECT, "rf04-params-source", "crm_source_contacts.csv"
    )
    target = _insert_target_schema(seeded_database_url, ALPHA_PROJECT, "crm")
    created = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "source_schema_snapshot_id": source["id"],
            "target_schema_snapshot_id": target["id"],
        },
    )
    assert created.status_code == 201, created.text
    v1 = created.json()
    set_id = v1["mapping_set_id"]
    path = f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{set_id}/versions"

    def post_with(target_field: str, patch: dict):
        payload = _base_dispositions(v1["fields"])
        for entry in payload:
            if entry["target_field"] == target_field:
                entry.update(patch)
        return client.post(
            path,
            headers={HEADER: ALPHA_ANALYST},
            json={"expected_parent_version_id": v1["id"], "dispositions": payload},
        )

    for transform in ("os.system('id')", "SELECT 1", {"op": "parse_date"}, ["trim"]):
        response = post_with(
            "people.email_address",
            {
                "disposition": "TRANSFORM",
                "source_field": "crm_source_contacts.email",
                "transform": transform,
            },
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] in {
            "MAPPING_TRANSFORM_INVALID",
            "MAPPING_TRANSFORM_UNSUPPORTED",
        }
    unsupported = post_with(
        "people.email_address",
        {
            "disposition": "TRANSFORM",
            "source_field": "crm_source_contacts.email",
            "transform": "drop_table",
        },
    )
    assert unsupported.status_code == 422
    assert unsupported.json()["error"]["code"] == "MAPPING_TRANSFORM_UNSUPPORTED"

    for lookup in (
        "SELECT * FROM users; --",
        "lookup set with spaces",
        {"lookup_set": "status_map", "sql": "SELECT 1"},
        {"lookup_key": "status_map"},
        ["status_map"],
    ):
        response = post_with(
            "people.email_address",
            {
                "disposition": "LOOKUP",
                "source_field": "crm_source_contacts.email",
                "lookup": lookup,
            },
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "MAPPING_LOOKUP_INVALID"

    for patch, code in (
        (
            {"disposition": "DEFAULT", "default_value": {"a": 1}},
            "MAPPING_DEFAULT_INVALID_TYPE",
        ),
        (
            {"disposition": "DEFAULT", "default_value": 5},
            "MAPPING_DEFAULT_TYPE_INCOMPATIBLE",
        ),
        (
            {"disposition": "DEFAULT", "default_value": "2026-01-01"},
            "MAPPING_DEFAULT_TYPE_INCOMPATIBLE",
        ),
    ):
        target_field = (
            "organizations.created_at"
            if patch["default_value"] == "2026-01-01"
            else "organizations.organization_name"
        )
        response = post_with(target_field, patch)
        assert response.status_code == 422
        assert response.json()["error"]["code"] == code

    response = post_with(
        "people.created_at",
        {"disposition": "TRANSFORM", "source_field": None, "transform": "parse_date"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "MAPPING_SOURCE_REQUIRED"

    with psycopg.connect(seeded_database_url) as db:
        count = db.execute(
            "SELECT COUNT(*) FROM mapping_versions WHERE mapping_set_id = %s", (set_id,)
        ).fetchone()[0]
    assert count == 1

    payload = _base_dispositions(v1["fields"])
    for entry in payload:
        if entry["target_field"] == "people.created_at":
            entry.update(
                {
                    "disposition": "TRANSFORM",
                    "source_field": "crm_source_contacts.created_on",
                    "transform": "parse_date",
                }
            )
        elif entry["target_field"] == "people.email_address":
            entry.update(
                {
                    "disposition": "LOOKUP",
                    "source_field": "crm_source_contacts.email",
                    "lookup": {"lookup_set": "email_lookup", "lookup_key": "email"},
                }
            )
        elif entry["target_field"] == "organizations.organization_name":
            entry.update({"disposition": "DEFAULT", "default_value": "Unknown"})
    accepted = client.post(
        path,
        headers={HEADER: ALPHA_ANALYST},
        json={"expected_parent_version_id": v1["id"], "dispositions": payload},
    )
    assert accepted.status_code == 201, accepted.text
    body = accepted.json()
    assert body["coverage"]["required_covered"] == 3
    assert sorted(body["coverage"]["uncovered_required_fields"]) == [
        "organizations.created_at",
        "organizations.id",
        "people.id",
        "people.organization_id",
    ]
