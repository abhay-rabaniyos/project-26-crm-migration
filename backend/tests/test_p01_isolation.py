from __future__ import annotations

import psycopg
from fastapi.testclient import TestClient

from app.data.scenarios import SCENARIOS
from app.main import app

client = TestClient(app)

ALPHA_PROJECT = "20000000-0000-4000-8000-000000000001"
ALPHA_SECOND_PROJECT = "20000000-0000-4000-8000-000000000002"
BETA_PROJECT = "20000000-0000-4000-8000-000000000003"
ALPHA_ANALYST = "dev.analyst.alpha"
ALPHA_REVIEWER = "dev.reviewer.alpha"
BETA_ANALYST = "dev.analyst.beta"
HEADER = "X-Synthetic-User-Subject"
SCENARIO_REQUEST = SCENARIOS[0].request.model_dump(mode="json")


def _enable(monkeypatch, database_url):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("APP_MODE", "enterprise")
    monkeypatch.setenv("DEV_SYNTHETIC_IDENTITY_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", database_url)


def test_me_returns_scoped_role_and_grants_and_scenarios_are_authenticated(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)

    analyst_me = client.get("/api/v1/me", headers={HEADER: ALPHA_ANALYST})
    assert analyst_me.status_code == 200
    analyst = analyst_me.json()
    assert analyst["subject"] == ALPHA_ANALYST
    assert analyst["tenant_slug"] == "tenant-alpha"
    assert analyst["membership_role"] == "ANALYST"
    assert analyst["project_grants"] == [
        {"project_id": ALPHA_PROJECT, "grant_role": "ANALYST"}
    ]

    reviewer_me = client.get("/api/v1/me", headers={HEADER: ALPHA_REVIEWER})
    assert reviewer_me.status_code == 200
    reviewer = reviewer_me.json()
    assert reviewer["membership_role"] == "REVIEWER"
    assert {item["project_id"] for item in reviewer["project_grants"]} == {
        ALPHA_PROJECT,
        ALPHA_SECOND_PROJECT,
    }

    beta_me = client.get("/api/v1/me", headers={HEADER: BETA_ANALYST})
    assert beta_me.status_code == 200
    assert beta_me.json()["tenant_slug"] == "tenant-beta"
    assert beta_me.json()["project_grants"] == [
        {"project_id": BETA_PROJECT, "grant_role": "ANALYST"}
    ]

    assert client.get("/api/v1/scenarios").status_code == 401
    scenarios = client.get(
        "/api/v1/scenarios",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert scenarios.status_code == 200
    assert [item["id"] for item in scenarios.json()] == [
        "simple-schema",
        "naming-mismatch",
        "relationship-mismatch",
    ]
    assert all("request" in item for item in scenarios.json())
    legacy = client.get("/api/scenarios")
    assert legacy.status_code == 403
    assert legacy.json()["error"]["code"] == "LEGACY_SYNTHETIC_DEMO_DISABLED"


def test_scope_direct_id_list_read_and_mutation_isolation(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    analysis = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/analyses",
        headers={HEADER: ALPHA_ANALYST},
        json=SCENARIO_REQUEST,
    )
    assert analysis.status_code == 201
    workflow_id = analysis.json()["workflow_id"]
    draft = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts",
        headers={HEADER: ALPHA_ANALYST},
        json={"workflow_id": workflow_id},
    )
    assert draft.status_code == 201
    draft_body = draft.json()
    submitted = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft_body['id']}/submit",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "IN_REVIEW"
    approval = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft_body['id']}/approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "APPROVED",
            "reason": "Approved for isolation baseline",
            "artifact_sha256": draft_body["artifact_sha256"],
        },
    )
    assert approval.status_code == 201

    with psycopg.connect(seeded_database_url) as connection:
        baseline = connection.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM workflow_runs WHERE project_id = %s),
                (SELECT COUNT(*) FROM mapping_drafts WHERE project_id = %s),
                (SELECT COUNT(*) FROM approvals WHERE project_id = %s),
                (SELECT status FROM projects WHERE id = %s),
                (SELECT version FROM projects WHERE id = %s)
            """,
            (
                ALPHA_PROJECT,
                ALPHA_PROJECT,
                ALPHA_PROJECT,
                ALPHA_PROJECT,
                ALPHA_PROJECT,
            ),
        ).fetchone()

    beta_list = client.get("/api/v1/projects", headers={HEADER: BETA_ANALYST})
    assert beta_list.status_code == 200
    assert [item["id"] for item in beta_list.json()["items"]] == [BETA_PROJECT]

    cross_tenant_reads = [
        f"/api/v1/projects/{ALPHA_PROJECT}",
        f"/api/v1/projects/{ALPHA_PROJECT}/summary",
        f"/api/v1/projects/{ALPHA_PROJECT}/audit",
        f"/api/v1/projects/{ALPHA_PROJECT}/analyses",
        f"/api/v1/projects/{ALPHA_PROJECT}/analyses/{workflow_id}",
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts",
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft_body['id']}",
    ]
    for path in cross_tenant_reads:
        response = client.get(path, headers={HEADER: BETA_ANALYST})
        assert response.status_code == 404, path
        assert response.json()["error"]["code"] == "PROJECT_NOT_FOUND", path
        assert "Alpha CRM Migration" not in response.text, path

    cross_tenant_mutations = [
        (
            "post",
            f"/api/v1/projects/{ALPHA_PROJECT}/analyses",
            SCENARIO_REQUEST,
        ),
        (
            "post",
            f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts",
            {"workflow_id": workflow_id},
        ),
        (
            "post",
            f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft_body['id']}/approvals",
            {
                "decision": "REJECTED",
                "reason": "Cross tenant decision",
                "artifact_sha256": draft_body["artifact_sha256"],
            },
        ),
        (
            "post",
            f"/api/v1/projects/{ALPHA_PROJECT}/archive",
            {"reason": "Cross tenant archive"},
        ),
        (
            "post",
            f"/api/v1/projects/{ALPHA_PROJECT}/reopen",
            {"reason": "Cross tenant reopen"},
        ),
    ]
    for method, path, payload in cross_tenant_mutations:
        response = getattr(client, method)(
            path,
            headers={HEADER: BETA_ANALYST},
            json=payload,
        )
        assert response.status_code == 404, path
        assert response.json()["error"]["code"] == "PROJECT_NOT_FOUND", path

    unassigned_reads = [
        f"/api/v1/projects/{ALPHA_SECOND_PROJECT}/summary",
        f"/api/v1/projects/{ALPHA_SECOND_PROJECT}/audit",
        f"/api/v1/projects/{ALPHA_SECOND_PROJECT}/analyses",
        f"/api/v1/projects/{ALPHA_SECOND_PROJECT}/mapping-drafts",
    ]
    for path in unassigned_reads:
        response = client.get(path, headers={HEADER: ALPHA_ANALYST})
        assert response.status_code == 403, path
        assert response.json()["error"]["code"] == "PROJECT_ASSIGNMENT_REQUIRED"

    unassigned_mutations = [
        (
            f"/api/v1/projects/{ALPHA_SECOND_PROJECT}/analyses",
            SCENARIO_REQUEST,
        ),
        (
            f"/api/v1/projects/{ALPHA_SECOND_PROJECT}/mapping-drafts",
            {"workflow_id": workflow_id},
        ),
        (
            f"/api/v1/projects/{ALPHA_SECOND_PROJECT}/archive",
            {"reason": "Unassigned archive"},
        ),
    ]
    for path, payload in unassigned_mutations:
        response = client.post(
            path,
            headers={HEADER: ALPHA_ANALYST},
            json=payload,
        )
        assert response.status_code == 403, path
        assert response.json()["error"]["code"] == "PROJECT_ASSIGNMENT_REQUIRED"

    beta_wrong_workflow = client.get(
        f"/api/v1/projects/{BETA_PROJECT}/analyses/{workflow_id}",
        headers={HEADER: BETA_ANALYST},
    )
    assert beta_wrong_workflow.status_code == 404
    assert beta_wrong_workflow.json()["error"]["code"] == "WORKFLOW_RUN_NOT_FOUND"

    beta_wrong_draft = client.get(
        f"/api/v1/projects/{BETA_PROJECT}/mapping-drafts/{draft_body['id']}",
        headers={HEADER: BETA_ANALYST},
    )
    assert beta_wrong_draft.status_code == 404
    assert beta_wrong_draft.json()["error"]["code"] == "MAPPING_DRAFT_NOT_FOUND"

    project2 = client.get(
        f"/api/v1/projects/{ALPHA_SECOND_PROJECT}",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert project2.status_code == 200
    assert project2.json()["status"] == "ACTIVE"
    assert project2.json()["version"] == 1

    with psycopg.connect(seeded_database_url) as connection:
        after = connection.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM workflow_runs WHERE project_id = %s),
                (SELECT COUNT(*) FROM mapping_drafts WHERE project_id = %s),
                (SELECT COUNT(*) FROM approvals WHERE project_id = %s),
                (SELECT status FROM projects WHERE id = %s),
                (SELECT version FROM projects WHERE id = %s)
            """,
            (
                ALPHA_PROJECT,
                ALPHA_PROJECT,
                ALPHA_PROJECT,
                ALPHA_PROJECT,
                ALPHA_PROJECT,
            ),
        ).fetchone()
        second_status = connection.execute(
            "SELECT status, version FROM projects WHERE id = %s",
            (ALPHA_SECOND_PROJECT,),
        ).fetchone()
    assert after == baseline
    assert second_status == ("ACTIVE", 1)


def test_no_export_endpoint_and_worker_is_not_present(monkeypatch, seeded_database_url):
    _enable(monkeypatch, seeded_database_url)
    openapi = client.get("/openapi.json")
    assert openapi.status_code == 200
    assert not any(
        path.endswith("/export") for path in openapi.json()["paths"].keys()
    )
    export_probe = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/export",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert export_probe.status_code == 404
    assert "Alpha CRM Migration" not in export_probe.text
