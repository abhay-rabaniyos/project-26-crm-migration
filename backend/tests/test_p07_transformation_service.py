from __future__ import annotations

import json
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.main import app
from test_p04_mapping import (
    ALPHA_ANALYST,
    ALPHA_PROJECT,
    ALPHA_TENANT,
    HEADER,
    _enable,
    _insert_target_schema,
)

client = TestClient(app)
P03_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "p03"


def _setup_source_and_mapping(monkeypatch, database_url: str):
    _enable(monkeypatch, database_url)
    monkeypatch.setenv("P02_FIXTURE_DIR", str(P03_FIXTURES))

    connection = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/connections",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "name": "p07-source-accounts",
            "connector_type": "CSV",
            "direction": "SOURCE",
            "config": {"fixture": "crm_source_accounts.csv"},
        },
    )
    assert connection.status_code == 201, connection.text
    connection_id = connection.json()["id"]

    schema = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/connections/{connection_id}/schema-snapshots",
        headers={HEADER: ALPHA_ANALYST},
        json={"options": {}},
    )
    assert schema.status_code == 201, schema.text
    source_schema_id = schema.json()["id"]

    job = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/connections/{connection_id}/acquisitions",
        headers={HEADER: ALPHA_ANALYST},
        json={"options": {}},
    )
    assert job.status_code == 202, job.text
    run_job = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/acquisitions/{job.json()['id']}/run",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert run_job.status_code == 200, run_job.text
    source_snapshot_id = run_job.json()["snapshot_id"]
    assert source_snapshot_id is not None

    target = _insert_target_schema(database_url, ALPHA_PROJECT, "crm")
    mapping = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "source_schema_snapshot_id": source_schema_id,
            "target_schema_snapshot_id": target["id"],
        },
    )
    assert mapping.status_code == 201, mapping.text
    return source_snapshot_id, mapping.json()["id"]


def test_v07_service_transformation_run_persists_and_classifies(monkeypatch, seeded_database_url):
    source_snapshot_id, mapping_version_id = _setup_source_and_mapping(monkeypatch, seeded_database_url)

    response = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/transformation-runs",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "mapping_version_id": mapping_version_id,
            "source_snapshot_id": source_snapshot_id,
            "source_object": "crm_source_accounts",
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "TRANSFORMATION_PREVIEW_READY"
    assert body["summary"]["source_row_count"] >= 1
    assert body["summary"]["transformed_count"] + body["summary"]["held_count"] + body["summary"]["rejected_count"] + body["summary"]["excluded_count"] == body["summary"]["source_row_count"]
    assert body["artifact_sha256"]

    exceptions = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/transformation-exceptions?run_id={body['id']}",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert exceptions.status_code == 200, exceptions.text

    with psycopg.connect(seeded_database_url) as db:
        count = db.execute(
            "SELECT count(*) FROM transformation_runs WHERE id = %s",
            (body["id"],),
        ).fetchone()[0]
        assert count == 1


def test_v07_service_transformation_run_requires_analyst_role(monkeypatch, seeded_database_url):
    source_snapshot_id, mapping_version_id = _setup_source_and_mapping(monkeypatch, seeded_database_url)

    response = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/transformation-runs",
        headers={HEADER: "dev.reviewer.alpha"},
        json={
            "mapping_version_id": mapping_version_id,
            "source_snapshot_id": source_snapshot_id,
            "source_object": "crm_source_accounts",
        },
    )
    assert response.status_code in (401, 403), response.text
