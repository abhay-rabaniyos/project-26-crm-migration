from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from uuid import UUID

import psycopg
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
ALPHA_ADMIN = "dev.admin.alpha"
HEADER = "X-Synthetic-User-Subject"
SCENARIO_REQUEST = SCENARIOS[0].request.model_dump(mode="json")


def _enable(monkeypatch, database_url):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("APP_MODE", "enterprise")
    monkeypatch.setenv("DEV_SYNTHETIC_IDENTITY_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", database_url)


def test_lifecycle_reason_is_required_on_archive_and_reopen(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)

    missing_archive = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/archive",
        headers={HEADER: ALPHA_ADMIN},
    )
    assert missing_archive.status_code == 422
    blank_archive = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/archive",
        headers={HEADER: ALPHA_ADMIN},
        json={"reason": "   "},
    )
    assert blank_archive.status_code == 422

    archived = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/archive",
        headers={HEADER: ALPHA_ADMIN},
        json={"reason": "Close project"},
    )
    assert archived.status_code == 200

    missing_reopen = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/reopen",
        headers={HEADER: ALPHA_ADMIN},
    )
    assert missing_reopen.status_code == 422
    blank_reopen = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/reopen",
        headers={HEADER: ALPHA_ADMIN},
        json={"reason": "   "},
    )
    assert blank_reopen.status_code == 422

    scope = ScopeContext(
        tenant_id=UUID(ALPHA_TENANT),
        membership_id=UUID("10000000-0000-4000-8000-000000000007"),
        user_id=UUID("a0000000-0000-4000-8000-000000000007"),
        role="ADMIN",
    )
    with open_connection(seeded_database_url) as connection:
        try:
            workspace.reopen_project(
                connection,
                scope,
                UUID(ALPHA_PROJECT),
                reason="   ",
            )
        except ApiError as exc:
            assert exc.status_code == 422
            assert exc.code == "LIFECYCLE_REASON_REQUIRED"
        else:
            raise AssertionError("blank lifecycle reason was accepted")


def test_concurrent_archive_attempts_allow_one_transition(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    barrier = Barrier(2)

    def archive():
        local_client = TestClient(app)
        barrier.wait(timeout=10)
        return local_client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/archive",
            headers={HEADER: ALPHA_ADMIN},
            json={"reason": "Concurrent archive"},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _index: archive(), range(2)))

    assert sorted(response.status_code for response in responses) == [200, 409]
    denied = next(response for response in responses if response.status_code == 409)
    assert denied.json()["error"]["code"] == "PROJECT_NOT_ACTIVE"

    with psycopg.connect(seeded_database_url) as connection:
        status, version = connection.execute(
            "SELECT status, version FROM projects WHERE id = %s",
            (ALPHA_PROJECT,),
        ).fetchone()
        archive_events = connection.execute(
            "SELECT COUNT(*) FROM audit_events "
            "WHERE project_id = %s AND action = 'PROJECT_ARCHIVED'",
            (ALPHA_PROJECT,),
        ).fetchone()[0]
    assert (status, version) == ("ARCHIVED", 2)
    assert archive_events == 1


def test_concurrent_reopen_attempts_allow_one_transition(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    archived = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/archive",
        headers={HEADER: ALPHA_ADMIN},
        json={"reason": "Archive before concurrent reopen"},
    )
    assert archived.status_code == 200
    barrier = Barrier(2)

    def reopen():
        local_client = TestClient(app)
        barrier.wait(timeout=10)
        return local_client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/reopen",
            headers={HEADER: ALPHA_ADMIN},
            json={"reason": "Concurrent reopen"},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _index: reopen(), range(2)))

    assert sorted(response.status_code for response in responses) == [200, 409]
    denied = next(response for response in responses if response.status_code == 409)
    assert denied.json()["error"]["code"] == "PROJECT_NOT_ARCHIVED"

    with psycopg.connect(seeded_database_url) as connection:
        status, version = connection.execute(
            "SELECT status, version FROM projects WHERE id = %s",
            (ALPHA_PROJECT,),
        ).fetchone()
        reopen_events = connection.execute(
            "SELECT COUNT(*) FROM audit_events "
            "WHERE project_id = %s AND action = 'PROJECT_REOPENED'",
            (ALPHA_PROJECT,),
        ).fetchone()[0]
    assert (status, version) == ("ACTIVE", 3)
    assert reopen_events == 1


def test_archive_wins_against_in_flight_analysis_without_new_evidence(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    started = Event()
    release = Event()
    original_advisory = workspace.run_advisory_analysis

    def delayed_advisory(request, *, record_legacy_audit=False):
        started.set()
        assert release.wait(timeout=10)
        return original_advisory(
            request,
            record_legacy_audit=record_legacy_audit,
        )

    monkeypatch.setattr(workspace, "run_advisory_analysis", delayed_advisory)

    def analyze():
        local_client = TestClient(app)
        return local_client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/analyses",
            headers={HEADER: ALPHA_ANALYST},
            json=SCENARIO_REQUEST,
        )

    with ThreadPoolExecutor(max_workers=1) as pool:
        analysis_future = pool.submit(analyze)
        assert started.wait(timeout=10)
        archived = client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/archive",
            headers={HEADER: ALPHA_ADMIN},
            json={"reason": "Archive while analysis is in flight"},
        )
        assert archived.status_code == 200
        release.set()
        analysis_response = analysis_future.result(timeout=15)

    assert analysis_response.status_code == 409
    assert analysis_response.json()["error"]["code"] == "PROJECT_ARCHIVED"

    with psycopg.connect(seeded_database_url) as connection:
        run_count = connection.execute(
            "SELECT COUNT(*) FROM workflow_runs WHERE project_id = %s",
            (ALPHA_PROJECT,),
        ).fetchone()[0]
        denied = connection.execute(
            "SELECT metadata FROM audit_events "
            "WHERE project_id = %s AND action = 'PROJECT_ACTION_DENIED' "
            "AND metadata ->> 'reason_code' = 'PROJECT_ARCHIVED'",
            (ALPHA_PROJECT,),
        ).fetchall()
    assert run_count == 0
    assert len(denied) >= 1
