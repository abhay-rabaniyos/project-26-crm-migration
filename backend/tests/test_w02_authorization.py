from __future__ import annotations

import psycopg
import pytest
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
ALPHA_ADMIN = "dev.admin.alpha"
ALPHA_ADMIN_UNASSIGNED = "dev.admin.unassigned.alpha"
ALPHA_OPERATOR = "dev.operator.alpha"
REVIEWER_MEMBERSHIP = "10000000-0000-4000-8000-000000000002"
OPERATOR_MEMBERSHIP = "10000000-0000-4000-8000-000000000009"
OPERATOR_USER = "a0000000-0000-4000-8000-000000000009"
HEADER = "X-Synthetic-User-Subject"
SCENARIO_REQUEST = SCENARIOS[0].request.model_dump(mode="json")


def _enable(monkeypatch, database_url):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("APP_MODE", "enterprise")
    monkeypatch.setenv("DEV_SYNTHETIC_IDENTITY_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", database_url)


def _analyze(database_url, project_id=ALPHA_PROJECT, subject=ALPHA_ANALYST):
    return client.post(
        f"/api/v1/projects/{project_id}/analyses",
        headers={HEADER: subject},
        json=SCENARIO_REQUEST,
    )


def _draft(database_url, workflow_id, subject=ALPHA_ANALYST, project_id=ALPHA_PROJECT):
    return client.post(
        f"/api/v1/projects/{project_id}/mapping-drafts",
        headers={HEADER: subject},
        json={"workflow_id": workflow_id},
    )


def _submit(draft_id, subject=ALPHA_ANALYST, project_id=ALPHA_PROJECT):
    return client.post(
        f"/api/v1/projects/{project_id}/mapping-drafts/{draft_id}/submit",
        headers={HEADER: subject},
    )


def test_analyst_can_draft_but_cannot_approve(monkeypatch, seeded_database_url):
    _enable(monkeypatch, seeded_database_url)
    analysis = _analyze(seeded_database_url)
    assert analysis.status_code == 201
    workflow_id = analysis.json()["workflow_id"]

    draft = _draft(seeded_database_url, workflow_id)
    assert draft.status_code == 201
    draft_body = draft.json()
    assert draft_body["status"] == "DRAFT"
    assert draft_body["author_membership_id"] == "10000000-0000-4000-8000-000000000001"
    assert draft_body["artifact_sha256"]
    assert draft_body["workflow_run_id"]

    denied = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft_body['id']}/approvals",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "decision": "APPROVED",
            "reason": "Self decision attempt",
            "artifact_sha256": draft_body["artifact_sha256"],
        },
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "ROLE_NOT_ALLOWED"

    audit = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/audit",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert audit.status_code == 200
    actions = [event["action"] for event in audit.json()["items"]]
    assert "MAPPING_DRAFT_CREATED" in actions
    assert "PROJECT_ACTION_DENIED" in actions


def test_reviewer_can_approve_another_users_mapping_draft(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    workflow_id = _analyze(seeded_database_url).json()["workflow_id"]
    draft = _draft(seeded_database_url, workflow_id).json()
    submitted = _submit(draft["id"])
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "IN_REVIEW"

    approved = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "APPROVED",
            "reason": "Evidence checked",
            "artifact_sha256": draft["artifact_sha256"],
        },
    )

    assert approved.status_code == 201
    approval = approved.json()
    assert approval["decision"] == "APPROVED"
    assert approval["draft_id"] == draft["id"]
    assert approval["artifact_sha256"] == draft["artifact_sha256"]
    assert approval["author_user_id"] != approval["approver_user_id"]
    assert approval["approver_membership_id"] == REVIEWER_MEMBERSHIP

    stored = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert stored.status_code == 200
    assert stored.json()["status"] == "APPROVED"

    second_decision = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "REJECTED",
            "reason": "Too late",
            "artifact_sha256": draft["artifact_sha256"],
        },
    )
    assert second_decision.status_code == 409
    assert second_decision.json()["error"]["code"] == "MAPPING_ALREADY_DECIDED"

    audit = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/audit",
        headers={HEADER: ALPHA_ANALYST},
    )
    actions = [event["action"] for event in audit.json()["items"]]
    assert "MAPPING_APPROVED" in actions
    assert "MAPPING_APPROVAL_DENIED" in actions


def test_reviewer_cannot_approve_own_draft(monkeypatch, seeded_database_url):
    _enable(monkeypatch, seeded_database_url)
    with psycopg.connect(seeded_database_url, autocommit=True) as connection:
        connection.execute(
            "UPDATE memberships SET role = 'ANALYST' WHERE id = %s",
            (REVIEWER_MEMBERSHIP,),
        )
        connection.execute(
            "UPDATE project_grants SET grant_role = 'ANALYST' "
            "WHERE membership_id = %s AND project_id = %s",
            (REVIEWER_MEMBERSHIP, ALPHA_PROJECT),
        )

    workflow_id = _analyze(seeded_database_url, subject=ALPHA_REVIEWER).json()[
        "workflow_id"
    ]
    draft = _draft(
        seeded_database_url, workflow_id, subject=ALPHA_REVIEWER
    ).json()
    submitted = _submit(draft["id"], subject=ALPHA_REVIEWER)
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "IN_REVIEW"

    with psycopg.connect(seeded_database_url, autocommit=True) as connection:
        connection.execute(
            "UPDATE memberships SET role = 'REVIEWER' WHERE id = %s",
            (REVIEWER_MEMBERSHIP,),
        )
        connection.execute(
            "UPDATE project_grants SET grant_role = 'REVIEWER' "
            "WHERE membership_id = %s AND project_id = %s",
            (REVIEWER_MEMBERSHIP, ALPHA_PROJECT),
        )

    denied = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "APPROVED",
            "reason": "Own draft",
            "artifact_sha256": draft["artifact_sha256"],
        },
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "SELF_APPROVAL_FORBIDDEN"

    with psycopg.connect(seeded_database_url) as connection:
        status = connection.execute(
            "SELECT status FROM mapping_drafts WHERE id = %s",
            (draft["id"],),
        ).fetchone()[0]
    assert status == "IN_REVIEW"


def test_operator_cannot_approve_any_run_including_own(monkeypatch, seeded_database_url):
    _enable(monkeypatch, seeded_database_url)
    workflow_id = _analyze(seeded_database_url).json()["workflow_id"]
    with psycopg.connect(seeded_database_url, autocommit=True) as connection:
        run_id = connection.execute(
            "SELECT id FROM workflow_runs WHERE workflow_id = %s",
            (workflow_id,),
        ).fetchone()[0]
        draft_id = connection.execute(
            """
            INSERT INTO mapping_drafts (
                tenant_id,
                project_id,
                workflow_run_id,
                author_membership_id,
                author_user_id,
                artifact_sha256
            )
            VALUES (
                '11111111-1111-4111-8111-111111111111',
                %s, %s, %s, %s, %s
            )
            RETURNING id
            """,
            (
                ALPHA_PROJECT,
                run_id,
                OPERATOR_MEMBERSHIP,
                OPERATOR_USER,
                "a" * 64,
            ),
        ).fetchone()[0]

    denied = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft_id}/approvals",
        headers={HEADER: ALPHA_OPERATOR},
        json={
            "decision": "APPROVED",
            "reason": "Operator self approval",
            "artifact_sha256": "a" * 64,
        },
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "ROLE_NOT_ALLOWED"

    operator_analysis = _analyze(seeded_database_url, subject=ALPHA_OPERATOR)
    assert operator_analysis.status_code == 403
    assert operator_analysis.json()["error"]["code"] == "ROLE_NOT_ALLOWED"


def test_admin_cannot_bypass_project_assignment_or_approve(monkeypatch, seeded_database_url):
    _enable(monkeypatch, seeded_database_url)
    workflow_id = _analyze(seeded_database_url).json()["workflow_id"]
    draft = _draft(seeded_database_url, workflow_id).json()

    unassigned_audit = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/audit",
        headers={HEADER: ALPHA_ADMIN_UNASSIGNED},
    )
    assert unassigned_audit.status_code == 403
    assert (
        unassigned_audit.json()["error"]["code"] == "PROJECT_ASSIGNMENT_REQUIRED"
    )

    unassigned_archive = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/archive",
        headers={HEADER: ALPHA_ADMIN_UNASSIGNED},
        json={"reason": "No assignment"},
    )
    assert unassigned_archive.status_code == 403
    assert (
        unassigned_archive.json()["error"]["code"] == "PROJECT_ASSIGNMENT_REQUIRED"
    )

    admin_approval = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/approvals",
        headers={HEADER: ALPHA_ADMIN},
        json={
            "decision": "APPROVED",
            "reason": "Admin bypass attempt",
            "artifact_sha256": draft["artifact_sha256"],
        },
    )
    assert admin_approval.status_code == 403
    assert admin_approval.json()["error"]["code"] == "ROLE_NOT_ALLOWED"

    admin_analysis = _analyze(seeded_database_url, subject=ALPHA_ADMIN)
    assert admin_analysis.status_code == 403
    assert admin_analysis.json()["error"]["code"] == "ROLE_NOT_ALLOWED"


def test_direct_api_denies_cross_tenant_and_unassigned_project_access(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)

    cross_tenant = _analyze(
        seeded_database_url,
        project_id=ALPHA_PROJECT,
        subject=BETA_ANALYST,
    )
    assert cross_tenant.status_code == 404
    assert cross_tenant.json()["error"]["code"] == "PROJECT_NOT_FOUND"

    unassigned_project = _analyze(
        seeded_database_url,
        project_id=ALPHA_SECOND_PROJECT,
        subject=ALPHA_ANALYST,
    )
    assert unassigned_project.status_code == 403
    assert (
        unassigned_project.json()["error"]["code"]
        == "PROJECT_ASSIGNMENT_REQUIRED"
    )

    beta_own = _analyze(
        seeded_database_url,
        project_id=BETA_PROJECT,
        subject=BETA_ANALYST,
    )
    assert beta_own.status_code == 201


def test_reviewer_rejection_requires_reason_and_is_final(monkeypatch, seeded_database_url):
    _enable(monkeypatch, seeded_database_url)
    workflow_id = _analyze(seeded_database_url).json()["workflow_id"]
    draft = _draft(seeded_database_url, workflow_id).json()
    assert _submit(draft["id"]).status_code == 200

    missing_reason = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "REJECTED",
            "reason": "   ",
            "artifact_sha256": draft["artifact_sha256"],
        },
    )
    assert missing_reason.status_code == 422

    rejected = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "REJECTED",
            "reason": "Unresolved mapping evidence",
            "artifact_sha256": draft["artifact_sha256"],
        },
    )
    assert rejected.status_code == 201
    assert rejected.json()["decision"] == "REJECTED"

    fetched = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}",
        headers={HEADER: ALPHA_REVIEWER},
    )
    assert fetched.json()["status"] == "REJECTED"


def test_database_rejects_same_user_as_author_and_approver(seeded_database_url):
    with psycopg.connect(seeded_database_url) as connection:
        with pytest.raises(psycopg.errors.CheckViolation) as exc_info:
            connection.execute(
                """
                INSERT INTO approvals (
                    tenant_id,
                    project_id,
                    draft_id,
                    artifact_sha256,
                    author_user_id,
                    approver_membership_id,
                    approver_user_id,
                    decision,
                    reason
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'APPROVED', 'Invalid')
                """,
                (
                    "11111111-1111-4111-8111-111111111111",
                    ALPHA_PROJECT,
                    "99999999-9999-4999-8999-999999999999",
                    "b" * 64,
                    OPERATOR_USER,
                    OPERATOR_MEMBERSHIP,
                    OPERATOR_USER,
                ),
            )
        assert (
            exc_info.value.diag.constraint_name
            == "approvals_independent_reviewer_check"
        )
