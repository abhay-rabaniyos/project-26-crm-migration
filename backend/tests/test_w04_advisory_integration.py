from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.data.scenarios import SCENARIOS
from app.main import app
from app.models.schemas import MigrationRequest, MigrationResult
from app.services.advisory import run_advisory_analysis
from app.services.orchestrators.migration_orchestrator import AUDIT_LOG

client = TestClient(app)

ALPHA_PROJECT = "20000000-0000-4000-8000-000000000001"
BETA_PROJECT = "20000000-0000-4000-8000-000000000003"
ALPHA_ANALYST = "dev.analyst.alpha"
BETA_ANALYST = "dev.analyst.beta"
HEADER = "X-Synthetic-User-Subject"
REPO_ROOT = Path(__file__).resolve().parents[2]
P00_REQUESTS_DIR = REPO_ROOT / "docs" / "phase-evidence" / "P00" / "api" / "requests"
P00_RUNS_PATH = REPO_ROOT / "docs" / "phase-evidence" / "P00" / "api" / "p00_api_runs.json"


def _enable(monkeypatch, database_url):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("APP_MODE", "enterprise")
    monkeypatch.setenv("DEV_SYNTHETIC_IDENTITY_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.delenv("LLM_API_KEY", raising=False)


def _request_fixtures() -> list[tuple[str, dict]]:
    fixtures = []
    for path in sorted(P00_REQUESTS_DIR.glob("*.json")):
        fixtures.append((path.name, json.loads(path.read_text(encoding="utf-8"))))
    assert len(fixtures) == 6
    return fixtures


def _assert_compatible(actual: dict, baseline: dict) -> None:
    assert set(actual.keys()) == set(MigrationResult.model_fields.keys())
    ignored = {"workflow_id", "audit_reference"}
    for key in set(actual.keys()) - ignored:
        assert actual[key] == baseline[key], f"field mismatch: {key}"


def test_project_scoped_advisory_replays_p00_fixtures_with_same_decisions(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    runs_document = json.loads(P00_RUNS_PATH.read_text(encoding="utf-8"))
    expected_by_name = {
        run["case"].split(":", 1)[1]: run
        for run in runs_document["runs"]
        if run["case"].startswith("sample:")
    }

    for filename, request in _request_fixtures():
        baseline = run_advisory_analysis(
            MigrationRequest.model_validate(request),
            record_legacy_audit=False,
        ).model_dump(mode="json")
        response = client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/analyses",
            headers={HEADER: ALPHA_ANALYST},
            json=request,
        )
        assert response.status_code == 201, filename
        actual = response.json()
        _assert_compatible(actual, baseline)

        accepted = expected_by_name[filename]
        assert actual["status"] == accepted["status"]
        assert actual["route"]["route_name"] == accepted["route"]
        assert actual["agent_sequence"] == accepted["agent_sequence"]
        assert actual["graph_trace"] == accepted["graph_trace"]
        assert actual["triggered_rules"] == accepted["triggered_rules"]
        assert actual["score"] == accepted["score"]
        assert actual["summary"] == accepted["summary"]
        assert actual["validation"]["required_coverage"] == accepted["required_coverage"]
        assert (
            actual["validation"]["relationship_conflicts"]
            == accepted["relationship_conflicts"]
        )
        assert actual["llm_trace"]["fallback_used"] is True
        assert actual["llm_trace"]["status"] == "not_configured"
        assert len(actual["agent_sequence"]) == 5


def test_project_scoped_advisory_reconciles_p00_seed_scenarios(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    runs_document = json.loads(P00_RUNS_PATH.read_text(encoding="utf-8"))
    expected_by_id = {
        run["case"].split(":", 1)[1]: run
        for run in runs_document["runs"]
        if run["case"].startswith("seed:")
    }
    assert len(expected_by_id) == 3

    for scenario in SCENARIOS:
        request = scenario.request.model_dump(mode="json")
        baseline = run_advisory_analysis(
            MigrationRequest.model_validate(request),
            record_legacy_audit=False,
        ).model_dump(mode="json")
        response = client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/analyses",
            headers={HEADER: ALPHA_ANALYST},
            json=request,
        )
        assert response.status_code == 201, scenario.id
        actual = response.json()
        _assert_compatible(actual, baseline)

        accepted = expected_by_id[scenario.id]
        assert actual["status"] == accepted["status"]
        assert actual["route"]["route_name"] == accepted["route"]
        assert actual["agent_sequence"] == accepted["agent_sequence"]
        assert actual["graph_trace"] == accepted["graph_trace"]
        assert actual["triggered_rules"] == accepted["triggered_rules"]
        assert actual["score"] == accepted["score"]
        assert actual["summary"] == accepted["summary"]
        assert actual["validation"]["required_coverage"] == accepted["required_coverage"]
        assert (
            actual["validation"]["relationship_conflicts"]
            == accepted["relationship_conflicts"]
        )
        assert actual["llm_trace"]["fallback_used"] is True
        assert actual["llm_trace"]["status"] == "not_configured"


def test_legacy_synthetic_demo_entry_point_keeps_response_shape_and_audit(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    request = _request_fixtures()[0][1]
    before = len(AUDIT_LOG)
    monkeypatch.setenv("APP_MODE", "synthetic_demo")

    legacy = client.post("/api/migrations/analyze", json=request)
    assert legacy.status_code == 200
    assert set(legacy.json().keys()) == set(MigrationResult.model_fields.keys())
    assert len(AUDIT_LOG) == before + 1
    assert AUDIT_LOG[0].workflow_id == legacy.json()["workflow_id"]

    monkeypatch.setenv("APP_MODE", "enterprise")
    scoped_before = len(AUDIT_LOG)
    scoped = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/analyses",
        headers={HEADER: ALPHA_ANALYST},
        json=request,
    )
    assert scoped.status_code == 201
    assert len(AUDIT_LOG) == scoped_before
    assert scoped.json()["workflow_id"] not in [
        entry.workflow_id for entry in AUDIT_LOG
    ]
    _assert_compatible(scoped.json(), legacy.json())


def test_scoped_evidence_survives_new_client_and_does_not_leak_samples_to_audit(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    request = _request_fixtures()[0][1]
    request = {
        **request,
        "sample_rows": {
            "contacts": [
                {
                    "id": 101,
                    "email": "mira@example.test",
                    "password": "customer-password-value",
                    "api_key": "sk-p00customer123456",
                }
            ]
        },
    }
    response = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/analyses",
        headers={HEADER: ALPHA_ANALYST},
        json=request,
    )
    assert response.status_code == 201
    result = response.json()

    fresh_client = TestClient(app)
    fetched = fresh_client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/analyses/{result['workflow_id']}",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert fetched.status_code == 200
    assert fetched.json() == result

    audit = fresh_client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/audit",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert audit.status_code == 200
    event = next(
        item
        for item in audit.json()["items"]
        if item["action"] == "ADVISORY_ANALYSIS_RECORDED"
    )
    assert event["metadata"]["workflow_id"] == result["workflow_id"]
    assert event["metadata"]["status"] == result["status"]
    assert event["metadata"]["route_name"] == result["route"]["route_name"]
    assert "customer-password-value" not in audit.text
    assert "sk-p00customer123456" not in audit.text
    assert "mira@example.test" not in audit.text


def test_cross_project_workflow_lookup_is_denied(monkeypatch, seeded_database_url):
    _enable(monkeypatch, seeded_database_url)
    request = _request_fixtures()[0][1]
    analysis = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/analyses",
        headers={HEADER: ALPHA_ANALYST},
        json=request,
    )
    workflow_id = analysis.json()["workflow_id"]

    cross_tenant = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/analyses/{workflow_id}",
        headers={HEADER: BETA_ANALYST},
    )
    assert cross_tenant.status_code == 404
    assert cross_tenant.json()["error"]["code"] == "PROJECT_NOT_FOUND"

    wrong_project = client.get(
        f"/api/v1/projects/{BETA_PROJECT}/analyses/{workflow_id}",
        headers={HEADER: BETA_ANALYST},
    )
    assert wrong_project.status_code == 404
    assert wrong_project.json()["error"]["code"] == "WORKFLOW_RUN_NOT_FOUND"
