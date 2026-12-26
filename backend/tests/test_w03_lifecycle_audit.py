from __future__ import annotations

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.data.scenarios import SCENARIOS
from app.main import app

client = TestClient(app)

ALPHA_TENANT = "11111111-1111-4111-8111-111111111111"
ALPHA_PROJECT = "20000000-0000-4000-8000-000000000001"
BETA_PROJECT = "20000000-0000-4000-8000-000000000003"
ALPHA_ANALYST = "dev.analyst.alpha"
ALPHA_REVIEWER = "dev.reviewer.alpha"
ALPHA_ADMIN = "dev.admin.alpha"
ALPHA_ADMIN_UNASSIGNED = "dev.admin.unassigned.alpha"
BETA_ANALYST = "dev.analyst.beta"
HEADER = "X-Synthetic-User-Subject"
SCENARIO_REQUEST = SCENARIOS[0].request.model_dump(mode="json")


def _enable(monkeypatch, database_url):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("APP_MODE", "enterprise")
    monkeypatch.setenv("DEV_SYNTHETIC_IDENTITY_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", database_url)


def _approved_draft(database_url):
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
    submitted = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft.json()['id']}/submit",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert submitted.status_code == 200
    approval = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft.json()['id']}/approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "APPROVED",
            "reason": "Approved evidence",
            "artifact_sha256": draft.json()["artifact_sha256"],
        },
    )
    assert approval.status_code == 201
    return analysis.json(), draft.json(), approval.json()


def _audit_actions(subject=ALPHA_ANALYST):
    response = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/audit",
        headers={HEADER: subject},
    )
    assert response.status_code == 200
    return [event["action"] for event in response.json()["items"]], response


def test_project_creation_records_durable_audit(monkeypatch, seeded_database_url):
    _enable(monkeypatch, seeded_database_url)

    created = client.post(
        "/api/v1/projects",
        headers={HEADER: ALPHA_ANALYST},
        json={"external_id": "audit-project-001", "name": "Audit Project 001"},
    )
    assert created.status_code == 201
    project_id = created.json()["id"]

    audit = client.get(
        f"/api/v1/projects/{project_id}/audit",
        headers={HEADER: ALPHA_ADMIN},
    )
    assert audit.status_code == 403
    assert audit.json()["error"]["code"] == "PROJECT_ASSIGNMENT_REQUIRED"

    with psycopg.connect(seeded_database_url) as connection:
        row = connection.execute(
            "SELECT action, metadata FROM audit_events "
            "WHERE project_id = %s AND action = 'PROJECT_CREATED'",
            (project_id,),
        ).fetchone()
    assert row is not None
    assert row[0] == "PROJECT_CREATED"
    assert row[1]["external_id"] == "audit-project-001"


def test_admin_archives_and_reopens_with_policy_and_audit(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)

    analyst_denied = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/archive",
        headers={HEADER: ALPHA_ANALYST},
        json={"reason": "Not admin"},
    )
    assert analyst_denied.status_code == 403
    assert analyst_denied.json()["error"]["code"] == "ROLE_NOT_ALLOWED"

    unassigned_denied = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/archive",
        headers={HEADER: ALPHA_ADMIN_UNASSIGNED},
        json={"reason": "No project grant"},
    )
    assert unassigned_denied.status_code == 403
    assert unassigned_denied.json()["error"]["code"] == "PROJECT_ASSIGNMENT_REQUIRED"

    archived = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/archive",
        headers={HEADER: ALPHA_ADMIN},
        json={"reason": "Project closed for review"},
    )
    assert archived.status_code == 200
    body = archived.json()
    assert body["status"] == "ARCHIVED"
    assert body["archived_at"] is not None
    assert body["archive_reason"] == "Project closed for review"
    assert body["version"] == 2

    archive_again = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/archive",
        headers={HEADER: ALPHA_ADMIN},
        json={"reason": "Repeat archive"},
    )
    assert archive_again.status_code == 409
    assert archive_again.json()["error"]["code"] == "PROJECT_NOT_ACTIVE"

    reopened = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/reopen",
        headers={HEADER: ALPHA_ADMIN},
        json={"reason": "Review complete"},
    )
    assert reopened.status_code == 200
    reopened_body = reopened.json()
    assert reopened_body["status"] == "ACTIVE"
    assert reopened_body["archived_at"] is None
    assert reopened_body["archive_reason"] is None
    assert reopened_body["version"] == 3

    reopen_again = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/reopen",
        headers={HEADER: ALPHA_ADMIN},
        json={"reason": "Already active"},
    )
    assert reopen_again.status_code == 409
    assert reopen_again.json()["error"]["code"] == "PROJECT_NOT_ARCHIVED"

    actions, _ = _audit_actions()
    assert "PROJECT_ARCHIVED" in actions
    assert "PROJECT_REOPENED" in actions
    assert actions.count("PROJECT_ACTION_DENIED") >= 2


def test_archive_blocks_new_work_and_retains_approved_evidence(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    analysis, draft, approval = _approved_draft(seeded_database_url)

    archived = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/archive",
        headers={HEADER: ALPHA_ADMIN},
        json={"reason": "Freeze project"},
    )
    assert archived.status_code == 200

    blocked_analysis = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/analyses",
        headers={HEADER: ALPHA_ANALYST},
        json=SCENARIO_REQUEST,
    )
    assert blocked_analysis.status_code == 409
    assert blocked_analysis.json()["error"]["code"] == "PROJECT_ARCHIVED"

    blocked_draft = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts",
        headers={HEADER: ALPHA_ANALYST},
        json={"workflow_id": analysis["workflow_id"]},
    )
    assert blocked_draft.status_code == 409
    assert blocked_draft.json()["error"]["code"] == "PROJECT_ARCHIVED"

    retained_analysis = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/analyses/{analysis['workflow_id']}",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert retained_analysis.status_code == 200
    assert retained_analysis.json() == analysis

    retained_draft = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert retained_draft.status_code == 200
    assert retained_draft.json()["status"] == "APPROVED"

    summary = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/summary",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert summary.status_code == 200
    summary_body = summary.json()
    assert summary_body["status"] == "ARCHIVED"
    assert summary_body["workflow_run_count"] == 1
    assert summary_body["approved_draft_count"] == 1
    assert summary_body["pending_draft_count"] == 0
    assert summary_body["audit_event_count"] >= 4

    actions, _ = _audit_actions()
    assert "MAPPING_APPROVED" in actions
    assert "PROJECT_ARCHIVED" in actions

    with psycopg.connect(seeded_database_url) as connection:
        approval_row = connection.execute(
            "SELECT decision, artifact_sha256 FROM approvals WHERE id = %s",
            (approval["id"],),
        ).fetchone()
    assert approval_row == ("APPROVED", approval["artifact_sha256"])


def test_archive_blocks_reviewer_decision(monkeypatch, seeded_database_url):
    _enable(monkeypatch, seeded_database_url)
    analysis = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/analyses",
        headers={HEADER: ALPHA_ANALYST},
        json=SCENARIO_REQUEST,
    ).json()
    draft = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts",
        headers={HEADER: ALPHA_ANALYST},
        json={"workflow_id": analysis["workflow_id"]},
    ).json()
    submitted = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/submit",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "IN_REVIEW"
    client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/archive",
        headers={HEADER: ALPHA_ADMIN},
        json={"reason": "Freeze"},
    )

    denied = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "APPROVED",
            "reason": "Late approval",
            "artifact_sha256": draft["artifact_sha256"],
        },
    )
    assert denied.status_code == 409
    assert denied.json()["error"]["code"] == "PROJECT_ARCHIVED"


def test_audit_is_append_only_and_survives_new_client_and_connection(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    analysis, _draft_body, _approval_body = _approved_draft(seeded_database_url)
    actions_before, response_before = _audit_actions()

    fresh_client = TestClient(app)
    persisted = fresh_client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/audit",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert persisted.status_code == 200
    assert [event["action"] for event in persisted.json()["items"]] == actions_before

    with psycopg.connect(seeded_database_url) as connection:
        audit_id = connection.execute(
            "SELECT id FROM audit_events ORDER BY created_at, id LIMIT 1"
        ).fetchone()[0]
        with pytest.raises(psycopg.errors.RaiseException):
            connection.execute(
                "UPDATE audit_events SET action = 'TAMPERED' WHERE id = %s",
                (audit_id,),
            )
        connection.rollback()
        with pytest.raises(psycopg.errors.RaiseException):
            connection.execute(
                "DELETE FROM audit_events WHERE id = %s",
                (audit_id,),
            )

    with psycopg.connect(seeded_database_url) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM audit_events WHERE project_id = %s",
            (ALPHA_PROJECT,),
        ).fetchone()[0]
    assert count == len(actions_before)
    assert "ADVISORY_ANALYSIS_RECORDED" in actions_before


def test_audit_redacts_secret_values_and_is_tenant_scoped(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    payload = {
        **SCENARIO_REQUEST,
        "sample_rows": {
            "contacts": [
                {
                    "id": 101,
                    "email": "mira@example.test",
                    "password": "super-secret-value",
                    "api_key": "sk-testsecret123456789",
                }
            ]
        },
    }
    analysis = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/analyses",
        headers={HEADER: ALPHA_ANALYST},
        json=payload,
    )
    assert analysis.status_code == 201
    draft = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts",
        headers={HEADER: ALPHA_ANALYST},
        json={"workflow_id": analysis.json()["workflow_id"]},
    ).json()
    submitted = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/submit",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert submitted.status_code == 200
    approval = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "APPROVED",
            "reason": "Approved; password=topsecret123 token: tok_abcdef123456",
            "artifact_sha256": draft["artifact_sha256"],
        },
    )
    assert approval.status_code == 201
    archive = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/archive",
        headers={HEADER: ALPHA_ADMIN},
        json={"reason": "Close; api_key=sk-archive123456789"},
    )
    assert archive.status_code == 200

    audit_response = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/audit",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert audit_response.status_code == 200
    text = audit_response.text
    for secret in (
        "super-secret-value",
        "sk-testsecret123456789",
        "topsecret123",
        "tok_abcdef123456",
        "sk-archive123456789",
    ):
        assert secret not in text
    assert "[REDACTED]" in text

    beta_audit = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/audit",
        headers={HEADER: BETA_ANALYST},
    )
    assert beta_audit.status_code == 404
    assert beta_audit.json()["error"]["code"] == "PROJECT_NOT_FOUND"

    beta_own_audit = client.get(
        f"/api/v1/projects/{BETA_PROJECT}/audit",
        headers={HEADER: BETA_ANALYST},
    )
    assert beta_own_audit.status_code == 200
    assert beta_own_audit.json()["total"] == 0
    assert "super-secret-value" not in beta_own_audit.text
