"""Run the P04 Mapping Studio browser walkthrough on isolated servers."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg

REPO_ROOT = Path(__file__).resolve().parents[4]
BACKEND = REPO_ROOT / "backend"
FRONTEND = REPO_ROOT / "frontend"
FIXTURE = BACKEND / "fixtures" / "w01_development_fixtures.sql"
P03_FIXTURES = BACKEND / "fixtures" / "p03"
GOLDEN = json.loads((BACKEND / "fixtures" / "p04" / "golden_labels.json").read_text(encoding="utf-8"))
EVIDENCE = Path(__file__).resolve().parents[1]
OUT_DIR = EVIDENCE / "ui"
UI_OUT = OUT_DIR / "P04_UI_WALKTHROUGH.json"
UI_SCRIPT = EVIDENCE / "scripts" / "p04_ui_walkthrough.cjs"
LOG_OUT = EVIDENCE / "logs" / "p04-ui-walkthrough.log"

ALPHA_TENANT = "11111111-1111-4111-8111-111111111111"
ALPHA_PROJECT = "20000000-0000-4000-8000-000000000001"
ALPHA_MEMBERSHIP = "10000000-0000-4000-8000-000000000001"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_http(url: str, process: subprocess.Popen, timeout: float = 40) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Process exited early with code {process.returncode}")
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status < 500:
                    return
        except OSError:
            pass
        time.sleep(0.25)
    raise RuntimeError(f"Server did not become ready: {url}")


def stop_process(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)


def seed_schemas(database_url: str) -> None:
    sys.path.insert(0, str(BACKEND))
    from app.discovery.schema import normalize_discovered_schema, normalized_schema_hash

    spec = GOLDEN["domains"]["crm"]
    source_objects = []
    for object_name, fixture in spec["source_fixtures"].items():
        header = (P03_FIXTURES / fixture).read_text(encoding="utf-8").splitlines()[0]
        columns = [name.strip() for name in header.split(",")]
        source_objects.append(
            {
                "name": object_name,
                "columns": [
                    {"name": column, "type": "text", "nullable": True, "primary_key": False}
                    for column in columns
                ],
            }
        )
    source_normalized = normalize_discovered_schema(
        {"objects": source_objects}, connector_type="CSV", direction="SOURCE"
    )
    target_objects = []
    for object_name, columns in spec["target_objects"].items():
        target_objects.append(
            {
                "name": object_name,
                "schema": "public",
                "table": object_name,
                "columns": [
                    {
                        "name": column["name"],
                        "type": column["type"],
                        "nullable": column["nullable"],
                        "primary_key": column["primary_key"],
                    }
                    for column in columns
                ],
                "primary_key": [col["name"] for col in columns if col["primary_key"]],
                "unique_keys": [],
                "foreign_keys": [],
                "check_constraints": [],
            }
        )
    target_normalized = normalize_discovered_schema(
        {"objects": target_objects}, connector_type="POSTGRESQL", direction="DESTINATION"
    )
    with psycopg.connect(database_url, autocommit=True) as db:
        source_connection = db.execute(
            """
            INSERT INTO connector_connections (
                tenant_id, project_id, name, connector_type, direction, config,
                secret_ref, created_by_membership_id
            )
            VALUES (%s, %s, 'p04-ui-crm-source', 'CSV', 'SOURCE', '{}'::jsonb, NULL, %s)
            RETURNING id
            """,
            (ALPHA_TENANT, ALPHA_PROJECT, ALPHA_MEMBERSHIP),
        ).fetchone()[0]
        target_connection = db.execute(
            """
            INSERT INTO connector_connections (
                tenant_id, project_id, name, connector_type, direction, config,
                secret_ref, created_by_membership_id
            )
            VALUES (%s, %s, 'p04-ui-crm-destination', 'POSTGRESQL', 'DESTINATION',
                    '{}'::jsonb, 'env:P04_SECRET_DEST', %s)
            RETURNING id
            """,
            (ALPHA_TENANT, ALPHA_PROJECT, ALPHA_MEMBERSHIP),
        ).fetchone()[0]
        for connection_id, normalized, source_identity in (
            (source_connection, source_normalized, {"connector_type": "CSV"}),
            (
                target_connection,
                target_normalized,
                {"connector_type": "POSTGRESQL", "database": "p04_ui_target"},
            ),
        ):
            db.execute(
                """
                INSERT INTO schema_snapshots (
                    tenant_id, project_id, connection_id, snapshot_id,
                    connector_type, direction, registry_version, schema_hash,
                    normalized_schema, source_identity, created_by_membership_id
                )
                VALUES (%s, %s, %s, NULL, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    ALPHA_TENANT,
                    ALPHA_PROJECT,
                    connection_id,
                    normalized["connector_type"],
                    normalized["direction"],
                    normalized["registry_version"],
                    normalized_schema_hash(normalized),
                    json.dumps(normalized),
                    json.dumps(source_identity),
                    ALPHA_MEMBERSHIP,
                ),
            )


def main() -> int:
    base_url = os.getenv("DATABASE_URL")
    if not base_url:
        print("DATABASE_URL is required", file=sys.stderr)
        return 2
    playwright_core = os.getenv("PLAYWRIGHT_CORE")
    if not playwright_core:
        print("PLAYWRIGHT_CORE is required (path to playwright-core package)", file=sys.stderr)
        return 2

    parsed = urlsplit(base_url)
    admin_url = urlunsplit((parsed.scheme, parsed.netloc, "/postgres", parsed.query, ""))
    database_name = f"p26_p04_ui_{uuid.uuid4().hex[:10]}"
    temp_url = urlunsplit((parsed.scheme, parsed.netloc, f"/{database_name}", parsed.query, ""))
    backend_port = free_port()
    frontend_port = free_port()
    api_url = f"http://127.0.0.1:{backend_port}"
    app_url = f"http://127.0.0.1:{frontend_port}"
    backend_process: subprocess.Popen | None = None
    frontend_process: subprocess.Popen | None = None
    log_lines: list[str] = []

    def log(line: str) -> None:
        print(line, flush=True)
        log_lines.append(line)

    try:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(f'CREATE DATABASE "{database_name}"')
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        for old in OUT_DIR.glob("*.png"):
            old.unlink()
        log(f"UI VALIDATION database={database_name} backend_port={backend_port} frontend_port={frontend_port}")

        backend_env = os.environ.copy()
        backend_env.update(
            {
                "APP_ENV": "development",
                "APP_MODE": "enterprise",
                "DEV_SYNTHETIC_IDENTITY_ENABLED": "true",
                "DATABASE_URL": temp_url,
                "CRM_ALLOWED_ORIGINS": f"{app_url},http://127.0.0.1:{frontend_port},http://localhost:{frontend_port}",
                "PYTHONUNBUFFERED": "1",
            }
        )
        backend_env.pop("LLM_API_KEY", None)
        migration = subprocess.run(
            [sys.executable, "-m", "app.db.migrate"],
            cwd=str(BACKEND), env=backend_env, capture_output=True, text=True, check=False,
        )
        log("MIGRATION " + migration.stdout.strip().replace("\n", " | "))
        if migration.returncode != 0:
            log("MIGRATION ERROR " + migration.stderr)
            return 1
        with psycopg.connect(temp_url, autocommit=True) as connection:
            connection.execute(FIXTURE.read_text(encoding="utf-8"))
        seed_schemas(temp_url)
        log("SEEDED combined CRM source and destination normalized schema snapshots")

        backend_log = Path(os.getenv("TEMP", ".")) / f"p26-p04-ui-backend-{uuid.uuid4().hex[:6]}.log"
        backend_handle = backend_log.open("w", encoding="utf-8")
        backend_process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(backend_port)],
            cwd=str(BACKEND), env=backend_env, stdout=backend_handle, stderr=subprocess.STDOUT,
        )
        wait_http(f"{api_url}/health", backend_process)
        log(f"BACKEND ready pid={backend_process.pid} url={api_url}")

        node_bin = shutil.which("node")
        if not node_bin:
            raise RuntimeError("node executable not found")
        vite_bin = FRONTEND / "node_modules" / "vite" / "bin" / "vite.js"
        if not vite_bin.exists():
            raise RuntimeError("frontend/node_modules is not installed")
        frontend_env = os.environ.copy()
        frontend_env["VITE_API_BASE_URL"] = api_url
        frontend_log = Path(os.getenv("TEMP", ".")) / f"p26-p04-ui-frontend-{uuid.uuid4().hex[:6]}.log"
        frontend_handle = frontend_log.open("w", encoding="utf-8")
        frontend_process = subprocess.Popen(
            [node_bin, str(vite_bin), "--host", "127.0.0.1", "--port", str(frontend_port)],
            cwd=str(FRONTEND), env=frontend_env, stdout=frontend_handle, stderr=subprocess.STDOUT,
        )
        wait_http(app_url, frontend_process)
        log(f"FRONTEND ready pid={frontend_process.pid} url={app_url}")

        ui_env = os.environ.copy()
        ui_env.update(
            {
                "APP_URL": app_url,
                "API_URL": api_url,
                "OUT_DIR": str(OUT_DIR),
                "UI_OUT": str(UI_OUT),
                "PLAYWRIGHT_CORE": playwright_core,
                "CHROME_PATH": os.getenv(
                    "CHROME_PATH", "C:/Program Files/Google/Chrome/Application/chrome.exe"
                ),
            }
        )
        ui_run = subprocess.run(
            [node_bin, str(UI_SCRIPT)],
            cwd=str(REPO_ROOT), env=ui_env, capture_output=True, text=True, check=False, timeout=300,
        )
        for line in (ui_run.stdout + ui_run.stderr).splitlines():
            log(line)
        if ui_run.returncode != 0:
            log(f"UI WALKTHROUGH FAILED exit={ui_run.returncode}")
            return ui_run.returncode
        data = json.loads(UI_OUT.read_text(encoding="utf-8"))
        log(
            "UI RESULT passed="
            + str(data.get("ui_walkthrough_passed"))
            + " steps="
            + str(len(data.get("steps", [])))
            + " screenshots="
            + str(len(list(OUT_DIR.glob("*.png"))))
        )
        return 0
    except Exception as exc:
        log(f"UI VALIDATION FAILED: {exc!r}")
        return 1
    finally:
        stop_process(frontend_process)
        stop_process(backend_process)
        if "backend_handle" in locals():
            backend_handle.close()
        if "frontend_handle" in locals():
            frontend_handle.close()
        try:
            with psycopg.connect(admin_url, autocommit=True) as admin:
                admin.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = %s AND pid <> pg_backend_pid()",
                    (database_name,),
                )
                admin.execute(f'DROP DATABASE IF EXISTS "{database_name}"')
            log(f"UI VALIDATION dropped database {database_name}")
        except Exception as cleanup_exc:
            log(f"cleanup warning: {cleanup_exc!r}")
        LOG_OUT.parent.mkdir(parents=True, exist_ok=True)
        LOG_OUT.write_text("\n".join(log_lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
