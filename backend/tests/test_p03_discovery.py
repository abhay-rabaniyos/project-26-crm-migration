from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql as pg_sql

from app.main import app
from app.scope.context import ScopeContext
from app.services import discovery as discovery_service

client = TestClient(app)

HEADER = "X-Synthetic-User-Subject"
ALPHA_PROJECT = "20000000-0000-4000-8000-000000000001"
ARCHIVED_PROJECT = "20000000-0000-4000-8000-000000000002"
BETA_PROJECT = "20000000-0000-4000-8000-000000000003"
ALPHA_ANALYST = "dev.analyst.alpha"
ALPHA_REVIEWER = "dev.reviewer.alpha"
ALPHA_ADMIN = "dev.admin.alpha"
ALPHA_OPERATOR = "dev.operator.alpha"
BETA_ANALYST = "dev.analyst.beta"

ALPHA_TENANT = "11111111-1111-4111-8111-111111111111"
ALPHA_ANALYST_MEMBERSHIP = "10000000-0000-4000-8000-000000000001"
ALPHA_ANALYST_USER = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
READONLY_PASSWORD = "p26_p03_ro_password_98765"
P03_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "p03"


def _enable(monkeypatch, database_url: str) -> None:
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("APP_MODE", "enterprise")
    monkeypatch.setenv("DEV_SYNTHETIC_IDENTITY_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", database_url)
    for name in (
        "P02_APPROVED_ENDPOINTS",
        "P02_ALLOW_PRIVATE_ENDPOINTS",
        "P02_REQUIRE_TLS",
        "P02_MAX_FILE_BYTES",
        "P02_MAX_ROWS",
        "P02_CHUNK_ROWS",
        "P02_PREVIEW_ROWS",
        "P02_MAX_PAGE_SIZE",
        "P03_EXACT_ROW_LIMIT",
        "P03_SAMPLE_ROWS",
    ):
        monkeypatch.delenv(name, raising=False)


def _fixture_dir(monkeypatch, tmp_path: Path) -> Path:
    directory = tmp_path / "fixtures"
    directory.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("P02_FIXTURE_DIR", str(directory))
    return directory


def _write_csv(directory: Path, name: str, content: str) -> Path:
    path = directory / name
    path.write_text(content, encoding="utf-8")
    return path


def _create_connection(
    subject: str,
    project_id: str,
    *,
    name: str,
    connector_type: str,
    config: dict,
    direction: str = "SOURCE",
    secret_ref: str | None = None,
):
    return client.post(
        f"/api/v1/projects/{project_id}/connections",
        headers={HEADER: subject},
        json={
            "name": name,
            "connector_type": connector_type,
            "direction": direction,
            "config": config,
            "secret_ref": secret_ref,
        },
    )


def _acquire(subject: str, project_id: str, connection_id: str, options: dict | None = None):
    create = client.post(
        f"/api/v1/projects/{project_id}/connections/{connection_id}/acquisitions",
        headers={HEADER: subject},
        json={"options": options or {}},
    )
    assert create.status_code == 202, create.text
    job = create.json()
    run = client.post(
        f"/api/v1/projects/{project_id}/acquisitions/{job['id']}/run",
        headers={HEADER: subject},
    )
    assert run.status_code == 200, run.text
    finished = run.json()
    assert finished["status"] == "COMPLETED", finished
    return finished["snapshot_id"]


def _normalize_connection(subject: str, project_id: str, connection_id: str, options: dict | None = None):
    response = client.post(
        f"/api/v1/projects/{project_id}/connections/{connection_id}/schema-snapshots",
        headers={HEADER: subject},
        json={"options": options or {}},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _normalize_snapshot(subject: str, project_id: str, snapshot_id: str):
    response = client.post(
        f"/api/v1/projects/{project_id}/snapshots/{snapshot_id}/schema-snapshot",
        headers={HEADER: subject},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _profile(subject: str, project_id: str, snapshot_id: str, *, object_name=None, options=None):
    payload = {}
    if object_name is not None:
        payload["object_name"] = object_name
    if options is not None:
        payload["options"] = options
    return client.post(
        f"/api/v1/projects/{project_id}/snapshots/{snapshot_id}/profiles",
        headers={HEADER: subject},
        json=payload,
    )


def _column(schema_snapshot: dict, object_name: str, column_name: str) -> dict:
    for item in schema_snapshot["normalized_schema"]["objects"]:
        if item["name"] == object_name:
            for column in item["columns"]:
                if column["name"] == column_name:
                    return column
    raise AssertionError(f"column {object_name}.{column_name} not found")


def _object(schema_snapshot: dict, object_name: str) -> dict:
    for item in schema_snapshot["normalized_schema"]["objects"]:
        if item["name"] == object_name:
            return item
    raise AssertionError(f"object {object_name} not found")


def _create_endpoint_databases(database_url: str):
    parsed = urlsplit(database_url)
    host = parsed.hostname
    port = parsed.port or 5432
    user = parsed.username
    password = parsed.password
    admin_url = f"postgresql://{user}:{password}@{host}:{port}/postgres"
    suffix = uuid.uuid4().hex[:8]
    source_name = f"p26_p03_src_{suffix}"
    destination_name = f"p26_p03_dst_{suffix}"
    role_name = f"p26_p03_ro_{suffix}"
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(
            pg_sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                pg_sql.Identifier(role_name), pg_sql.Literal(READONLY_PASSWORD)
            )
        )
        admin.execute(f'CREATE DATABASE "{source_name}"')
        admin.execute(f'CREATE DATABASE "{destination_name}"')
    return {
        "host": host,
        "port": port,
        "user": user,
        "admin_url": admin_url,
        "source_name": source_name,
        "destination_name": destination_name,
        "role_name": role_name,
        "source_url": f"postgresql://{user}:{password}@{host}:{port}/{source_name}",
        "destination_url": f"postgresql://{user}:{password}@{host}:{port}/{destination_name}",
    }


def _drop_endpoint_databases(env: dict) -> None:
    with psycopg.connect(env["admin_url"], autocommit=True) as admin:
        for db_url in (env["source_url"], env["destination_url"]):
            try:
                with psycopg.connect(db_url, autocommit=True) as db:
                    db.execute(f'DROP OWNED BY "{env["role_name"]}"')
            except Exception:
                pass
        admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = ANY(%s) AND pid <> pg_backend_pid()",
            ([env["source_name"], env["destination_name"]],),
        )
        admin.execute(f'DROP DATABASE IF EXISTS "{env["source_name"]}"')
        admin.execute(f'DROP DATABASE IF EXISTS "{env["destination_name"]}"')
        admin.execute(f'DROP ROLE IF EXISTS "{env["role_name"]}"')


def _grant_readonly(env: dict, db_url: str, db_name: str, tables: list[str]) -> None:
    with psycopg.connect(db_url, autocommit=True) as db:
        db.execute(f'GRANT CONNECT ON DATABASE "{db_name}" TO "{env["role_name"]}"')
        db.execute(f'GRANT USAGE ON SCHEMA public TO "{env["role_name"]}"')
        for table in tables:
            db.execute(f'GRANT SELECT ON TABLE public.{table} TO "{env["role_name"]}"')


def _approve_pg(monkeypatch, env: dict) -> None:
    monkeypatch.setenv("P02_APPROVED_ENDPOINTS", f"{env['host']}:{env['port']}")
    monkeypatch.setenv("P02_ALLOW_PRIVATE_ENDPOINTS", "true")
    monkeypatch.setenv("P03_SECRET_SOURCE", READONLY_PASSWORD)
    monkeypatch.setenv("P03_SECRET_DESTINATION", READONLY_PASSWORD)


# ---------------------------------------------------------------- V03-01


def test_v03_01_file_schema_unknown_constraints_and_snapshot_linkage(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    monkeypatch.setenv("P02_FIXTURE_DIR", str(P03_FIXTURES))

    contacts = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="crm-contacts-schema",
        connector_type="CSV",
        config={"fixture": "crm_source_contacts.csv"},
    )
    assert contacts.status_code == 201, contacts.text
    contacts_id = contacts.json()["id"]
    snapshot_id = _acquire(ALPHA_ANALYST, ALPHA_PROJECT, contacts_id)

    live_schema = _normalize_connection(ALPHA_ANALYST, ALPHA_PROJECT, contacts_id)
    assert live_schema["connector_type"] == "CSV"
    assert live_schema["direction"] == "SOURCE"
    assert live_schema["snapshot_id"] is None
    assert len(live_schema["schema_hash"]) == 64
    contact_obj = _object(live_schema, "crm_source_contacts")
    assert contact_obj["constraint_status"] == "UNKNOWN"
    assert contact_obj["primary_key"] is None
    assert contact_obj["unique_keys"] is None
    assert contact_obj["foreign_keys"] is None
    assert any("UNKNOWN" in item for item in live_schema["normalized_schema"]["unknown_constraints"])
    for column_name in ("contact_id", "account_id", "email", "created_on"):
        column = _column(live_schema, "crm_source_contacts", column_name)
        assert column["native_type"] == "text"
        assert column["normalized_type"] == "text"
        assert column["nullable"] is None
        assert column["nullability_evidence"] == "UNKNOWN"
        assert column["primary_key"] is None
        assert column["unique"] is None
        assert column["constraint_status"] == "UNKNOWN"

    # Academic sample domain: same explicit UNKNOWN metadata, no silent key claims.
    enrolments = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="academic-enrolments-schema",
        connector_type="CSV",
        config={"fixture": "academic_source_enrolments.csv"},
    )
    assert enrolments.status_code == 201, enrolments.text
    academic_schema = _normalize_connection(
        ALPHA_ANALYST, ALPHA_PROJECT, enrolments.json()["id"]
    )
    academic_obj = _object(academic_schema, "academic_source_enrolments")
    assert [col["name"] for col in academic_obj["columns"]] == [
        "enrolment_code",
        "learner_code",
        "course_code",
    ]
    assert academic_obj["constraint_status"] == "UNKNOWN"
    assert academic_obj["primary_key"] is None

    # Snapshot-linked normalized schema preserves linkage and evidence.
    linked = _normalize_snapshot(ALPHA_ANALYST, ALPHA_PROJECT, snapshot_id)
    assert linked["snapshot_id"] == snapshot_id
    assert linked["connection_id"] == contacts_id
    assert linked["schema_hash"] == live_schema["schema_hash"]
    assert _object(linked, "crm_source_contacts")["constraint_status"] == "UNKNOWN"
    # Idempotent replay returns the same normalized schema evidence.
    replay = _normalize_snapshot(ALPHA_ANALYST, ALPHA_PROJECT, snapshot_id)
    assert replay["id"] == linked["id"]

    # Immutability guards on schema snapshots and retained snapshot rows.
    with psycopg.connect(seeded_database_url) as db:
        with pytest.raises(psycopg.errors.RaiseException, match="schema_snapshots is immutable"):
            db.execute(
                "UPDATE schema_snapshots SET schema_hash = %s WHERE id = %s",
                ("f" * 64, linked["id"]),
            )
        db.rollback()
        with pytest.raises(psycopg.errors.RaiseException, match="snapshot_rows is immutable"):
            db.execute(
                "UPDATE snapshot_rows SET row_data = '{}'::jsonb WHERE snapshot_id = %s",
                (snapshot_id,),
            )
        db.rollback()
        with pytest.raises(psycopg.errors.RaiseException, match="schema_snapshots is immutable"):
            db.execute("DELETE FROM schema_snapshots WHERE id = %s", (linked["id"],))
        db.rollback()

    # Role and tenant isolation: only ANALYST may normalize; other tenants cannot read.
    reviewer_create = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_id}/schema-snapshot",
        headers={HEADER: ALPHA_REVIEWER},
    )
    assert reviewer_create.status_code == 403
    assert reviewer_create.json()["error"]["code"] == "ROLE_NOT_ALLOWED"
    beta_read = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/schema-snapshots/{linked['id']}",
        headers={HEADER: BETA_ANALYST},
    )
    assert beta_read.status_code in (403, 404)
    reviewer_read = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/schema-snapshots/{linked['id']}",
        headers={HEADER: ALPHA_REVIEWER},
    )
    assert reviewer_read.status_code == 200
    assert reviewer_read.json()["id"] == linked["id"]


def test_v03_01_postgres_native_types_constraints_and_unsupported_types(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    env = _create_endpoint_databases(seeded_database_url)
    try:
        with psycopg.connect(env["source_url"], autocommit=True) as source:
            source.execute(
                """
                CREATE TABLE public.source_crm (
                    source_id TEXT PRIMARY KEY,
                    organization_name VARCHAR(80) NOT NULL,
                    annual_revenue NUMERIC(12,2) NOT NULL CHECK (annual_revenue >= 0),
                    created_at TIMESTAMP(3) WITH TIME ZONE NOT NULL,
                    contact_email TEXT UNIQUE,
                    tags TEXT[],
                    status TEXT DEFAULT 'active'
                )
                """
            )
            source.execute(
                """
                CREATE TABLE public.source_people (
                    person_id TEXT PRIMARY KEY,
                    organization_id TEXT NOT NULL REFERENCES public.source_crm(source_id),
                    email_address VARCHAR(200) NOT NULL,
                    joined_on DATE NOT NULL,
                    CONSTRAINT source_people_org_email_unique UNIQUE (organization_id, email_address)
                )
                """
            )
            source.execute(
                "INSERT INTO public.source_crm (source_id, organization_name, annual_revenue, created_at, contact_email, tags) "
                "VALUES ('S1', 'Demo Org', 100.50, '2025-01-02T03:04:05Z', 'demo@example.test', ARRAY['a']), "
                "('S2', 'Other Org', 20.00, '2025-01-03T03:04:05Z', 'other@example.test', ARRAY['b'])"
            )
            source.execute(
                "INSERT INTO public.source_people VALUES ('P1', 'S1', 'person@example.test', '2025-02-01')"
            )
        with psycopg.connect(env["destination_url"], autocommit=True) as destination:
            destination.execute(
                """
                CREATE TABLE public.organizations (
                    id TEXT PRIMARY KEY,
                    organization_name TEXT NOT NULL,
                    created_at DATE NOT NULL
                )
                """
            )
            destination.execute(
                """
                CREATE TABLE public.people (
                    id TEXT PRIMARY KEY,
                    organization_id TEXT NOT NULL REFERENCES public.organizations(id),
                    email_address TEXT NOT NULL,
                    created_at DATE NOT NULL
                )
                """
            )
            destination.execute(
                """
                CREATE TABLE public.students (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    start_date DATE NOT NULL
                )
                """
            )
            destination.execute(
                """
                CREATE TABLE public.registrations (
                    id TEXT PRIMARY KEY,
                    student_id TEXT NOT NULL REFERENCES public.students(id),
                    course_id TEXT NOT NULL
                )
                """
            )
            destination.execute("INSERT INTO public.organizations VALUES ('O1', 'Org One', '2025-01-01')")
            destination.execute("INSERT INTO public.people VALUES ('PE1', 'O1', 'p@example.test', '2025-01-02')")
            destination.execute("INSERT INTO public.students VALUES ('ST1', 'Student One', '2025-01-03')")
            destination.execute("INSERT INTO public.registrations VALUES ('R1', 'ST1', 'C1')")
        _grant_readonly(env, env["source_url"], env["source_name"], ["source_crm", "source_people"])
        _grant_readonly(
            env,
            env["destination_url"],
            env["destination_name"],
            ["organizations", "people", "students", "registrations"],
        )
        _approve_pg(monkeypatch, env)

        source_conn = _create_connection(
            ALPHA_ANALYST,
            ALPHA_PROJECT,
            name="pg-source-schema",
            connector_type="POSTGRESQL",
            config={
                "host": env["host"],
                "port": env["port"],
                "database": env["source_name"],
                "username": env["role_name"],
                "sslmode": "disable",
            },
            secret_ref="env:P03_SECRET_SOURCE",
        )
        assert source_conn.status_code == 201, source_conn.text
        source_schema = _normalize_connection(
            ALPHA_ANALYST, ALPHA_PROJECT, source_conn.json()["id"]
        )
        revenue = _column(source_schema, "public.source_crm", "annual_revenue")
        assert revenue["native_type"] == "numeric(12,2)"
        assert revenue["normalized_type"] == "numeric"
        assert revenue["precision"] == 12
        assert revenue["scale"] == 2
        assert revenue["nullable"] is False
        assert revenue["nullability_evidence"] == "DECLARED"
        assert revenue["key_constraints"]["checks"]

        created_at = _column(source_schema, "public.source_crm", "created_at")
        assert created_at["native_type"] == "timestamp(3) with time zone"
        assert created_at["normalized_type"] == "timestamp"
        assert created_at["timezone"] is True
        assert created_at["time_precision"] == 3

        org_name = _column(source_schema, "public.source_crm", "organization_name")
        assert org_name["length"] == 80
        assert org_name["native_type"] == "character varying(80)"
        assert org_name["nullable"] is False

        contact_email = _column(source_schema, "public.source_crm", "contact_email")
        assert contact_email["unique"] is True
        assert contact_email["key_constraints"]["unique"] is True
        assert contact_email["key_constraints"]["evidence"] == "DECLARED"

        tags = _column(source_schema, "public.source_crm", "tags")
        assert tags["unsupported_type"] is True
        assert tags["normalized_type"] == "unsupported"
        assert tags["native_type"] == "text[]"
        assert "no coercion" in tags["unsupported_reason"].lower()
        assert any(item["column"] == "tags" for item in source_schema["normalized_schema"]["unsupported_types"])

        source_obj = _object(source_schema, "public.source_crm")
        assert source_obj["primary_key"] == ["source_id"]
        assert source_obj["primary_key_status"] == "DECLARED"
        assert source_obj["constraint_status"] == "DECLARED"

        person_org = _column(source_schema, "public.source_people", "organization_id")
        assert person_org["foreign_key"] is not None
        assert person_org["foreign_key"]["ref_table"] == "source_crm"
        assert person_org["foreign_key"]["ref_columns"] == ["source_id"]
        assert person_org["key_constraints"]["evidence"] == "DECLARED"
        people_obj = _object(source_schema, "public.source_people")
        assert any(
            key["columns"] == ["organization_id", "email_address"]
            for key in people_obj["unique_keys"]
        )

        # Snapshot-linked normalization preserves native metadata and declared keys.
        snapshot_id = _acquire(ALPHA_ANALYST, ALPHA_PROJECT, source_conn.json()["id"])
        linked = _normalize_snapshot(ALPHA_ANALYST, ALPHA_PROJECT, snapshot_id)
        assert linked["snapshot_id"] == snapshot_id
        linked_revenue = _column(linked, "public.source_crm", "annual_revenue")
        assert linked_revenue["precision"] == 12
        assert linked_revenue["scale"] == 2
        linked_created = _column(linked, "public.source_crm", "created_at")
        assert linked_created["timezone"] is True
        assert linked_created["time_precision"] == 3
        linked_person_org = _column(linked, "public.source_people", "organization_id")
        assert linked_person_org["foreign_key"]["ref_table"] == "source_crm"
        assert _column(linked, "public.source_crm", "tags")["unsupported_type"] is True

        # Destination inspection: expected keys for both sample domains.
        dest_conn = _create_connection(
            ALPHA_ANALYST,
            ALPHA_PROJECT,
            name="pg-destination-schema",
            connector_type="POSTGRESQL",
            direction="DESTINATION",
            config={
                "host": env["host"],
                "port": env["port"],
                "database": env["destination_name"],
                "username": env["role_name"],
                "sslmode": "disable",
            },
            secret_ref="env:P03_SECRET_DESTINATION",
        )
        assert dest_conn.status_code == 201, dest_conn.text
        dest_schema = _normalize_connection(
            ALPHA_ANALYST, ALPHA_PROJECT, dest_conn.json()["id"]
        )
        assert dest_schema["direction"] == "DESTINATION"
        assert dest_schema["snapshot_id"] is None
        assert _object(dest_schema, "public.organizations")["primary_key"] == ["id"]
        assert _object(dest_schema, "public.people")["primary_key"] == ["id"]
        people_fk = _column(dest_schema, "public.people", "organization_id")["foreign_key"]
        assert people_fk["ref_table"] == "organizations"
        assert people_fk["ref_columns"] == ["id"]
        assert _object(dest_schema, "public.students")["primary_key"] == ["id"]
        registration_fk = _column(dest_schema, "public.registrations", "student_id")["foreign_key"]
        assert registration_fk["ref_table"] == "students"
        assert registration_fk["ref_columns"] == ["id"]
        assert _object(dest_schema, "public.registrations")["primary_key"] == ["id"]

        # Actual source and destination records stay unchanged.
        with psycopg.connect(env["source_url"]) as source:
            assert source.execute("SELECT count(*) FROM public.source_crm").fetchone()[0] == 2
            assert source.execute("SELECT count(*) FROM public.source_people").fetchone()[0] == 1
        with psycopg.connect(env["destination_url"]) as destination:
            assert destination.execute("SELECT count(*) FROM public.organizations").fetchone()[0] == 1
            assert destination.execute("SELECT count(*) FROM public.registrations").fetchone()[0] == 1
    finally:
        _drop_endpoint_databases(env)


# ---------------------------------------------------------------- V03-02


def test_v03_02_exact_profile_replay_sampled_labels_and_no_raw_values(
    monkeypatch, seeded_database_url, caplog, tmp_path
):
    _enable(monkeypatch, seeded_database_url)
    directory = _fixture_dir(monkeypatch, tmp_path)
    _write_csv(
        directory,
        "profile.csv",
        "account_id,email,phone,amount,signup_date,salary\n"
        "A01,alpha@example.test,555-0101,10.50,2025-01-02,987654\n"
        "A02,beta@example.test,555-0102,bad,2025-01-03,887766\n"
        "A03,,555-0101,20.00,not-a-date,776655\n"
        "A04,delta@example.test,,30.25,2025-01-05,776655\n",
    )
    connection = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="profile-csv",
        connector_type="CSV",
        config={"fixture": "profile.csv"},
    )
    assert connection.status_code == 201, connection.text
    snapshot_id = _acquire(ALPHA_ANALYST, ALPHA_PROJECT, connection.json()["id"])

    response = _profile(ALPHA_ANALYST, ALPHA_PROJECT, snapshot_id)
    assert response.status_code == 201, response.text
    profile = response.json()
    assert profile["profile_mode"] == "EXACT"
    assert profile["algorithm_version"] == "p03-profile-v1"
    assert profile["row_count"] == 4
    assert profile["evaluated_rows"] == 4
    assert profile["result"]["exhaustive"] is True
    assert profile["result"]["exact_counts"] is True
    assert profile["result"]["warning"] is None
    assert profile["result"]["labels"]["counts"] == "EXACT"
    assert len(profile["result_hash"]) == 64

    columns = {item["name"]: item for item in profile["result"]["columns"]}
    assert columns["account_id"]["count_scope"] == "EXACT"
    assert columns["account_id"]["null_count"] == 0
    assert columns["account_id"]["distinct_count"] == 4
    assert columns["account_id"]["duplicate_value_count"] == 0
    assert columns["account_id"]["sensitive"] is False
    assert columns["email"]["sensitive"] is True
    assert columns["email"]["null_count"] == 0
    assert columns["email"]["empty_string_count"] == 1
    assert columns["email"]["distinct_count"] == 4
    assert columns["email"]["duplicate_value_count"] == 0
    assert columns["email"]["length"]["min"] == len("beta@example.test")
    assert columns["phone"]["empty_string_count"] == 1
    assert columns["phone"]["distinct_count"] == 3
    assert columns["phone"]["duplicate_value_count"] == 1
    assert columns["amount"]["normalized_type"] == "text"
    assert columns["amount"]["parseability"]["target_type"] == "numeric"
    assert columns["amount"]["parseability"]["parseable_count"] == 3
    assert columns["amount"]["parseability"]["unparseable_count"] == 1
    assert columns["amount"]["parseability"]["parseability_rate"] == 0.75
    assert columns["amount"]["range"] == {"min": "10.50", "max": "30.25"}
    assert columns["signup_date"]["parseability"]["target_type"] == "date"
    assert columns["signup_date"]["parseability"]["parseable_count"] == 3
    assert columns["signup_date"]["parseability"]["unparseable_count"] == 1
    assert columns["signup_date"]["range"] == {"min": "2025-01-02", "max": "2025-01-05"}
    assert columns["salary"]["sensitive"] is True
    assert columns["salary"]["range"] is None
    assert columns["salary"]["range_redacted"] is True
    assert columns["salary"]["parseability"]["parseable_count"] == 4

    # Inferred keys are labelled inferred and never enforced.
    inferred_exact = profile["result"]["inferred_keys"]
    assert any(item["columns"] == ["account_id"] for item in inferred_exact)
    for item in inferred_exact:
        assert item["status"] == "INFERRED"
        assert item["enforced"] is False
        assert item["evidence_scope"] == "EXACT_PROFILE"
    assert all(item["columns"] != ["email"] for item in inferred_exact)

    # Replay identical input: identical deterministic output and result hash.
    replay = _profile(ALPHA_ANALYST, ALPHA_PROJECT, snapshot_id)
    assert replay.status_code == 201, replay.text
    assert replay.json()["id"] == profile["id"]
    assert replay.json()["result_hash"] == profile["result_hash"]
    assert replay.json()["result"] == profile["result"]

    # Profile artifact must not contain raw sensitive values.
    profile_json = json.dumps(profile)
    for raw_value in ("alpha@example.test", "555-0101", "987654", "delta@example.test"):
        assert raw_value not in profile_json

    # Sample request is clearly labelled and never exhaustive.
    sampled = _profile(
        ALPHA_ANALYST, ALPHA_PROJECT, snapshot_id, options={"sample_rows": 2}
    )
    assert sampled.status_code == 201, sampled.text
    sampled_profile = sampled.json()
    assert sampled_profile["profile_mode"] == "SAMPLED"
    assert sampled_profile["result"]["exhaustive"] is False
    assert sampled_profile["result"]["exact_counts"] is False
    assert "not exhaustive" in sampled_profile["result"]["warning"].lower()
    assert sampled_profile["result"]["labels"]["counts"] == "SAMPLE_ESTIMATE"
    assert sampled_profile["result"]["sample"]["method"] == "deterministic_systematic"
    assert sampled_profile["result"]["sample"]["sample_size"] == 2
    assert sampled_profile["evaluated_rows"] == 2
    assert sampled_profile["result"]["inferred_keys"] == []
    for column in sampled_profile["result"]["columns"]:
        assert column["count_scope"] == "SAMPLE_ESTIMATE"
    replay_sampled = _profile(
        ALPHA_ANALYST, ALPHA_PROJECT, snapshot_id, options={"sample_rows": 2}
    )
    assert replay_sampled.json()["result_hash"] == sampled_profile["result_hash"]
    assert replay_sampled.json()["id"] == sampled_profile["id"]

    # Inferred unique key only from complete exact profile.
    _write_csv(directory, "unique.csv", "code,value\nX1,1\nX2,2\nX3,3\n")
    unique_conn = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="profile-unique",
        connector_type="CSV",
        config={"fixture": "unique.csv"},
    )
    unique_snapshot = _acquire(ALPHA_ANALYST, ALPHA_PROJECT, unique_conn.json()["id"])
    unique_profile = _profile(ALPHA_ANALYST, ALPHA_PROJECT, unique_snapshot).json()
    inferred = unique_profile["result"]["inferred_keys"]
    assert any(item["columns"] == ["code"] for item in inferred)
    for item in inferred:
        assert item["status"] == "INFERRED"
        assert item["enforced"] is False

    # Audit metadata and logs contain no raw sensitive values.
    audit = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/audit?limit=100",
        headers={HEADER: ALPHA_ADMIN},
    ).json()
    assert any(item["action"] == "PROFILE_COMPLETED" for item in audit["items"])
    audit_text = json.dumps(audit)
    for raw_value in ("alpha@example.test", "555-0101"):
        assert raw_value not in audit_text
        assert raw_value not in caplog.text

    # Role, tenant and archived-project guards.
    reviewer = _profile(ALPHA_REVIEWER, ALPHA_PROJECT, snapshot_id)
    assert reviewer.status_code == 403
    assert reviewer.json()["error"]["code"] == "ROLE_NOT_ALLOWED"
    beta = _profile(BETA_ANALYST, BETA_PROJECT, snapshot_id)
    assert beta.status_code in (403, 404)
    archive = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/archive",
        headers={HEADER: ALPHA_ADMIN},
        json={"reason": "P03 archive guard check"},
    )
    assert archive.status_code == 200, archive.text
    archived_profile = _profile(ALPHA_ANALYST, ALPHA_PROJECT, snapshot_id)
    assert archived_profile.status_code == 409
    assert archived_profile.json()["error"]["code"] == "PROJECT_ARCHIVED"


def test_rf_p02_03_complete_dataset_beyond_preview_source_change_and_versioning(
    monkeypatch, seeded_database_url, tmp_path
):
    _enable(monkeypatch, seeded_database_url)
    directory = _fixture_dir(monkeypatch, tmp_path)
    monkeypatch.setenv("P02_PREVIEW_ROWS", "2")
    monkeypatch.setenv("P02_MAX_PAGE_SIZE", "50")
    original_rows = [f"A{i:02d},Name {i},2025-01-{i:02d}" for i in range(1, 7)]
    _write_csv(
        directory,
        "accounts_large.csv",
        "account_id,name,created_on\n" + "\n".join(original_rows) + "\n",
    )
    connection = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="rf-p02-03-dataset",
        connector_type="CSV",
        config={"fixture": "accounts_large.csv"},
    )
    assert connection.status_code == 201, connection.text
    connection_id = connection.json()["id"]
    version1_snapshot = _acquire(ALPHA_ANALYST, ALPHA_PROJECT, connection_id)
    detail1 = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{version1_snapshot}",
        headers={HEADER: ALPHA_ANALYST},
    ).json()
    manifest_object = detail1["manifest"]["objects"][0]
    assert manifest_object["row_count"] == 6
    assert len(manifest_object["preview"]) == 2

    # Complete acquired rows are retained, including rows beyond the preview.
    with psycopg.connect(seeded_database_url) as db:
        stored = db.execute(
            "SELECT count(*) FROM snapshot_rows WHERE snapshot_id = %s",
            (version1_snapshot,),
        ).fetchone()[0]
        assert stored == 6
        staging = db.execute(
            "SELECT count(*) FROM snapshot_row_staging WHERE job_id IS NOT NULL"
        ).fetchone()[0]
        assert staging == 0
    scope = ScopeContext(
        tenant_id=uuid.UUID(ALPHA_TENANT),
        membership_id=uuid.UUID(ALPHA_ANALYST_MEMBERSHIP),
        user_id=uuid.UUID(ALPHA_ANALYST_USER),
        role="ANALYST",
    )
    with psycopg.connect(seeded_database_url, row_factory=psycopg.rows.dict_row) as db:
        page = discovery_service.read_snapshot_dataset_page(
            db,
            scope,
            uuid.UUID(ALPHA_PROJECT),
            uuid.UUID(version1_snapshot),
            object_name="accounts_large",
            cursor=2,
            limit=10,
        )
        assert page["total_rows"] == 6
        assert [row["account_id"] for row in page["rows"]] == ["A03", "A04", "A05", "A06"]
        assert page["row_indices"] == [3, 4, 5, 6]

    # Exact profile reads all rows, not only the preview.
    profile = _profile(ALPHA_ANALYST, ALPHA_PROJECT, version1_snapshot).json()
    assert profile["profile_mode"] == "EXACT"
    assert profile["evaluated_rows"] == 6
    assert profile["result"]["columns"][0]["distinct_count"] == 6

    # Change the original source. Earlier acquired dataset must remain unchanged.
    changed_rows = [f"B{i:02d},Changed {i},2026-02-{i:02d}" for i in range(1, 4)]
    _write_csv(
        directory,
        "accounts_large.csv",
        "account_id,name,created_on\n" + "\n".join(changed_rows) + "\n",
    )
    version2_snapshot = _acquire(ALPHA_ANALYST, ALPHA_PROJECT, connection_id)
    assert version2_snapshot != version1_snapshot
    detail1_again = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{version1_snapshot}",
        headers={HEADER: ALPHA_ANALYST},
    ).json()
    detail2 = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{version2_snapshot}",
        headers={HEADER: ALPHA_ANALYST},
    ).json()
    assert detail1_again["version"] == 1
    assert detail1_again["row_count"] == 6
    assert detail1_again["content_hash"] == detail1["content_hash"]
    assert detail1_again["manifest"] == detail1["manifest"]
    assert detail2["version"] == 2
    assert detail2["row_count"] == 3
    assert detail2["content_hash"] != detail1["content_hash"]
    assert detail2["manifest_sha256"] != detail1["manifest_sha256"]

    with psycopg.connect(seeded_database_url) as db:
        rows_v1 = db.execute(
            "SELECT row_data FROM snapshot_rows WHERE snapshot_id = %s ORDER BY row_index",
            (version1_snapshot,),
        ).fetchall()
        rows_v2 = db.execute(
            "SELECT row_data FROM snapshot_rows WHERE snapshot_id = %s ORDER BY row_index",
            (version2_snapshot,),
        ).fetchall()
        assert [row[0]["account_id"] for row in rows_v1] == ["A01", "A02", "A03", "A04", "A05", "A06"]
        assert [row[0]["account_id"] for row in rows_v2] == ["B01", "B02", "B03"]
        # Recomputed content digest matches the stored snapshot content hash.
        digest = hashlib.sha256()
        digest.update(json.dumps(["account_id", "name", "created_on"], separators=(",", ":")).encode())
        digest.update(b"\n")
        for row in rows_v2:
            payload = {
                "account_id": row[0]["account_id"],
                "name": row[0]["name"],
                "created_on": row[0]["created_on"],
            }
            digest.update(
                json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
            )
            digest.update(b"\n")
        expected_object_hash = digest.hexdigest()
        combined = hashlib.sha256(
            f"accounts_large:{expected_object_hash}\n".encode()
        ).hexdigest()
        assert combined == detail2["content_hash"]

    # Tenant/project isolation on retained rows (composite FK + service scope).
    with psycopg.connect(seeded_database_url) as db:
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            db.execute(
                """
                INSERT INTO snapshot_rows (
                    tenant_id, project_id, snapshot_id, object_name, row_index, row_data
                )
                VALUES (%s, %s, %s, 'accounts_large', 99, '{}'::jsonb)
                """,
                (
                    "22222222-2222-4222-8222-222222222222",
                    BETA_PROJECT,
                    version1_snapshot,
                ),
            )
        db.rollback()
    beta_preview = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{version1_snapshot}/masked-preview",
        headers={HEADER: BETA_ANALYST},
    )
    assert beta_preview.status_code in (403, 404)
    beta_profile = _profile(BETA_ANALYST, BETA_PROJECT, version1_snapshot)
    assert beta_profile.status_code in (403, 404)


# ---------------------------------------------------------------- V03-03


def _insert_mapping_draft(db: psycopg.Connection, workflow_id: str) -> str:
    run = db.execute(
        """
        INSERT INTO workflow_runs (
            tenant_id, project_id, workflow_id, requested_by_membership_id,
            source_schema_name, destination_schema_name, status, route_name,
            result_sha256, result
        )
        VALUES (%s, %s, %s, %s, 'source', 'destination', 'READY', 'READY_CONTINUE',
                %s, '{}'::jsonb)
        RETURNING id
        """,
        (
            ALPHA_TENANT,
            ALPHA_PROJECT,
            workflow_id,
            ALPHA_ANALYST_MEMBERSHIP,
            "a" * 64,
        ),
    ).fetchone()
    draft = db.execute(
        """
        INSERT INTO mapping_drafts (
            tenant_id, project_id, workflow_run_id, author_membership_id,
            author_user_id, artifact_sha256
        )
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            ALPHA_TENANT,
            ALPHA_PROJECT,
            run[0],
            ALPHA_ANALYST_MEMBERSHIP,
            ALPHA_ANALYST_USER,
            "b" * 64,
        ),
    ).fetchone()
    return str(draft[0])


def test_v03_03_schema_drift_hash_diff_stale_markers_and_no_drift(
    monkeypatch, seeded_database_url, tmp_path
):
    _enable(monkeypatch, seeded_database_url)
    directory = _fixture_dir(monkeypatch, tmp_path)
    _write_csv(
        directory,
        "accounts_v.csv",
        "account_id,name,created_on\nA01,Northwind,2025-01-02\nA02,Bluewater,2025-02-03\n",
    )
    connection = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="drift-source",
        connector_type="CSV",
        config={"fixture": "accounts_v.csv"},
    )
    connection_id = connection.json()["id"]
    v1_snapshot = _acquire(ALPHA_ANALYST, ALPHA_PROJECT, connection_id)
    base_schema = _normalize_snapshot(ALPHA_ANALYST, ALPHA_PROJECT, v1_snapshot)
    base_profile = _profile(ALPHA_ANALYST, ALPHA_PROJECT, v1_snapshot).json()
    with psycopg.connect(seeded_database_url) as db:
        draft_id = _insert_mapping_draft(db, f"p03-drift-{uuid.uuid4().hex[:8]}")

    # Change the schema: add and remove fields.
    _write_csv(
        directory,
        "accounts_v.csv",
        "account_id,full_name,email\nA01,Northwind,alpha@example.test\nA02,Bluewater,beta@example.test\n",
    )
    v2_snapshot = _acquire(ALPHA_ANALYST, ALPHA_PROJECT, connection_id)
    target_schema = _normalize_snapshot(ALPHA_ANALYST, ALPHA_PROJECT, v2_snapshot)
    assert base_schema["schema_hash"] != target_schema["schema_hash"]

    diff_response = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/schema-diffs",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "base_schema_snapshot_id": base_schema["id"],
            "target_schema_snapshot_id": target_schema["id"],
        },
    )
    assert diff_response.status_code == 201, diff_response.text
    diff = diff_response.json()
    assert diff["base_schema_hash"] == base_schema["schema_hash"]
    assert diff["target_schema_hash"] == target_schema["schema_hash"]
    assert diff["material_drift"] is True
    assert diff["diff"]["hashes_differ"] is True
    assert diff["diff"]["objects_added"] == []
    assert diff["diff"]["objects_removed"] == []
    changed = diff["diff"]["objects_changed"][0]
    assert sorted(changed["columns_added"]) == ["email", "full_name"]
    assert changed["columns_removed"] == ["created_on", "name"]
    assert "COLUMN_ADDED" in diff["diff"]["drift_categories"]
    assert "COLUMN_REMOVED" in diff["diff"]["drift_categories"]

    artifacts = {(m["artifact_type"], m["artifact_id"]) for m in diff["stale_markers"]}
    assert ("SCHEMA_SNAPSHOT", base_schema["id"]) in artifacts
    assert ("PROFILE_RESULT", base_profile["id"]) in artifacts
    assert ("MAPPING_DRAFT", draft_id) in artifacts
    for marker in diff["stale_markers"]:
        assert marker["stale_reason"] == "SCHEMA_DRIFT_MATERIAL"
    markers = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/stale-markers",
        headers={HEADER: ALPHA_REVIEWER},
    ).json()
    assert markers["total"] >= 3
    audit = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/audit?limit=100",
        headers={HEADER: ALPHA_ADMIN},
    ).json()
    assert any(item["action"] == "SCHEMA_DRIFT_DETECTED" for item in audit["items"])

    # No-drift comparison: same schema evidence from another connection produces no stale markers.
    copy_connection = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="drift-copy",
        connector_type="CSV",
        config={"fixture": "accounts_v.csv"},
    )
    copy_schema = _normalize_connection(
        ALPHA_ANALYST, ALPHA_PROJECT, copy_connection.json()["id"]
    )
    assert copy_schema["schema_hash"] == target_schema["schema_hash"]
    no_drift = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/schema-diffs",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "base_schema_snapshot_id": target_schema["id"],
            "target_schema_snapshot_id": copy_schema["id"],
        },
    )
    assert no_drift.status_code == 201, no_drift.text
    no_drift_body = no_drift.json()
    assert no_drift_body["material_drift"] is False
    assert no_drift_body["diff"]["hashes_differ"] is False
    assert no_drift_body["stale_markers"] == []
    assert no_drift_body["diff"]["objects_changed"] == []

    # Negative cases: same snapshot diff, non-analyst, cross-tenant, immutability.
    same = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/schema-diffs",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "base_schema_snapshot_id": target_schema["id"],
            "target_schema_snapshot_id": target_schema["id"],
        },
    )
    assert same.status_code == 422
    assert same.json()["error"]["code"] == "SCHEMA_DIFF_INVALID"
    reviewer_diff = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/schema-diffs",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "base_schema_snapshot_id": base_schema["id"],
            "target_schema_snapshot_id": target_schema["id"],
        },
    )
    assert reviewer_diff.status_code == 403
    assert reviewer_diff.json()["error"]["code"] == "ROLE_NOT_ALLOWED"
    beta_read = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/schema-diffs/{diff['id']}",
        headers={HEADER: BETA_ANALYST},
    )
    assert beta_read.status_code in (403, 404)
    with psycopg.connect(seeded_database_url) as db:
        with pytest.raises(psycopg.errors.RaiseException, match="schema_diffs is immutable"):
            db.execute(
                "UPDATE schema_diffs SET material_drift = false WHERE id = %s",
                (diff["id"],),
            )
        db.rollback()
        with pytest.raises(psycopg.errors.RaiseException, match="drift_stale_markers is immutable"):
            db.execute("DELETE FROM drift_stale_markers WHERE schema_diff_id = %s", (diff["id"],))
        db.rollback()


def test_v03_03_key_change_produces_hash_diff_and_key_category(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    env = _create_endpoint_databases(seeded_database_url)
    try:
        with psycopg.connect(env["destination_url"], autocommit=True) as destination:
            destination.execute(
                """
                CREATE TABLE public.keyed_entity (
                    id TEXT PRIMARY KEY,
                    external_ref TEXT NOT NULL UNIQUE,
                    label TEXT NOT NULL
                )
                """
            )
        _grant_readonly(env, env["destination_url"], env["destination_name"], ["keyed_entity"])
        _approve_pg(monkeypatch, env)
        conn = _create_connection(
            ALPHA_ANALYST,
            ALPHA_PROJECT,
            name="pg-key-change",
            connector_type="POSTGRESQL",
            direction="DESTINATION",
            config={
                "host": env["host"],
                "port": env["port"],
                "database": env["destination_name"],
                "username": env["role_name"],
                "sslmode": "disable",
            },
            secret_ref="env:P03_SECRET_DESTINATION",
        )
        connection_id = conn.json()["id"]
        base = _normalize_connection(ALPHA_ANALYST, ALPHA_PROJECT, connection_id)
        assert _column(base, "public.keyed_entity", "external_ref")["unique"] is True
        # Change the declared key: drop uniqueness and make another column unique.
        with psycopg.connect(env["destination_url"], autocommit=True) as destination:
            destination.execute(
                "ALTER TABLE public.keyed_entity DROP CONSTRAINT keyed_entity_external_ref_key"
            )
            destination.execute(
                "ALTER TABLE public.keyed_entity ADD CONSTRAINT keyed_entity_label_key UNIQUE (label)"
            )
        target = _normalize_connection(ALPHA_ANALYST, ALPHA_PROJECT, connection_id)
        assert target["id"] != base["id"]
        assert target["schema_hash"] != base["schema_hash"]
        assert _column(target, "public.keyed_entity", "external_ref")["unique"] is False
        assert _column(target, "public.keyed_entity", "label")["unique"] is True
        diff = client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/schema-diffs",
            headers={HEADER: ALPHA_ANALYST},
            json={
                "base_schema_snapshot_id": base["id"],
                "target_schema_snapshot_id": target["id"],
            },
        )
        assert diff.status_code == 201, diff.text
        body = diff.json()
        assert body["material_drift"] is True
        assert "KEY_CHANGED" in body["diff"]["drift_categories"]
        changed = body["diff"]["objects_changed"][0]
        changed_columns = {item["column"] for item in changed["columns_changed"]}
        assert {"external_ref", "label"} <= changed_columns
    finally:
        _drop_endpoint_databases(env)


# ---------------------------------------------------------------- V03-04


def test_v03_04_masking_role_control_aggregates_and_no_sensitive_leak(
    monkeypatch, seeded_database_url, caplog
):
    _enable(monkeypatch, seeded_database_url)
    monkeypatch.setenv("P02_FIXTURE_DIR", str(P03_FIXTURES))
    connection = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="masked-contacts",
        connector_type="CSV",
        config={"fixture": "crm_source_contacts.csv"},
    )
    assert connection.status_code == 201, connection.text
    snapshot_id = _acquire(ALPHA_ANALYST, ALPHA_PROJECT, connection.json()["id"])
    profile = _profile(ALPHA_ANALYST, ALPHA_PROJECT, snapshot_id).json()
    assert profile["profile_mode"] == "EXACT"

    # Default UI preview is masked for sensitive columns, aggregates stay meaningful.
    masked = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_id}/masked-preview",
        headers={HEADER: ALPHA_REVIEWER},
        params={"object_name": "crm_source_contacts", "cursor": 0, "limit": 10},
    )
    assert masked.status_code == 200, masked.text
    masked_body = masked.json()
    assert masked_body["masking_applied"] is True
    assert masked_body["sample_kind"] == "MASKED_SAMPLE"
    assert masked_body["dataset_source"] == "SNAPSHOT_DATASET"
    assert masked_body["total_rows"] == 4
    assert "email" in masked_body["masked_columns"]
    assert "contact_id" not in masked_body["masked_columns"]
    assert masked_body["rows"][0]["email"] == "[MASKED:EMAIL]"
    assert masked_body["rows"][0]["contact_id"] == "C01"
    masked_text = json.dumps(masked_body)
    for raw_value in ("alpha@example.test", "orphan@example.test"):
        assert raw_value not in masked_text
    email_stats = next(
        item for item in profile["result"]["columns"] if item["name"] == "email"
    )
    assert email_stats["sensitive"] is True
    assert email_stats["null_count"] == 0
    assert email_stats["distinct_count"] == 4
    assert profile["evaluated_rows"] == 4

    # Non-analyst unmask denial is recorded; no sensitive value appears in audit or logs.
    for subject in (ALPHA_REVIEWER, ALPHA_OPERATOR):
        denied = client.get(
            f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_id}/masked-preview",
            headers={HEADER: subject},
            params={"object_name": "crm_source_contacts", "unmask": "true"},
        )
        assert denied.status_code == 403, denied.text
        assert denied.json()["error"]["code"] == "MASKED_VALUE_ACCESS_DENIED"
    audit = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/audit?limit=100",
        headers={HEADER: ALPHA_ADMIN},
    ).json()
    denial_events = [
        item for item in audit["items"] if item["action"] == "MASKED_PREVIEW_ACCESS_DENIED"
    ]
    assert len(denial_events) >= 2
    for event in denial_events:
        assert event["metadata"]["reason_code"] == "MASKING_PERMISSION_DENIED"
        assert event["metadata"]["requested_unmask"] is True
    audit_text = json.dumps(audit)
    for raw_value in ("alpha@example.test", "orphan@example.test"):
        assert raw_value not in audit_text
        assert raw_value not in caplog.text

    # Analyst explicit unmask is allowed on an active project and audited without values.
    unmasked = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_id}/masked-preview",
        headers={HEADER: ALPHA_ANALYST},
        params={"object_name": "crm_source_contacts", "unmask": "true"},
    )
    assert unmasked.status_code == 200, unmasked.text
    assert unmasked.json()["masking_applied"] is False
    assert unmasked.json()["unmasked_authorized"] is True
    assert unmasked.json()["rows"][0]["email"] == "alpha@example.test"
    audit_after = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/audit?limit=100",
        headers={HEADER: ALPHA_ADMIN},
    ).json()
    unmasked_events = [
        item
        for item in audit_after["items"]
        if item["action"] == "MASKED_PREVIEW_UNMASKED_ACCESSED"
    ]
    assert len(unmasked_events) == 1
    assert "alpha@example.test" not in json.dumps(unmasked_events)

    # Scope: other tenants and unassigned roles cannot read the preview.
    beta = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_id}/masked-preview",
        headers={HEADER: BETA_ANALYST},
    )
    assert beta.status_code in (403, 404)
    unassigned = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_id}/masked-preview",
        headers={HEADER: "dev.admin.unassigned.alpha"},
    )
    assert unassigned.status_code == 403
    assert unassigned.json()["error"]["code"] == "PROJECT_ASSIGNMENT_REQUIRED"

    # Export rules: no raw export route exists; artifact responses are masked only.
    export_route = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_id}/export",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert export_route.status_code in (404, 405)
    profiles_list = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/profiles?snapshot_id={snapshot_id}",
        headers={HEADER: ALPHA_REVIEWER},
    )
    assert profiles_list.status_code == 200
    assert "alpha@example.test" not in json.dumps(profiles_list.json())

    # Archived project cannot be unmasked by an analyst.
    archive = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/archive",
        headers={HEADER: ALPHA_ADMIN},
        json={"reason": "P03 masking archive guard"},
    )
    assert archive.status_code == 200, archive.text
    archived_unmask = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_id}/masked-preview",
        headers={HEADER: ALPHA_ANALYST},
        params={"object_name": "crm_source_contacts", "unmask": "true"},
    )
    assert archived_unmask.status_code == 403
    assert archived_unmask.json()["error"]["code"] == "MASKED_VALUE_ACCESS_DENIED"
