from __future__ import annotations

import hashlib
import json
import socket
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
import pytest
from psycopg import sql as pg_sql
from fastapi.testclient import TestClient

from app.main import app
from tests.p02_helpers import write_cfb_encrypted, write_xlsx

client = TestClient(app)

HEADER = "X-Synthetic-User-Subject"
ALPHA_PROJECT = "20000000-0000-4000-8000-000000000001"
ARCHIVED_PROJECT = "20000000-0000-4000-8000-000000000002"
BETA_PROJECT = "20000000-0000-4000-8000-000000000003"
ALPHA_ANALYST = "dev.analyst.alpha"
ALPHA_REVIEWER = "dev.reviewer.alpha"
ALPHA_ADMIN = "dev.admin.alpha"
ALPHA_ADMIN_UNASSIGNED = "dev.admin.unassigned.alpha"
ALPHA_OPERATOR = "dev.operator.alpha"
BETA_ANALYST = "dev.analyst.beta"

ALPHA_TENANT = "11111111-1111-4111-8111-111111111111"
ALPHA_ANALYST_MEMBERSHIP = "10000000-0000-4000-8000-000000000001"
SECRET_SENTINEL = "p26-secret-sentinel-value-123"
READONLY_PASSWORD = "p26_ro_test_password_98765"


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
        "P02_MAX_ZIP_ENTRIES",
        "P02_MAX_UNCOMPRESSED_BYTES",
        "P02_MAX_COMPRESSION_RATIO",
    ):
        monkeypatch.delenv(name, raising=False)


def _fixture_dir(monkeypatch, tmp_path: Path) -> Path:
    directory = tmp_path / "fixtures"
    directory.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("P02_FIXTURE_DIR", str(directory))
    return directory


def _write_csv(directory: Path, name: str, content: str | bytes) -> Path:
    path = directory / name
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


def _create_connection(
    subject: str,
    project_id: str,
    *,
    name: str,
    connector_type: str,
    direction: str = "SOURCE",
    config: dict,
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


def _create_csv_connection(directory: Path, name: str = "accounts-csv"):
    _write_csv(directory, "accounts.csv", "account_id,name,created_on\nA01,Northwind,2025-01-02\nA02,Bluewater,2025-02-03\n")
    response = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name=name,
        connector_type="CSV",
        config={"fixture": "accounts.csv"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _acquire(subject: str, project_id: str, connection_id: str, options: dict | None = None):
    create = client.post(
        f"/api/v1/projects/{project_id}/connections/{connection_id}/acquisitions",
        headers={HEADER: subject},
        json={"options": options or {}},
    )
    if create.status_code != 202:
        return create, None
    job = create.json()
    run = client.post(
        f"/api/v1/projects/{project_id}/acquisitions/{job['id']}/run",
        headers={HEADER: subject},
    )
    return run, job


def _snapshot_detail(project_id: str, snapshot_id: str, subject: str = ALPHA_ANALYST):
    response = client.get(
        f"/api/v1/projects/{project_id}/snapshots/{snapshot_id}",
        headers={HEADER: subject},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _search_json(value) -> str:
    return json.dumps(value, default=str)


# ---------------------------------------------------------------- V02-01


def test_v02_01_capability_registry_and_unsupported_capabilities_fail_closed(
    monkeypatch, seeded_database_url, tmp_path
):
    _enable(monkeypatch, seeded_database_url)
    directory = _fixture_dir(monkeypatch, tmp_path)
    registry = client.get(
        "/api/v1/connectors/capabilities", headers={HEADER: ALPHA_ANALYST}
    )
    assert registry.status_code == 200
    payload = registry.json()
    for connector_type in ("CSV", "XLSX", "POSTGRESQL"):
        entry = payload["connector_types"][connector_type]
        assert entry["denied_capabilities"]["write"]
        assert entry["denied_capabilities"]["execute_sql"]
        assert entry["denied_capabilities"]["network_scan"]
        assert entry["denied_capabilities"]["continuous_sync"]
    assert "test_connection" in payload["connector_types"]["CSV"]["supported_capabilities"]["SOURCE"]
    assert "snapshot" not in payload["connector_types"]["POSTGRESQL"]["supported_capabilities"]["DESTINATION"]
    assert payload["secret_policy"] == "environment_reference_only"

    # Destination file connector is not a supported capability.
    destination_csv = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="dest-csv",
        connector_type="CSV",
        direction="DESTINATION",
        config={"fixture": "accounts.csv"},
    )
    assert destination_csv.status_code == 409
    assert destination_csv.json()["error"]["code"] == "CAPABILITY_NOT_SUPPORTED"

    # XLSX requires an explicit worksheet selection.
    write_xlsx(
        directory / "accounts.xlsx",
        [{"name": "Accounts", "rows": [["account_id", "name"], ["A01", "Northwind"]]}],
    )
    xlsx_conn = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="accounts-xlsx",
        connector_type="XLSX",
        config={"fixture": "accounts.xlsx"},
    )
    assert xlsx_conn.status_code == 201, xlsx_conn.text
    missing_sheet = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/connections/{xlsx_conn.json()['id']}/acquisitions",
        headers={HEADER: ALPHA_ANALYST},
        json={"options": {}},
    )
    assert missing_sheet.status_code == 422
    assert missing_sheet.json()["error"]["code"] == "WORKSHEET_REQUIRED"
    run, _job = _acquire(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        xlsx_conn.json()["id"],
        {"worksheet": "Accounts"},
    )
    assert run.status_code == 200, run.text
    assert run.json()["status"] == "COMPLETED"


def test_v02_01_csv_and_xlsx_adapters_health_discover_and_read_page(
    monkeypatch, seeded_database_url, tmp_path
):
    _enable(monkeypatch, seeded_database_url)
    directory = _fixture_dir(monkeypatch, tmp_path)
    connection = _create_csv_connection(directory)

    health = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/connections/{connection['id']}/test",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert health.status_code == 200, health.text
    assert health.json()["status"] == "ok"
    assert health.json()["read_only"] is True

    discover = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/connections/{connection['id']}/discover",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert discover.status_code == 200, discover.text
    discovered = discover.json()
    assert discovered["discovered_object_count"] == 1
    assert [col["name"] for col in discovered["objects"][0]["columns"]] == [
        "account_id",
        "name",
        "created_on",
    ]
    assert len(discovered["schema_hash"]) == 64

    run, job = _acquire(ALPHA_ANALYST, ALPHA_PROJECT, connection["id"])
    assert run.status_code == 200, run.text
    completed = run.json()
    assert completed["status"] == "COMPLETED"
    assert completed["progress_processed"] == 2
    snapshot = _snapshot_detail(ALPHA_PROJECT, completed["snapshot_id"])
    assert snapshot["row_count"] == 2
    assert snapshot["selected_objects"] == ["accounts"]
    assert snapshot["manifest"]["source_identity"]["fixture"] == "accounts.csv"
    assert snapshot["manifest"]["consistency"]["read_only"] is True

    page = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot['id']}/preview",
        headers={HEADER: ALPHA_REVIEWER},
        params={"object_name": "accounts", "cursor": 0, "limit": 1},
    )
    assert page.status_code == 200, page.text
    page_body = page.json()
    assert page_body["rows"] == [{"account_id": "A01", "name": "Northwind", "created_on": "2025-01-02"}]
    assert page_body["next_cursor"] == 1
    second = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot['id']}/preview",
        headers={HEADER: ALPHA_ANALYST},
        params={"object_name": "accounts", "cursor": 1, "limit": 5},
    )
    assert second.json()["rows"][0]["account_id"] == "A02"
    assert second.json()["next_cursor"] is None

    # XLSX with shared strings and two worksheets; one sheet selected.
    write_xlsx(
        directory / "workbook.xlsx",
        [
            {"name": "Accounts", "rows": [["account_id", "name"], ["A01", "Northwind"], ["A02", "Bluewater"]]},
            {"name": "Hidden", "rows": [["id"], ["1"]], "hidden": True},
        ],
        use_shared=True,
    )
    xlsx_connection = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="workbook-xlsx",
        connector_type="XLSX",
        config={"fixture": "workbook.xlsx"},
    ).json()
    xlsx_health = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/connections/{xlsx_connection['id']}/test",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert xlsx_health.status_code == 200
    assert xlsx_health.json()["worksheets"] == ["Accounts"]
    unknown_sheet, _ = _acquire(
        ALPHA_ANALYST, ALPHA_PROJECT, xlsx_connection["id"], {"worksheet": "Missing"}
    )
    assert unknown_sheet.status_code == 422
    assert unknown_sheet.json()["error"]["code"] == "WORKSHEET_NOT_FOUND"
    hidden_sheet, _ = _acquire(
        ALPHA_ANALYST, ALPHA_PROJECT, xlsx_connection["id"], {"worksheet": "Hidden"}
    )
    assert hidden_sheet.status_code == 422
    assert hidden_sheet.json()["error"]["code"] == "WORKSHEET_NOT_SELECTABLE"
    xlsx_run, _ = _acquire(
        ALPHA_ANALYST, ALPHA_PROJECT, xlsx_connection["id"], {"worksheet": "Accounts"}
    )
    assert xlsx_run.status_code == 200, xlsx_run.text
    xlsx_snapshot = _snapshot_detail(ALPHA_PROJECT, xlsx_run.json()["snapshot_id"])
    assert xlsx_snapshot["row_count"] == 2
    assert xlsx_snapshot["selected_objects"] == ["Accounts"]


# ---------------------------------------------------------------- V02-02


def test_v02_02_plaintext_secrets_and_secret_references_are_rejected(
    monkeypatch, seeded_database_url, tmp_path
):
    _enable(monkeypatch, seeded_database_url)
    directory = _fixture_dir(monkeypatch, tmp_path)
    _write_csv(directory, "accounts.csv", "account_id,name\nA01,Northwind\n")

    plaintext = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="plaintext",
        connector_type="POSTGRESQL",
        config={"host": "127.0.0.1", "port": 5432, "database": "source", "username": "ro", "password": SECRET_SENTINEL},
    )
    assert plaintext.status_code == 422
    assert plaintext.json()["error"]["code"] == "PLAINTEXT_SECRET_NOT_ALLOWED"
    assert SECRET_SENTINEL not in plaintext.text

    invalid_ref = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="bad-ref",
        connector_type="POSTGRESQL",
        config={"host": "127.0.0.1", "port": 5432, "database": "source", "username": "ro"},
        secret_ref=SECRET_SENTINEL,
    )
    assert invalid_ref.status_code == 422
    assert invalid_ref.json()["error"]["code"] == "SECRET_REF_INVALID"
    assert SECRET_SENTINEL not in invalid_ref.text

    # File connector rejects a credential reference.
    file_secret = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="file-secret",
        connector_type="CSV",
        config={"fixture": "accounts.csv"},
        secret_ref="env:P02_UNUSED_SECRET",
    )
    assert file_secret.status_code == 422
    assert file_secret.json()["error"]["code"] == "CONNECTION_CONFIG_INVALID"


def test_v02_02_endpoint_allowlist_private_block_and_tls_policy(
    monkeypatch, seeded_database_url, tmp_path
):
    _enable(monkeypatch, seeded_database_url)
    base_config = {
        "host": "127.0.0.1",
        "port": 5432,
        "database": "source_db",
        "username": "ro_user",
        "sslmode": "disable",
    }
    # Deny by default: empty allowlist.
    denied = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="no-allowlist",
        connector_type="POSTGRESQL",
        config=base_config,
        secret_ref="env:P02_SECRET_SOURCE",
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "ENDPOINT_NOT_APPROVED"

    # Explicit allowlist entry, but private/loopback not authorized.
    monkeypatch.setenv("P02_APPROVED_ENDPOINTS", "127.0.0.1:5432")
    private_denied = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="private-denied",
        connector_type="POSTGRESQL",
        config=base_config,
        secret_ref="env:P02_SECRET_SOURCE",
    )
    assert private_denied.status_code == 403
    assert private_denied.json()["error"]["code"] == "ENDPOINT_BLOCKED"

    # Metadata address is blocked even if explicitly listed.
    monkeypatch.setenv("P02_ALLOW_PRIVATE_ENDPOINTS", "true")
    monkeypatch.setenv("P02_APPROVED_ENDPOINTS", "169.254.169.254:5432")
    metadata = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="metadata",
        connector_type="POSTGRESQL",
        config={**base_config, "host": "169.254.169.254"},
        secret_ref="env:P02_SECRET_SOURCE",
    )
    assert metadata.status_code == 403
    assert metadata.json()["error"]["code"] == "ENDPOINT_BLOCKED"

    # TLS required policy rejects sslmode=disable.
    monkeypatch.setenv("P02_APPROVED_ENDPOINTS", "127.0.0.1:5432")
    monkeypatch.setenv("P02_REQUIRE_TLS", "true")
    tls_denied = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="tls-denied",
        connector_type="POSTGRESQL",
        config=base_config,
        secret_ref="env:P02_SECRET_SOURCE",
    )
    assert tls_denied.status_code == 403
    assert tls_denied.json()["error"]["code"] == "TLS_REQUIRED"

    allowed = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="tls-allowed",
        connector_type="POSTGRESQL",
        config={**base_config, "sslmode": "require"},
        secret_ref="env:P02_SECRET_SOURCE",
    )
    assert allowed.status_code == 201, allowed.text
    assert allowed.json()["secret_ref"] == "env:P02_SECRET_SOURCE"
    assert "password" not in allowed.json()["config"]


def test_v02_02_no_credentials_in_responses_audit_or_snapshot(
    monkeypatch, seeded_database_url, tmp_path
):
    _enable(monkeypatch, seeded_database_url)
    directory = _fixture_dir(monkeypatch, tmp_path)
    monkeypatch.setenv("P02_APPROVED_ENDPOINTS", "127.0.0.1:5432")
    monkeypatch.setenv("P02_ALLOW_PRIVATE_ENDPOINTS", "true")
    monkeypatch.setenv("P02_SECRET_SOURCE", SECRET_SENTINEL)
    connection = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="unreachable-source",
        connector_type="POSTGRESQL",
        config={"host": "127.0.0.1", "port": 5432, "database": "nope", "username": "nope", "sslmode": "disable"},
        secret_ref="env:P02_SECRET_SOURCE",
    )
    assert connection.status_code == 201, connection.text
    assert SECRET_SENTINEL not in connection.text

    failed = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/connections/{connection.json()['id']}/test",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert failed.status_code in (403, 502, 504)
    assert SECRET_SENTINEL not in failed.text
    assert failed.json()["error"]["code"] in {
        "CONNECTOR_AUTH_FAILED",
        "CONNECTOR_UNAVAILABLE",
        "CONNECTOR_PERMISSION_DENIED",
    }

    audit = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/audit?limit=100",
        headers={HEADER: ALPHA_ADMIN},
    )
    assert audit.status_code == 200
    assert SECRET_SENTINEL not in audit.text

    # CSV snapshot preview with secret-looking text is redacted and formula-like
    # values stay inert text.
    _write_csv(
        directory,
        "secretish.csv",
        "account_id,note\nA01,password=hunter2\nA02,=1+1\n",
    )
    csv_conn = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="secretish",
        connector_type="CSV",
        config={"fixture": "secretish.csv"},
    ).json()
    run, _ = _acquire(ALPHA_ANALYST, ALPHA_PROJECT, csv_conn["id"])
    assert run.status_code == 200, run.text
    snapshot = _snapshot_detail(ALPHA_PROJECT, run.json()["snapshot_id"])
    assert "hunter2" not in _search_json(snapshot)
    preview_rows = snapshot["manifest"]["objects"][0]["preview"]
    assert preview_rows[1]["note"] == "=1+1"  # inert text, not evaluated
    assert snapshot["manifest"]["objects"][0]["formula_like_cells"] == 1
    jobs = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/acquisitions?limit=100".split("?")[0],
        headers={HEADER: ALPHA_ANALYST},
    )
    assert SECRET_SENTINEL not in jobs.text


# ---------------------------------------------------------------- V02-03


def test_v02_03_snapshot_provenance_versions_and_immutability(
    monkeypatch, seeded_database_url, tmp_path
):
    _enable(monkeypatch, seeded_database_url)
    directory = _fixture_dir(monkeypatch, tmp_path)
    connection = _create_csv_connection(directory)

    first_run, _ = _acquire(ALPHA_ANALYST, ALPHA_PROJECT, connection["id"])
    assert first_run.status_code == 200, first_run.text
    first = _snapshot_detail(ALPHA_PROJECT, first_run.json()["snapshot_id"])
    assert first["tenant_id"] == ALPHA_TENANT
    assert first["project_id"] == ALPHA_PROJECT
    assert first["connection_id"] == connection["id"]
    assert first["version"] == 1
    assert len(first["schema_hash"]) == 64
    assert len(first["content_hash"]) == 64
    assert len(first["manifest_sha256"]) == 64
    recomputed = hashlib.sha256(
        json.dumps(first["manifest"], sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    assert first["manifest_sha256"] == recomputed
    assert first["captured_at"]

    # Re-read same acquisition: new immutable version, previous history kept.
    second_run, _ = _acquire(ALPHA_ANALYST, ALPHA_PROJECT, connection["id"])
    assert second_run.status_code == 200
    second = _snapshot_detail(ALPHA_PROJECT, second_run.json()["snapshot_id"])
    assert second["version"] == 2
    assert second["content_hash"] == first["content_hash"]
    assert second["schema_hash"] == first["schema_hash"]
    assert second["id"] != first["id"]
    first_again = _snapshot_detail(ALPHA_PROJECT, first["id"])
    assert first_again == first

    # Changed input creates a new version with a changed content hash.
    _write_csv(
        directory,
        "accounts.csv",
        "account_id,name,created_on\nA01,Northwind,2025-01-02\nA02,Bluewater,2025-02-03\nA03,Changed,2025-03-04\n",
    )
    third_run, _ = _acquire(ALPHA_ANALYST, ALPHA_PROJECT, connection["id"])
    assert third_run.status_code == 200
    third = _snapshot_detail(ALPHA_PROJECT, third_run.json()["snapshot_id"])
    assert third["version"] == 3
    assert third["content_hash"] != first["content_hash"]
    assert third["row_count"] == 3
    assert _snapshot_detail(ALPHA_PROJECT, first["id"]) == first

    listed = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/snapshots",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert listed.status_code == 200
    assert listed.json()["total"] == 3
    assert [item["version"] for item in listed.json()["items"]] == [3, 2, 1]

    with psycopg.connect(seeded_database_url) as db:
        with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
            db.execute("UPDATE connector_snapshots SET content_hash = %s WHERE id = %s", ("0" * 64, first["id"]))
        db.rollback()
        with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
            db.execute("DELETE FROM connector_snapshots WHERE id = %s", (first["id"],))
        db.rollback()
        version_rows = db.execute(
            "SELECT version, content_hash FROM connector_snapshots WHERE connection_id = %s ORDER BY version",
            (connection["id"],),
        ).fetchall()
    assert [row[0] for row in version_rows] == [1, 2, 3]
    assert version_rows[0][1] == first["content_hash"]


def test_v02_03_tenant_project_scope_roles_and_archive_guards(
    monkeypatch, seeded_database_url, tmp_path
):
    _enable(monkeypatch, seeded_database_url)
    directory = _fixture_dir(monkeypatch, tmp_path)
    connection = _create_csv_connection(directory)
    run, _ = _acquire(ALPHA_ANALYST, ALPHA_PROJECT, connection["id"])
    snapshot_id = run.json()["snapshot_id"]

    # Reviewer and operator have read access but no connection actions.
    for subject in (ALPHA_REVIEWER, ALPHA_OPERATOR, ALPHA_ADMIN):
        listed = client.get(
            f"/api/v1/projects/{ALPHA_PROJECT}/connections",
            headers={HEADER: subject},
        )
        assert listed.status_code == 200
        assert listed.json()["total"] == 1
        denied = _create_connection(
            subject,
            ALPHA_PROJECT,
            name=f"blocked-{subject}",
            connector_type="CSV",
            config={"fixture": "accounts.csv"},
        )
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "ROLE_NOT_ALLOWED"

    unassigned = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/connections",
        headers={HEADER: ALPHA_ADMIN_UNASSIGNED},
    )
    assert unassigned.status_code == 403
    assert unassigned.json()["error"]["code"] == "PROJECT_ASSIGNMENT_REQUIRED"

    # Cross-tenant access stays hidden.
    cross_connection = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/connections/{connection['id']}",
        headers={HEADER: BETA_ANALYST},
    )
    assert cross_connection.status_code == 404
    cross_snapshot = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_id}",
        headers={HEADER: BETA_ANALYST},
    )
    assert cross_snapshot.status_code == 404
    cross_preview = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_id}/preview",
        headers={HEADER: BETA_ANALYST},
    )
    assert cross_preview.status_code == 404

    # Archived project: API blocks new connections; direct DB insert is blocked.
    archived = client.post(
        f"/api/v1/projects/{ARCHIVED_PROJECT}/connections",
        headers={HEADER: ALPHA_REVIEWER},
        json={
            "name": "archived-connection",
            "connector_type": "CSV",
            "direction": "SOURCE",
            "config": {"fixture": "accounts.csv"},
        },
    )
    # Reviewer is not assigned to this project at all; analyst is not either.
    reviewer_archived = client.post(
        f"/api/v1/projects/{ARCHIVED_PROJECT}/connections",
        headers={HEADER: ALPHA_ANALYST},
        json={
            "name": "archived-connection",
            "connector_type": "CSV",
            "direction": "SOURCE",
            "config": {"fixture": "accounts.csv"},
        },
    )
    assert archived.status_code in (403, 404)
    assert reviewer_archived.status_code in (403, 404)

    # Archive Alpha and verify direct DB guard on snapshot/connection inserts.
    admin_archive = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/archive",
        headers={HEADER: ALPHA_ADMIN},
        json={"reason": "P02 archive guard check"},
    )
    assert admin_archive.status_code == 200
    blocked_create = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="after-archive",
        connector_type="CSV",
        config={"fixture": "accounts.csv"},
    )
    assert blocked_create.status_code == 409
    assert blocked_create.json()["error"]["code"] == "PROJECT_ARCHIVED"
    with psycopg.connect(seeded_database_url) as db:
        with pytest.raises(psycopg.errors.RaiseException, match="PROJECT_ARCHIVED"):
            db.execute(
                """
                INSERT INTO connector_connections (
                    tenant_id, project_id, name, connector_type, direction,
                    config, created_by_membership_id
                )
                VALUES (%s, %s, 'direct-archive', 'CSV', 'SOURCE', '{}'::jsonb, %s)
                """,
                (ALPHA_TENANT, ALPHA_PROJECT, ALPHA_ANALYST_MEMBERSHIP),
            )
        db.rollback()
        with pytest.raises(psycopg.errors.RaiseException, match="PROJECT_ARCHIVED"):
            db.execute(
                """
                INSERT INTO connector_snapshots (
                    tenant_id, project_id, connection_id, version, connector_type,
                    direction, source_identity, selected_objects, captured_at,
                    manifest, schema_hash, content_hash, manifest_sha256,
                    row_count, created_by_membership_id
                )
                VALUES (%s, %s, %s, 99, 'CSV', 'SOURCE', '{}'::jsonb, '[]'::jsonb,
                        now(), '{}'::jsonb, %s, %s, %s, 0, %s)
                """,
                (
                    ALPHA_TENANT,
                    ALPHA_PROJECT,
                    connection["id"],
                    "a" * 64,
                    "b" * 64,
                    "c" * 64,
                    ALPHA_ANALYST_MEMBERSHIP,
                ),
            )
        db.rollback()


# ---------------------------------------------------------------- V02-04


def test_v02_04_csv_rejections_and_bounds(monkeypatch, seeded_database_url, tmp_path):
    _enable(monkeypatch, seeded_database_url)
    directory = _fixture_dir(monkeypatch, tmp_path)

    def expect_failure(name: str, fixture: str, expected_code: str, status: int, *, env: dict | None = None):
        if env:
            for key, value in env.items():
                monkeypatch.setenv(key, value)
        _write_csv(directory, fixture, fixture_content[fixture])
        connection = _create_connection(
            ALPHA_ANALYST,
            ALPHA_PROJECT,
            name=name,
            connector_type="CSV",
            config={"fixture": fixture},
        ).json()
        run, _ = _acquire(ALPHA_ANALYST, ALPHA_PROJECT, connection["id"])
        assert run.status_code == status, f"{name}: {run.status_code} {run.text}"
        assert run.json()["error"]["code"] == expected_code

    fixture_content = {
        "dup.csv": "id,Name,name\n1,a,b\n",
        "blank.csv": "id,,name\n1,a,b\n",
        "ragged.csv": "id,name\n1,a\n2,b,c\n",
        "badutf.csv": b"id,name\n1,\xff\xfe\n",
        "nul.csv": "id,name\n1,a\x00b\n",
    }
    expect_failure("dup", "dup.csv", "DUPLICATE_HEADER", 422)
    expect_failure("blank", "blank.csv", "INVALID_HEADER", 422)
    expect_failure("ragged", "ragged.csv", "CORRUPT_FILE", 422)
    expect_failure("badutf", "badutf.csv", "CORRUPT_FILE", 422)
    expect_failure("nul", "nul.csv", "CORRUPT_FILE", 422)

    # Oversize by byte limit.
    _write_csv(directory, "big.csv", "id,name\n" + "".join(f"{i},name{i}\n" for i in range(60)))
    monkeypatch.setenv("P02_MAX_FILE_BYTES", "200")
    big = _create_connection(
        ALPHA_ANALYST, ALPHA_PROJECT, name="big", connector_type="CSV", config={"fixture": "big.csv"}
    ).json()
    big_run, _ = _acquire(ALPHA_ANALYST, ALPHA_PROJECT, big["id"])
    assert big_run.status_code == 413
    assert big_run.json()["error"]["code"] == "FILE_TOO_LARGE"

    # Row limit exceeded.
    monkeypatch.setenv("P02_MAX_FILE_BYTES", "5000000")
    monkeypatch.setenv("P02_MAX_ROWS", "5")
    rows_run, _ = _acquire(ALPHA_ANALYST, ALPHA_PROJECT, big["id"])
    assert rows_run.status_code == 413
    assert rows_run.json()["error"]["code"] == "ROW_LIMIT_EXCEEDED"
    jobs = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/acquisitions?connection_id={big['id']}",
        headers={HEADER: ALPHA_ANALYST},
    ).json()
    failed_jobs = [job for job in jobs["items"] if job["status"] == "FAILED"]
    assert failed_jobs and failed_jobs[0]["error_code"] == "ROW_LIMIT_EXCEEDED"
    assert failed_jobs[0]["error_message"]


def test_v02_04_xlsx_rejects_formula_macro_encryption_corrupt_and_bombs(
    monkeypatch, seeded_database_url, tmp_path
):
    _enable(monkeypatch, seeded_database_url)
    directory = _fixture_dir(monkeypatch, tmp_path)

    def run_xlsx(name: str, fixture: str, expected_code: str, status: int = 422, env: dict | None = None):
        if env:
            for key, value in env.items():
                monkeypatch.setenv(key, value)
        connection = _create_connection(
            ALPHA_ANALYST,
            ALPHA_PROJECT,
            name=name,
            connector_type="XLSX",
            config={"fixture": fixture},
        )
        assert connection.status_code == 201, connection.text
        run, _ = _acquire(
            ALPHA_ANALYST,
            ALPHA_PROJECT,
            connection.json()["id"],
            {"worksheet": "Accounts"},
        )
        assert run.status_code == status, f"{name}: {run.status_code} {run.text}"
        assert run.json()["error"]["code"] == expected_code

    # Formula cell must be rejected and never evaluated.
    write_xlsx(
        directory / "formula.xlsx",
        [{"name": "Accounts", "rows": [["account_id", "total"], ["A01", "1"], ["A02", "2"]], "formula_cell": (1, 1)}],
    )
    run_xlsx("formula", "formula.xlsx", "FORMULA_NOT_ALLOWED")

    # Macro entry inside the archive and .xlsm extension.
    write_xlsx(
        directory / "macro.xlsx",
        [{"name": "Accounts", "rows": [["account_id"], ["A01"]]}],
        macro_entry=True,
    )
    run_xlsx("macro", "macro.xlsx", "MACRO_NOT_ALLOWED")
    write_xlsx(
        directory / "macro2.xlsm",
        [{"name": "Accounts", "rows": [["account_id"], ["A01"]]}],
    )
    run_xlsx("xlsm", "macro2.xlsm", "MACRO_NOT_ALLOWED")

    # Encrypted CFB container and encrypted OOXML package markers.
    write_cfb_encrypted(directory / "encrypted.xlsx")
    run_xlsx("encrypted-cfb", "encrypted.xlsx", "ENCRYPTED_FILE")
    write_xlsx(
        directory / "encrypted2.xlsx",
        [{"name": "Accounts", "rows": [["account_id"], ["A01"]]}],
        encrypted_marker=True,
    )
    run_xlsx("encrypted-zip", "encrypted2.xlsx", "ENCRYPTED_FILE")

    # Corrupt archive and corrupt sheet XML.
    (directory / "corrupt.xlsx").write_bytes(b"not a zip file")
    run_xlsx("corrupt", "corrupt.xlsx", "CORRUPT_FILE")
    write_xlsx(
        directory / "corrupt_sheet.xlsx",
        [{"name": "Accounts", "rows": [["account_id"], ["A01"]]}],
        corrupt_sheet=True,
    )
    run_xlsx("corrupt-sheet", "corrupt_sheet.xlsx", "CORRUPT_FILE")

    # Archive bomb limits: entry count and uncompressed size.
    write_xlsx(
        directory / "entries.xlsx",
        [{"name": "Accounts", "rows": [["account_id"], ["A01"]]}],
    )
    run_xlsx("entries", "entries.xlsx", "ARCHIVE_BOMB", env={"P02_MAX_ZIP_ENTRIES": "2"})
    run_xlsx("uncompressed", "entries.xlsx", "ARCHIVE_BOMB", env={"P02_MAX_UNCOMPRESSED_BYTES": "100"})
    monkeypatch.delenv("P02_MAX_ZIP_ENTRIES", raising=False)
    monkeypatch.delenv("P02_MAX_UNCOMPRESSED_BYTES", raising=False)
    monkeypatch.delenv("P02_MAX_COMPRESSION_RATIO", raising=False)


def test_v02_04_cancellation_stops_at_chunk_boundary_and_leaves_no_snapshot(
    monkeypatch, seeded_database_url, tmp_path
):
    _enable(monkeypatch, seeded_database_url)
    directory = _fixture_dir(monkeypatch, tmp_path)
    monkeypatch.setenv("P02_CHUNK_ROWS", "5")
    lines = ["account_id,name"] + [f"A{i:05d},Name {i}" for i in range(6000)]
    _write_csv(directory, "large.csv", "\n".join(lines) + "\n")
    connection = _create_connection(
        ALPHA_ANALYST,
        ALPHA_PROJECT,
        name="large",
        connector_type="CSV",
        config={"fixture": "large.csv"},
    ).json()

    create = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/connections/{connection['id']}/acquisitions",
        headers={HEADER: ALPHA_ANALYST},
        json={"options": {}},
    )
    assert create.status_code == 202
    job_id = create.json()["id"]

    def run_job():
        local = TestClient(app)
        return local.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/acquisitions/{job_id}/run",
            headers={HEADER: ALPHA_ANALYST},
        )

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(run_job)
        cancel_response = None
        deadline_loops = 2000
        for _ in range(deadline_loops):
            status = client.get(
                f"/api/v1/projects/{ALPHA_PROJECT}/acquisitions/{job_id}",
                headers={HEADER: ALPHA_ANALYST},
            ).json()
            if status["status"] == "RUNNING" and status["progress_processed"] > 0:
                cancel_response = client.post(
                    f"/api/v1/projects/{ALPHA_PROJECT}/acquisitions/{job_id}/cancel",
                    headers={HEADER: ALPHA_ANALYST},
                )
                break
            if status["status"] in ("COMPLETED", "FAILED", "CANCELLED"):
                break
        run_response = future.result(timeout=60)

    assert cancel_response is not None, "Test could not observe a running acquisition to cancel"
    assert cancel_response.status_code == 200, cancel_response.text
    assert cancel_response.json()["cancel_requested"] is True
    assert run_response.status_code == 200, run_response.text
    final = run_response.json()
    assert final["status"] == "CANCELLED"
    assert final["snapshot_id"] is None
    assert final["progress_processed"] < 6000
    snapshots = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/snapshots?connection_id={connection['id']}",
        headers={HEADER: ALPHA_ANALYST},
    ).json()
    assert snapshots["total"] == 0
    audit = client.get(
        f"/api/v1/projects/{ALPHA_PROJECT}/audit?limit=100",
        headers={HEADER: ALPHA_ADMIN},
    ).json()
    assert any(item["action"] == "SNAPSHOT_ACQUISITION_CANCELLED" for item in audit["items"])
    # Cancelling an already-finished job fails visibly.
    finished_cancel = client.post(
        f"/api/v1/projects/{ALPHA_PROJECT}/acquisitions/{job_id}/cancel",
        headers={HEADER: ALPHA_ANALYST},
    )
    assert finished_cancel.status_code == 409
    assert finished_cancel.json()["error"]["code"] == "ACQUISITION_ALREADY_FINISHED"


# ---------------------------------------------------------------- V02-05


def _create_endpoint_databases(database_url: str):
    parsed = urlsplit(database_url)
    host = parsed.hostname
    port = parsed.port or 5432
    user = parsed.username
    password = parsed.password
    admin_url = f"postgresql://{user}:{password}@{host}:{port}/postgres"
    suffix = hashlib.sha256(database_url.encode("utf-8")).hexdigest()[:8]
    source_name = f"p26_p02_src_{suffix}"
    destination_name = f"p26_p02_dst_{suffix}"
    role_name = f"p26_p02_ro_{suffix}"
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{source_name}"')
        admin.execute(f'DROP DATABASE IF EXISTS "{destination_name}"')
        admin.execute(f'DROP ROLE IF EXISTS "{role_name}"')
        admin.execute(
            pg_sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                pg_sql.Identifier(role_name), pg_sql.Literal(READONLY_PASSWORD)
            )
        )
        admin.execute(f'CREATE DATABASE "{source_name}"')
        admin.execute(f'CREATE DATABASE "{destination_name}"')
    source_url = f"postgresql://{user}:{password}@{host}:{port}/{source_name}"
    destination_url = f"postgresql://{user}:{password}@{host}:{port}/{destination_name}"
    return {
        "host": host,
        "port": port,
        "user": user,
        "admin_url": admin_url,
        "source_name": source_name,
        "destination_name": destination_name,
        "role_name": role_name,
        "source_url": source_url,
        "destination_url": destination_url,
    }


def _drop_endpoint_databases(env: dict) -> None:
    with psycopg.connect(env["admin_url"], autocommit=True) as admin:
        for db_name in (env["source_name"], env["destination_name"]):
            db_url = env["source_url"] if db_name == env["source_name"] else env["destination_url"]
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


def test_v02_05_read_only_permissions_deny_source_and_destination_mutation(
    monkeypatch, seeded_database_url
):
    _enable(monkeypatch, seeded_database_url)
    env = _create_endpoint_databases(seeded_database_url)
    try:
        with psycopg.connect(env["source_url"], autocommit=True) as source:
            source.execute(
                """
                CREATE TABLE public.accounts (
                    account_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    created_on DATE NOT NULL
                )
                """
            )
            source.execute(
                "INSERT INTO public.accounts VALUES ('A01', 'Northwind', '2025-01-02'), ('A02', 'Bluewater', '2025-02-03')"
            )
            source.execute("CREATE TABLE public.contacts (contact_id TEXT PRIMARY KEY, account_id TEXT NOT NULL)")
            source.execute("INSERT INTO public.contacts VALUES ('C01', 'A01')")
            source.execute(f'GRANT CONNECT ON DATABASE "{env["source_name"]}" TO "{env["role_name"]}"')
            source.execute(f'GRANT USAGE ON SCHEMA public TO "{env["role_name"]}"')
            source.execute(f'GRANT SELECT ON TABLE public.accounts, public.contacts TO "{env["role_name"]}"')
        with psycopg.connect(env["destination_url"], autocommit=True) as destination:
            destination.execute(
                "CREATE TABLE public.target_accounts (account_id TEXT PRIMARY KEY, name TEXT NOT NULL)"
            )
            destination.execute("INSERT INTO public.target_accounts VALUES ('T01', 'Destination Row')")
            destination.execute(f'GRANT CONNECT ON DATABASE "{env["destination_name"]}" TO "{env["role_name"]}"')
            destination.execute(f'GRANT USAGE ON SCHEMA public TO "{env["role_name"]}"')
            destination.execute(f'GRANT SELECT ON TABLE public.target_accounts TO "{env["role_name"]}"')

        ro_source_url = (
            f"postgresql://{env['role_name']}:{READONLY_PASSWORD}@{env['host']}:{env['port']}/{env['source_name']}"
        )
        ro_destination_url = (
            f"postgresql://{env['role_name']}:{READONLY_PASSWORD}@{env['host']}:{env['port']}/{env['destination_name']}"
        )
        # Actual database privilege evidence: every mutation is denied for the role.
        with psycopg.connect(ro_source_url, autocommit=True) as ro:
            assert ro.execute("SELECT COUNT(*) FROM public.accounts").fetchone()[0] == 2
            for statement in (
                "INSERT INTO public.accounts VALUES ('A03', 'Blocked', '2025-03-04')",
                "UPDATE public.accounts SET name = 'Changed' WHERE account_id = 'A01'",
                "DELETE FROM public.accounts WHERE account_id = 'A01'",
                "CREATE TABLE public.blocked_table (id INT)",
                "DROP TABLE public.accounts",
            ):
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    ro.execute(statement)
        with psycopg.connect(ro_destination_url, autocommit=True) as ro:
            assert ro.execute("SELECT COUNT(*) FROM public.target_accounts").fetchone()[0] == 1
            for statement in (
                "INSERT INTO public.target_accounts VALUES ('T02', 'Blocked')",
                "UPDATE public.target_accounts SET name = 'Changed' WHERE account_id = 'T01'",
                "DELETE FROM public.target_accounts WHERE account_id = 'T01'",
            ):
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    ro.execute(statement)

        monkeypatch.setenv("P02_APPROVED_ENDPOINTS", f"{env['host']}:{env['port']}")
        monkeypatch.setenv("P02_ALLOW_PRIVATE_ENDPOINTS", "true")
        monkeypatch.setenv("P02_SECRET_SOURCE", READONLY_PASSWORD)
        monkeypatch.setenv("P02_SECRET_DESTINATION", READONLY_PASSWORD)

        destination_before = None
        with psycopg.connect(env["destination_url"]) as destination:
            destination_before = destination.execute(
                "SELECT account_id, name FROM public.target_accounts ORDER BY account_id"
            ).fetchall()

        source_connection = _create_connection(
            ALPHA_ANALYST,
            ALPHA_PROJECT,
            name="source-readonly",
            connector_type="POSTGRESQL",
            direction="SOURCE",
            config={
                "host": env["host"],
                "port": env["port"],
                "database": env["source_name"],
                "username": env["role_name"],
                "sslmode": "disable",
            },
            secret_ref="env:P02_SECRET_SOURCE",
        )
        assert source_connection.status_code == 201, source_connection.text
        source_id = source_connection.json()["id"]

        health = client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/connections/{source_id}/test",
            headers={HEADER: ALPHA_ANALYST},
        )
        assert health.status_code == 200, health.text
        assert health.json()["read_only"] is True

        discovered = client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/connections/{source_id}/discover",
            headers={HEADER: ALPHA_ANALYST},
        )
        assert discovered.status_code == 200, discovered.text
        object_names = {item["name"] for item in discovered.json()["objects"]}
        assert object_names == {"public.accounts", "public.contacts"}

        first_run, _ = _acquire(
            ALPHA_ANALYST,
            ALPHA_PROJECT,
            source_id,
            {"objects": ["public.accounts", "public.contacts"]},
        )
        assert first_run.status_code == 200, first_run.text
        first_snapshot = _snapshot_detail(ALPHA_PROJECT, first_run.json()["snapshot_id"])
        assert first_snapshot["row_count"] == 3
        assert first_snapshot["selected_objects"] == ["public.accounts", "public.contacts"]
        assert first_snapshot["manifest"]["consistency"]["read_only"] is True
        assert first_snapshot["manifest"]["consistency"]["isolation"] == "REPEATABLE READ"
        assert first_snapshot["manifest"]["consistency"]["consistency_token"]

        second_run, _ = _acquire(
            ALPHA_ANALYST,
            ALPHA_PROJECT,
            source_id,
            {"objects": ["public.accounts", "public.contacts"]},
        )
        second_snapshot = _snapshot_detail(ALPHA_PROJECT, second_run.json()["snapshot_id"])
        assert second_snapshot["version"] == first_snapshot["version"] + 1
        assert second_snapshot["content_hash"] == first_snapshot["content_hash"]

        preview = client.get(
            f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{first_snapshot['id']}/preview",
            headers={HEADER: ALPHA_ANALYST},
            params={"object_name": "public.accounts", "cursor": 0, "limit": 10},
        )
        assert preview.status_code == 200
        assert preview.json()["rows"][0]["account_id"] == "A01"

        # Destination inspection is read-only metadata; snapshot is not supported.
        destination_connection = _create_connection(
            ALPHA_ANALYST,
            ALPHA_PROJECT,
            name="destination-readonly",
            connector_type="POSTGRESQL",
            direction="DESTINATION",
            config={
                "host": env["host"],
                "port": env["port"],
                "database": env["destination_name"],
                "username": env["role_name"],
                "sslmode": "disable",
            },
            secret_ref="env:P02_SECRET_DESTINATION",
        )
        assert destination_connection.status_code == 201, destination_connection.text
        destination_id = destination_connection.json()["id"]
        destination_health = client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/connections/{destination_id}/test",
            headers={HEADER: ALPHA_ANALYST},
        )
        assert destination_health.status_code == 200, destination_health.text
        destination_discover = client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/connections/{destination_id}/discover",
            headers={HEADER: ALPHA_ANALYST},
        )
        assert destination_discover.status_code == 200
        assert [item["name"] for item in destination_discover.json()["objects"]] == ["public.target_accounts"]
        destination_snapshot = client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/connections/{destination_id}/acquisitions",
            headers={HEADER: ALPHA_ANALYST},
            json={"options": {}},
        )
        assert destination_snapshot.status_code == 409
        assert destination_snapshot.json()["error"]["code"] == "CAPABILITY_NOT_SUPPORTED"

        with psycopg.connect(env["source_url"]) as source:
            source_after = source.execute(
                "SELECT account_id, name FROM public.accounts ORDER BY account_id"
            ).fetchall()
            source_tables = {
                row[0]
                for row in source.execute(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
                ).fetchall()
            }
        with psycopg.connect(env["destination_url"]) as destination:
            destination_after = destination.execute(
                "SELECT account_id, name FROM public.target_accounts ORDER BY account_id"
            ).fetchall()
        assert source_after == [("A01", "Northwind"), ("A02", "Bluewater")]
        assert source_tables == {"accounts", "contacts"}
        assert destination_after == destination_before == [("T01", "Destination Row")]

        # Revoked credentials produce a visible, sanitized safe failure.
        with psycopg.connect(env["admin_url"], autocommit=True) as admin:
            admin.execute(
                pg_sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                    pg_sql.Identifier(env["role_name"]),
                    pg_sql.Literal("p26_rotated_password_unknown_to_env"),
                )
            )
        revoked_auth = client.post(
            f"/api/v1/projects/{ALPHA_PROJECT}/connections/{source_id}/test",
            headers={HEADER: ALPHA_ANALYST},
        )
        assert revoked_auth.status_code == 502
        assert revoked_auth.json()["error"]["code"] == "CONNECTOR_AUTH_FAILED"
        assert READONLY_PASSWORD not in revoked_auth.text
        assert "p26_rotated_password_unknown_to_env" not in revoked_auth.text
        denied_run, _ = _acquire(
            ALPHA_ANALYST,
            ALPHA_PROJECT,
            source_id,
            {"objects": ["public.accounts"]},
        )
        assert denied_run.status_code == 502
        assert denied_run.json()["error"]["code"] == "CONNECTOR_AUTH_FAILED"

        # Restore access, then revoke SELECT: permission failure stays sanitized.
        with psycopg.connect(env["admin_url"], autocommit=True) as admin:
            admin.execute(
                pg_sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                    pg_sql.Identifier(env["role_name"]),
                    pg_sql.Literal(READONLY_PASSWORD),
                )
            )
        with psycopg.connect(env["source_url"], autocommit=True) as source:
            source.execute(f'REVOKE SELECT ON TABLE public.accounts FROM "{env["role_name"]}"')
        permission_run, _ = _acquire(
            ALPHA_ANALYST,
            ALPHA_PROJECT,
            source_id,
            {"objects": ["public.accounts"]},
        )
        assert permission_run.status_code == 403, permission_run.text
        assert permission_run.json()["error"]["code"] == "CONNECTOR_PERMISSION_DENIED"
        assert READONLY_PASSWORD not in permission_run.text
    finally:
        _drop_endpoint_databases(env)
