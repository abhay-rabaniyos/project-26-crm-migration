from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

ALPHA_TENANT = "11111111-1111-4111-8111-111111111111"
BETA_TENANT = "22222222-2222-4222-8222-222222222222"
ALPHA_PROJECT_CRM = "20000000-0000-4000-8000-000000000001"
ALPHA_PROJECT_SECOND = "20000000-0000-4000-8000-000000000002"
BETA_PROJECT_CRM = "20000000-0000-4000-8000-000000000003"
ALPHA_MEMBERSHIP = "10000000-0000-4000-8000-000000000001"
ALPHA_ANALYST = "dev.analyst.alpha"
BETA_ANALYST = "dev.analyst.beta"
DISABLED_ALPHA = "dev.disabled.alpha"
MULTI_TENANT = "dev.multi.tenant"
NO_MEMBERSHIP = "dev.no.membership"
HEADER = "X-Synthetic-User-Subject"


def _enable_dev_identity(monkeypatch, database_url):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("APP_MODE", "enterprise")
    monkeypatch.setenv("DEV_SYNTHETIC_IDENTITY_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", database_url)


def test_missing_database_url_returns_stable_503(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("APP_MODE", "enterprise")
    monkeypatch.setenv("DEV_SYNTHETIC_IDENTITY_ENABLED", "true")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    response = client.get(
        "/api/v1/projects",
        headers={HEADER: ALPHA_ANALYST, "X-Correlation-ID": "corr-w01-missing-db"},
    )

    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "DATABASE_NOT_CONFIGURED"
    assert error["correlation_id"] == "corr-w01-missing-db"
    assert response.headers["X-Correlation-ID"] == "corr-w01-missing-db"


def test_legacy_synthetic_demo_works_without_database_url(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("APP_MODE", "synthetic_demo")
    monkeypatch.delenv("DEV_SYNTHETIC_IDENTITY_ENABLED", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert client.get("/api/scenarios").status_code == 200
    assert client.get("/api/audit").status_code == 200


@pytest.mark.parametrize("app_env", ["production", "staging", "test"])
def test_synthetic_identity_fails_closed_outside_development(
    monkeypatch, seeded_database_url, app_env
):
    monkeypatch.setenv("APP_ENV", app_env)
    monkeypatch.setenv("APP_MODE", "enterprise")
    monkeypatch.setenv("DEV_SYNTHETIC_IDENTITY_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", seeded_database_url)

    response = client.get("/api/v1/projects", headers={HEADER: ALPHA_ANALYST})

    assert response.status_code == 403
    error = response.json()["error"]
    assert error["code"] == "SYNTHETIC_IDENTITY_DISABLED"
    assert error["correlation_id"] == response.headers["X-Correlation-ID"]


def test_production_without_identity_header_is_unauthenticated(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("APP_MODE", "enterprise")
    monkeypatch.delenv("DEV_SYNTHETIC_IDENTITY_ENABLED", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    response = client.get("/api/v1/projects")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"


def test_development_identity_requires_explicit_flag(monkeypatch, seeded_database_url):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("APP_MODE", "enterprise")
    monkeypatch.delenv("DEV_SYNTHETIC_IDENTITY_ENABLED", raising=False)
    monkeypatch.setenv("DATABASE_URL", seeded_database_url)

    response = client.get("/api/v1/projects", headers={HEADER: ALPHA_ANALYST})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "SYNTHETIC_IDENTITY_DISABLED"


def test_development_identity_missing_header_is_denied(monkeypatch, seeded_database_url):
    _enable_dev_identity(monkeypatch, seeded_database_url)

    response = client.get("/api/v1/projects")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"


def test_unknown_identity_is_denied(monkeypatch, seeded_database_url):
    _enable_dev_identity(monkeypatch, seeded_database_url)

    response = client.get("/api/v1/projects", headers={HEADER: "dev.unknown"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "IDENTITY_NOT_FOUND"


def test_disabled_membership_is_denied(monkeypatch, seeded_database_url):
    _enable_dev_identity(monkeypatch, seeded_database_url)

    response = client.get("/api/v1/projects", headers={HEADER: DISABLED_ALPHA})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "MEMBERSHIP_DISABLED"


def test_user_without_membership_is_denied(monkeypatch, seeded_database_url):
    _enable_dev_identity(monkeypatch, seeded_database_url)

    response = client.get("/api/v1/projects", headers={HEADER: NO_MEMBERSHIP})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "MEMBERSHIP_REQUIRED"


def test_multiple_active_memberships_fail_closed(monkeypatch, seeded_database_url):
    _enable_dev_identity(monkeypatch, seeded_database_url)

    response = client.get("/api/v1/projects", headers={HEADER: MULTI_TENANT})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "TENANT_SELECTION_REQUIRED"


def test_each_tenant_lists_only_own_scoped_projects_with_same_external_id(
    monkeypatch, seeded_database_url
):
    _enable_dev_identity(monkeypatch, seeded_database_url)

    alpha = client.get("/api/v1/projects", headers={HEADER: ALPHA_ANALYST})
    beta = client.get("/api/v1/projects", headers={HEADER: BETA_ANALYST})

    assert alpha.status_code == 200
    assert beta.status_code == 200
    alpha_body = alpha.json()
    beta_body = beta.json()

    assert alpha_body["total"] == 2
    assert {item["id"] for item in alpha_body["items"]} == {
        ALPHA_PROJECT_CRM,
        ALPHA_PROJECT_SECOND,
    }
    assert all(item["tenant_id"] == ALPHA_TENANT for item in alpha_body["items"])

    assert beta_body["total"] == 1
    assert beta_body["items"][0]["id"] == BETA_PROJECT_CRM
    assert beta_body["items"][0]["tenant_id"] == BETA_TENANT
    assert (
        next(
            item["external_id"]
            for item in alpha_body["items"]
            if item["id"] == ALPHA_PROJECT_CRM
        )
        == beta_body["items"][0]["external_id"]
        == "crm-migration-001"
    )


def test_project_list_pagination_and_bounds(monkeypatch, seeded_database_url):
    _enable_dev_identity(monkeypatch, seeded_database_url)

    page = client.get(
        "/api/v1/projects?limit=1&offset=1",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert page.status_code == 200
    assert page.json()["total"] == 2
    assert len(page.json()["items"]) == 1
    assert page.json()["limit"] == 1
    assert page.json()["offset"] == 1

    assert (
        client.get(
            "/api/v1/projects?limit=0", headers={HEADER: ALPHA_ANALYST}
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/v1/projects?limit=101", headers={HEADER: ALPHA_ANALYST}
        ).status_code
        == 422
    )


def test_cross_tenant_project_lookup_by_direct_id_does_not_disclose(
    monkeypatch, seeded_database_url
):
    _enable_dev_identity(monkeypatch, seeded_database_url)

    response = client.get(
        f"/api/v1/projects/{BETA_PROJECT_CRM}",
        headers={HEADER: ALPHA_ANALYST},
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "PROJECT_NOT_FOUND"
    assert "Beta CRM Migration" not in response.text

    own = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT_CRM}",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert own.status_code == 200
    assert own.json()["tenant_id"] == ALPHA_TENANT

    invalid_id = client.get(
        "/api/v1/projects/not-a-uuid", headers={HEADER: ALPHA_ANALYST}
    )
    assert invalid_id.status_code == 422


def test_project_creation_uses_membership_tenant_and_is_retrievable(
    monkeypatch, seeded_database_url
):
    _enable_dev_identity(monkeypatch, seeded_database_url)

    created = client.post(
        "/api/v1/projects",
        headers={HEADER: ALPHA_ANALYST},
        json={"external_id": "alpha-new-project", "name": "Alpha New Project"},
    )

    assert created.status_code == 201
    project = created.json()
    assert project["tenant_id"] == ALPHA_TENANT
    assert project["created_by_membership_id"] == ALPHA_MEMBERSHIP
    assert project["status"] == "ACTIVE"
    assert project["version"] == 1

    fetched = client.get(
        f"/api/v1/projects/{project['id']}",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert fetched.status_code == 200
    assert fetched.json() == project

    beta_list = client.get("/api/v1/projects", headers={HEADER: BETA_ANALYST})
    assert project["id"] not in [item["id"] for item in beta_list.json()["items"]]
    beta_get = client.get(
        f"/api/v1/projects/{project['id']}",
        headers={HEADER: BETA_ANALYST},
    )
    assert beta_get.status_code == 404


def test_duplicate_external_id_is_blocked_per_tenant_and_allowed_across_tenants(
    monkeypatch, seeded_database_url
):
    _enable_dev_identity(monkeypatch, seeded_database_url)

    duplicate_alpha = client.post(
        "/api/v1/projects",
        headers={HEADER: ALPHA_ANALYST},
        json={"external_id": "crm-migration-001", "name": "Duplicate Alpha"},
    )
    assert duplicate_alpha.status_code == 409
    assert (
        duplicate_alpha.json()["error"]["code"] == "PROJECT_EXTERNAL_ID_CONFLICT"
    )

    alpha_shared = client.post(
        "/api/v1/projects",
        headers={HEADER: ALPHA_ANALYST},
        json={"external_id": "shared-external-id", "name": "Alpha Shared"},
    )
    beta_shared = client.post(
        "/api/v1/projects",
        headers={HEADER: BETA_ANALYST},
        json={"external_id": "shared-external-id", "name": "Beta Shared"},
    )
    assert alpha_shared.status_code == 201
    assert beta_shared.status_code == 201
    assert alpha_shared.json()["tenant_id"] == ALPHA_TENANT
    assert beta_shared.json()["tenant_id"] == BETA_TENANT
    assert alpha_shared.json()["id"] != beta_shared.json()["id"]

    duplicate_beta = client.post(
        "/api/v1/projects",
        headers={HEADER: BETA_ANALYST},
        json={"external_id": "shared-external-id", "name": "Duplicate Beta"},
    )
    assert duplicate_beta.status_code == 409
    assert (
        duplicate_beta.json()["error"]["code"] == "PROJECT_EXTERNAL_ID_CONFLICT"
    )


def test_project_create_validation_rejects_invalid_payloads(
    monkeypatch, seeded_database_url
):
    _enable_dev_identity(monkeypatch, seeded_database_url)

    assert (
        client.post(
            "/api/v1/projects",
            headers={HEADER: ALPHA_ANALYST},
            json={"name": "Missing External ID"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/projects",
            headers={HEADER: ALPHA_ANALYST},
            json={"external_id": "   ", "name": "Blank External ID"},
        ).status_code
        == 422
    )
