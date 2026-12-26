from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.data.scenarios import SCENARIOS
from app.db.connection import open_connection
from app.errors import ApiError
from app.main import app
from app.scope.context import ScopeContext
from app.services import workspace

client = TestClient(app)

ALPHA_TENANT = "11111111-1111-4111-8111-111111111111"
ALPHA_PROJECT = "20000000-0000-4000-8000-000000000001"
ALPHA_ANALYST = "dev.analyst.alpha"
ALPHA_REVIEWER = "dev.reviewer.alpha"
ALPHA_ADMIN = "dev.admin.alpha"
HEADER = "X-Synthetic-User-Subject"
SCENARIO_REQUEST = SCENARIOS[0].request.model_dump(mode="json")

ALPHA_ANALYST_USER = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
ALPHA_REVIEWER_USER = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
ALPHA_ANALYST_MEMBERSHIP = "10000000-0000-4000-8000-000000000001"
ALPHA_REVIEWER_MEMBERSHIP = "10000000-0000-4000-8000-000000000002"


def _enable(monkeypatch, database_url):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("APP_MODE", "enterprise")
    monkeypatch.setenv("DEV_SYNTHETIC_IDENTITY_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", database_url)


def _analyze(database_url):
    response = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/analyses",
        headers={HEADER: ALPHA_ANALYST},
        json=SCENARIO_REQUEST,
    )
    assert response.status_code == 201
    return response.json()


def _draft(workflow_id):
    response = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts",
        headers={HEADER: ALPHA_ANALYST},
        json={"workflow_id": workflow_id},
    )
    assert response.status_code == 201
    return response.json()


def _approval_body(draft, decision="APPROVED", reason="Approved after review"):
    return {
        "decision": decision,
        "reason": reason,
        "artifact_sha256": draft["artifact_sha256"],
    }


def test_stale_artifact_digest_is_rejected_and_audited(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    analysis = _analyze(seeded_database_url)
    draft = _draft(analysis["workflow_id"])
    submitted = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/submit",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "IN_REVIEW"

    response = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "decision": "APPROVED",
            "reason": "Approving an old view",
            "artifact_sha256": "0" * 64,
        },
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "STALE_MAPPING_ARTIFACT"

    with psycopg.connect(seeded_database_url) as connection:
        approval_count = connection.execute(
            "SELECT COUNT(*) FROM approvals WHERE draft_id = %s",
            (draft["id"],),
        ).fetchone()[0]
        status = connection.execute(
            "SELECT status FROM mapping_drafts WHERE id = %s",
            (draft["id"],),
        ).fetchone()[0]
        audit = connection.execute(
            "SELECT action, metadata FROM audit_events "
            "WHERE project_id = %s AND action = 'MAPPING_APPROVAL_DENIED' "
            "ORDER BY created_at DESC LIMIT 1",
            (ALPHA_PROJECT,),
        ).fetchone()
    assert approval_count == 0
    assert status == "IN_REVIEW"
    assert audit is not None
    assert audit[1]["reason_code"] == "STALE_MAPPING_ARTIFACT"


def test_direct_database_rejects_identity_and_artifact_mismatches(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    analysis = _analyze(seeded_database_url)
    draft = _draft(analysis["workflow_id"])
    submitted = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/submit",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert submitted.status_code == 200

    with psycopg.connect(seeded_database_url) as connection:
        run_id = connection.execute(
            "SELECT id FROM workflow_runs WHERE workflow_id = %s",
            (analysis["workflow_id"],),
        ).fetchone()[0]

        with pytest.raises(psycopg.errors.ForeignKeyViolation) as exc_info:
            connection.execute(
                """
                INSERT INTO mapping_drafts (
                    tenant_id, project_id, workflow_run_id,
                    author_membership_id, author_user_id, artifact_sha256
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    ALPHA_TENANT,
                    ALPHA_PROJECT,
                    run_id,
                    ALPHA_ANALYST_MEMBERSHIP,
                    ALPHA_REVIEWER_USER,
                    "c" * 64,
                ),
            )
        assert (
            exc_info.value.diag.constraint_name
            == "mapping_drafts_author_identity_fk"
        )
        connection.rollback()

        with pytest.raises(psycopg.errors.ForeignKeyViolation) as exc_info:
            connection.execute(
                """
                INSERT INTO approvals (
                    tenant_id, project_id, draft_id, artifact_sha256,
                    author_user_id, approver_membership_id, approver_user_id,
                    decision, reason
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'APPROVED', 'Wrong artifact')
                """,
                (
                    ALPHA_TENANT,
                    ALPHA_PROJECT,
                    draft["id"],
                    "d" * 64,
                    ALPHA_ANALYST_USER,
                    ALPHA_REVIEWER_MEMBERSHIP,
                    ALPHA_REVIEWER_USER,
                ),
            )
        assert exc_info.value.diag.constraint_name == "approvals_draft_binding_fk"
        connection.rollback()

        with pytest.raises(psycopg.errors.ForeignKeyViolation) as exc_info:
            connection.execute(
                """
                INSERT INTO approvals (
                    tenant_id, project_id, draft_id, artifact_sha256,
                    author_user_id, approver_membership_id, approver_user_id,
                    decision, reason
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'APPROVED', 'Wrong author')
                """,
                (
                    ALPHA_TENANT,
                    ALPHA_PROJECT,
                    draft["id"],
                    draft["artifact_sha256"],
                    "a0000000-0000-4000-8000-000000000009",
                    ALPHA_REVIEWER_MEMBERSHIP,
                    ALPHA_REVIEWER_USER,
                ),
            )
        assert exc_info.value.diag.constraint_name == "approvals_draft_binding_fk"
        connection.rollback()

        with pytest.raises(psycopg.errors.ForeignKeyViolation) as exc_info:
            connection.execute(
                """
                INSERT INTO approvals (
                    tenant_id, project_id, draft_id, artifact_sha256,
                    author_user_id, approver_membership_id, approver_user_id,
                    decision, reason
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'APPROVED', 'Wrong approver')
                """,
                (
                    ALPHA_TENANT,
                    ALPHA_PROJECT,
                    draft["id"],
                    draft["artifact_sha256"],
                    ALPHA_ANALYST_USER,
                    ALPHA_REVIEWER_MEMBERSHIP,
                    "a0000000-0000-4000-8000-000000000009",
                ),
            )
        assert (
            exc_info.value.diag.constraint_name
            == "approvals_approver_identity_fk"
        )
        connection.rollback()

        with pytest.raises(psycopg.errors.ForeignKeyViolation) as exc_info:
            connection.execute(
                """
                INSERT INTO audit_events (
                    tenant_id, project_id, actor_user_id, actor_membership_id,
                    action, entity_type
                )
                VALUES (%s, %s, %s, %s, 'FORGED_EVENT', 'PROJECT')
                """,
                (
                    ALPHA_TENANT,
                    ALPHA_PROJECT,
                    "a0000000-0000-4000-8000-000000000009",
                    ALPHA_ANALYST_MEMBERSHIP,
                ),
            )
        assert exc_info.value.diag.constraint_name == "audit_events_actor_identity_fk"
        connection.rollback()


def test_service_rejects_forged_scope_identity_membership_mismatch(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    analysis = _analyze(seeded_database_url)
    draft = _draft(analysis["workflow_id"])

    forged_scope = ScopeContext(
        tenant_id=UUID(ALPHA_TENANT),
        membership_id=UUID(ALPHA_REVIEWER_MEMBERSHIP),
        user_id=UUID(ALPHA_ANALYST_USER),
        role="REVIEWER",
    )
    with open_connection(seeded_database_url) as connection:
        with pytest.raises(ApiError) as exc_info:
            workspace.decide_mapping_draft(
                connection,
                forged_scope,
                UUID(ALPHA_PROJECT),
                UUID(draft["id"]),
                decision="APPROVED",
                reason="Forged membership",
                artifact_sha256=draft["artifact_sha256"],
            )
    assert exc_info.value.status_code == 403
    assert exc_info.value.code == "IDENTITY_MEMBERSHIP_MISMATCH"

    mismatch_role_scope = ScopeContext(
        tenant_id=UUID(ALPHA_TENANT),
        membership_id=UUID(ALPHA_REVIEWER_MEMBERSHIP),
        user_id=UUID(ALPHA_REVIEWER_USER),
        role="ANALYST",
    )
    with open_connection(seeded_database_url) as connection:
        with pytest.raises(ApiError) as exc_info:
            workspace.decide_mapping_draft(
                connection,
                mismatch_role_scope,
                UUID(ALPHA_PROJECT),
                UUID(draft["id"]),
                decision="APPROVED",
                reason="Forged role",
                artifact_sha256=draft["artifact_sha256"],
            )
    assert exc_info.value.code == "IDENTITY_MEMBERSHIP_MISMATCH"

    with psycopg.connect(seeded_database_url) as connection:
        approval_count = connection.execute(
            "SELECT COUNT(*) FROM approvals WHERE draft_id = %s",
            (draft["id"],),
        ).fetchone()[0]
    assert approval_count == 0


def test_concurrent_approvals_allow_exactly_one_final_decision(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    analysis = _analyze(seeded_database_url)
    draft = _draft(analysis["workflow_id"])
    submitted = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/submit",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "IN_REVIEW"
    barrier = Barrier(2)

    def approve():
        local_client = TestClient(app)
        barrier.wait(timeout=10)
        return local_client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/approvals",
            headers={HEADER: ALPHA_REVIEWER},
            json=_approval_body(draft, reason="Concurrent approval"),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _index: approve(), range(2)))

    statuses = sorted(response.status_code for response in responses)
    assert statuses == [201, 409]
    denied = next(response for response in responses if response.status_code == 409)
    assert denied.json()["error"]["code"] == "MAPPING_ALREADY_DECIDED"

    with psycopg.connect(seeded_database_url) as connection:
        approvals = connection.execute(
            "SELECT decision FROM approvals WHERE draft_id = %s",
            (draft["id"],),
        ).fetchall()
        draft_status = connection.execute(
            "SELECT status FROM mapping_drafts WHERE id = %s",
            (draft["id"],),
        ).fetchone()[0]
        audit_actions = [
            row[0]
            for row in connection.execute(
                "SELECT action FROM audit_events WHERE project_id = %s",
                (ALPHA_PROJECT,),
            ).fetchall()
        ]
    assert approvals == [("APPROVED",)]
    assert draft_status == "APPROVED"
    assert audit_actions.count("MAPPING_APPROVED") == 1
    assert audit_actions.count("MAPPING_APPROVAL_DENIED") >= 1


def test_submission_transition_controls_reviewer_decision(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    analysis = _analyze(seeded_database_url)
    draft = _draft(analysis["workflow_id"])

    premature = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json=_approval_body(draft, reason="Decision before submission"),
    )
    assert premature.status_code == 409
    assert premature.json()["error"]["code"] == "MAPPING_NOT_IN_REVIEW"

    reviewer_submit = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/submit",
        headers={HEADER: ALPHA_REVIEWER},
    )
    assert reviewer_submit.status_code == 403
    assert reviewer_submit.json()["error"]["code"] == "ROLE_NOT_ALLOWED"

    submitted = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/submit",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "IN_REVIEW"
    assert submitted.json()["artifact_sha256"] == draft["artifact_sha256"]

    duplicate_submit = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/submit",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert duplicate_submit.status_code == 409
    assert duplicate_submit.json()["error"]["code"] == "MAPPING_ALREADY_SUBMITTED"

    approved = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json=_approval_body(draft),
    )
    assert approved.status_code == 201

    submit_after_decision = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/submit",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert submit_after_decision.status_code == 409
    assert submit_after_decision.json()["error"]["code"] == "MAPPING_ALREADY_DECIDED"

    with psycopg.connect(seeded_database_url) as connection:
        draft_status = connection.execute(
            "SELECT status FROM mapping_drafts WHERE id = %s",
            (draft["id"],),
        ).fetchone()[0]
        approval_count = connection.execute(
            "SELECT COUNT(*) FROM approvals WHERE draft_id = %s",
            (draft["id"],),
        ).fetchone()[0]
        actions = [
            row[0]
            for row in connection.execute(
                "SELECT action FROM audit_events WHERE project_id = %s",
                (ALPHA_PROJECT,),
            ).fetchall()
        ]
    assert draft_status == "APPROVED"
    assert approval_count == 1
    assert "MAPPING_DRAFT_SUBMITTED" in actions
    assert "MAPPING_SUBMISSION_DENIED" in actions
    assert actions.count("MAPPING_APPROVAL_DENIED") >= 1


def test_direct_database_enforces_submission_transition(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    analysis = _analyze(seeded_database_url)
    draft = _draft(analysis["workflow_id"])

    with psycopg.connect(seeded_database_url) as connection:
        with pytest.raises(psycopg.errors.RaiseException, match="DRAFT to IN_REVIEW"):
            connection.execute(
                "UPDATE mapping_drafts SET status = 'APPROVED' WHERE id = %s",
                (draft["id"],),
            )
        connection.rollback()

        with pytest.raises(psycopg.errors.RaiseException, match="MAPPING_NOT_IN_REVIEW"):
            connection.execute(
                """
                INSERT INTO approvals (
                    tenant_id, project_id, draft_id, artifact_sha256,
                    author_user_id, approver_membership_id, approver_user_id,
                    decision, reason
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'APPROVED', 'Direct write')
                """,
                (
                    ALPHA_TENANT,
                    ALPHA_PROJECT,
                    draft["id"],
                    draft["artifact_sha256"],
                    ALPHA_ANALYST_USER,
                    ALPHA_REVIEWER_MEMBERSHIP,
                    ALPHA_REVIEWER_USER,
                ),
            )
        connection.rollback()

        connection.execute(
            "UPDATE mapping_drafts SET status = 'IN_REVIEW' WHERE id = %s",
            (draft["id"],),
        )
        with pytest.raises(psycopg.errors.RaiseException, match="APPROVED or REJECTED"):
            connection.execute(
                "UPDATE mapping_drafts SET status = 'DRAFT' WHERE id = %s",
                (draft["id"],),
            )
        connection.rollback()


def test_evidence_and_decisions_are_immutable_through_direct_database_writes(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    analysis = _analyze(seeded_database_url)
    draft = _draft(analysis["workflow_id"])
    submitted = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/submit",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert submitted.status_code == 200
    approval = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft['id']}/approvals",
        headers={HEADER: ALPHA_REVIEWER},
        json=_approval_body(draft),
    )
    assert approval.status_code == 201

    with psycopg.connect(seeded_database_url) as connection:
        with pytest.raises(psycopg.errors.RaiseException):
            connection.execute(
                "UPDATE workflow_runs SET status = 'BLOCKED' WHERE workflow_id = %s",
                (analysis["workflow_id"],),
            )
        connection.rollback()

        with pytest.raises(psycopg.errors.RaiseException):
            connection.execute(
                "UPDATE approvals SET reason = 'Changed' WHERE id = %s",
                (approval.json()["id"],),
            )
        connection.rollback()

        with pytest.raises(psycopg.errors.RaiseException):
            connection.execute(
                "DELETE FROM approvals WHERE id = %s",
                (approval.json()["id"],),
            )
        connection.rollback()

        with pytest.raises(psycopg.errors.RaiseException):
            connection.execute(
                "UPDATE mapping_drafts SET status = 'REJECTED' WHERE id = %s",
                (draft["id"],),
            )
        connection.rollback()

        with pytest.raises(psycopg.errors.RaiseException):
            connection.execute(
                "UPDATE mapping_drafts SET artifact_sha256 = %s WHERE id = %s",
                ("e" * 64, draft["id"]),
            )
        connection.rollback()

        with pytest.raises(psycopg.errors.RaiseException):
            connection.execute(
                "DELETE FROM mapping_drafts WHERE id = %s",
                (draft["id"],),
            )
        connection.rollback()


def test_direct_database_rejects_new_work_for_archived_project(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    analysis = _analyze(seeded_database_url)
    draft = _draft(analysis["workflow_id"])
    archived = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/archive",
        headers={HEADER: ALPHA_ADMIN},
        json={"reason": "Archive for direct write test"},
    )
    assert archived.status_code == 200

    with psycopg.connect(seeded_database_url) as connection:
        run_id = connection.execute(
            "SELECT id FROM workflow_runs WHERE workflow_id = %s",
            (analysis["workflow_id"],),
        ).fetchone()[0]

        with pytest.raises(psycopg.errors.RaiseException, match="PROJECT_ARCHIVED"):
            connection.execute(
                """
                INSERT INTO workflow_runs (
                    tenant_id, project_id, workflow_id,
                    requested_by_membership_id, source_schema_name,
                    destination_schema_name, status, route_name,
                    result_sha256, result
                )
                VALUES (%s, %s, 'archived-direct-run', %s, 'source', 'target',
                        'READY', 'READY_CONTINUE', 'f', '{}'::jsonb)
                """,
                (ALPHA_TENANT, ALPHA_PROJECT, ALPHA_ANALYST_MEMBERSHIP),
            )
        connection.rollback()

        with pytest.raises(psycopg.errors.RaiseException, match="PROJECT_ARCHIVED"):
            connection.execute(
                """
                INSERT INTO mapping_drafts (
                    tenant_id, project_id, workflow_run_id,
                    author_membership_id, author_user_id, artifact_sha256
                )
                VALUES (%s, %s, %s, %s, %s, 'f')
                """,
                (
                    ALPHA_TENANT,
                    ALPHA_PROJECT,
                    run_id,
                    ALPHA_ANALYST_MEMBERSHIP,
                    ALPHA_ANALYST_USER,
                ),
            )
        connection.rollback()

        with pytest.raises(psycopg.errors.RaiseException, match="PROJECT_ARCHIVED"):
            connection.execute(
                """
                INSERT INTO approvals (
                    tenant_id, project_id, draft_id, artifact_sha256,
                    author_user_id, approver_membership_id, approver_user_id,
                    decision, reason
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'APPROVED', 'Archived')
                """,
                (
                    ALPHA_TENANT,
                    ALPHA_PROJECT,
                    draft["id"],
                    draft["artifact_sha256"],
                    ALPHA_ANALYST_USER,
                    ALPHA_REVIEWER_MEMBERSHIP,
                    ALPHA_REVIEWER_USER,
                ),
            )
        connection.rollback()
