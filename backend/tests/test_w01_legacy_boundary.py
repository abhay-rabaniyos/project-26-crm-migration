from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.data.scenarios import SCENARIOS
from app.main import app
from app.models.schemas import MigrationRequest
from app.services.orchestrators.migration_orchestrator import AUDIT_LOG, run_migration

client = TestClient(app)

SCENARIO_REQUEST = SCENARIOS[0].request.model_dump(mode="json")


def _migration_request() -> MigrationRequest:
    return MigrationRequest.model_validate(SCENARIO_REQUEST)


def test_legacy_anonymous_endpoints_are_disabled_in_enterprise_mode(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("APP_MODE", "enterprise")

    expectations = [
        ("GET", "/api/scenarios", None),
        ("GET", "/api/audit", None),
        ("POST", "/api/migrations/analyze", SCENARIO_REQUEST),
    ]
    for method, path, payload in expectations:
        response = client.request(method, path, json=payload)
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "LEGACY_SYNTHETIC_DEMO_DISABLED"


@pytest.mark.parametrize("app_env", ["production", "staging", "test"])
def test_legacy_demo_requires_development_environment(monkeypatch, app_env):
    monkeypatch.setenv("APP_ENV", app_env)
    monkeypatch.setenv("APP_MODE", "synthetic_demo")

    response = client.get("/api/scenarios")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "LEGACY_SYNTHETIC_DEMO_DISABLED"


def test_legacy_demo_requires_explicit_mode(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("APP_MODE", raising=False)

    response = client.get("/api/scenarios")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "LEGACY_SYNTHETIC_DEMO_DISABLED"


def test_legacy_synthetic_demo_preserves_anonymous_behavior(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("APP_MODE", "synthetic_demo")
    before_count = len(AUDIT_LOG)

    scenarios = client.get("/api/scenarios")
    result = client.post("/api/migrations/analyze", json=SCENARIO_REQUEST)
    audit = client.get("/api/audit")

    assert scenarios.status_code == 200
    assert result.status_code == 200
    assert result.json()["status"] == "READY"
    assert len(result.json()["agent_sequence"]) == 5
    assert audit.status_code == 200
    assert len(AUDIT_LOG) == before_count + 1
    assert any(
        item["workflow_id"] == result.json()["workflow_id"] for item in audit.json()
    )


def test_enterprise_isolated_analysis_never_enters_legacy_audit(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("APP_MODE", "synthetic_demo")
    request = _migration_request()
    before_count = len(AUDIT_LOG)

    isolated = run_migration(request, record_legacy_audit=False)
    assert len(AUDIT_LOG) == before_count
    assert isolated.workflow_id not in [item.workflow_id for item in AUDIT_LOG]

    legacy = run_migration(request)
    assert len(AUDIT_LOG) == before_count + 1

    assert isolated.status == legacy.status
    assert isolated.score == legacy.score
    assert isolated.summary == legacy.summary
    assert isolated.route == legacy.route
    assert isolated.graph_trace == legacy.graph_trace
    assert isolated.agent_sequence == legacy.agent_sequence
    assert isolated.triggered_rules == legacy.triggered_rules
    assert isolated.mappings == legacy.mappings
    assert isolated.transformation_plan == legacy.transformation_plan
    assert isolated.validation == legacy.validation
    assert isolated.explanation == legacy.explanation

    audit_response = client.get("/api/audit")
    assert audit_response.status_code == 200
    workflow_ids = [item["workflow_id"] for item in audit_response.json()]
    assert isolated.workflow_id not in workflow_ids
    assert legacy.workflow_id in workflow_ids
