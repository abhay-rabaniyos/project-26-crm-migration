from __future__ import annotations

import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import pytest

# Keep the accepted P00 regression tests deterministic. P01 tests override
# these values per test with monkeypatch.
os.environ["APP_ENV"] = "development"
os.environ["APP_MODE"] = "synthetic_demo"
os.environ.pop("DEV_SYNTHETIC_IDENTITY_ENABLED", None)
os.environ.pop("DATABASE_URL", None)

TEST_DATABASE_ENV = "P01_TEST_DATABASE_URL"


@pytest.fixture(scope="session")
def database_factory():
    base_url = os.getenv(TEST_DATABASE_ENV)
    if not base_url:
        pytest.skip(
            f"{TEST_DATABASE_ENV} is not set; P01 database tests require real PostgreSQL"
        )
    import psycopg

    parsed = urlsplit(base_url)
    admin_url = urlunsplit((parsed.scheme, parsed.netloc, "/postgres", parsed.query, ""))
    created: list[str] = []

    def create() -> str:
        name = f"p26_w01_test_{uuid.uuid4().hex[:12]}"
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(f'CREATE DATABASE "{name}"')
        created.append(name)
        return urlunsplit((parsed.scheme, parsed.netloc, f"/{name}", parsed.query, ""))

    yield create

    with psycopg.connect(admin_url, autocommit=True) as admin:
        for name in created:
            admin.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()",
                (name,),
            )
            admin.execute(f'DROP DATABASE IF EXISTS "{name}"')


@pytest.fixture(scope="session")
def migrated_database_url(database_factory):
    from app.db.migrate import apply_migrations

    url = database_factory()
    apply_migrations(url)
    return url


@pytest.fixture
def clean_database_url(migrated_database_url):
    import psycopg

    with psycopg.connect(migrated_database_url, autocommit=True) as connection:
        connection.execute(
            "TRUNCATE TABLE project_grants, projects, memberships, users, tenants CASCADE"
        )
    return migrated_database_url


@pytest.fixture
def seeded_database_url(clean_database_url):
    import psycopg
    from pathlib import Path

    fixture_sql = (
        Path(__file__).resolve().parents[1]
        / "fixtures"
        / "w01_development_fixtures.sql"
    ).read_text(encoding="utf-8")
    with psycopg.connect(clean_database_url, autocommit=True) as connection:
        connection.execute(fixture_sql)
    return clean_database_url
