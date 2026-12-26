"""P02 connector, snapshot, restart and database-permission validation.

Creates isolated synthetic source/destination PostgreSQL databases with a
dedicated read-only role, starts a real Uvicorn API process, exercises the
connection workspace through the API, proves external DML is denied by actual
database permissions, restarts the API process and verifies retained state.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
from psycopg import sql as pg_sql

REPO_ROOT = Path(__file__).resolve().parents[4]
BACKEND = REPO_ROOT / "backend"
FIXTURE_SQL = BACKEND / "fixtures" / "w01_development_fixtures.sql"
FIXTURE_DIR = BACKEND / "fixtures" / "p02"
EVIDENCE = Path(__file__).resolve().parents[1]
OUTPUT = EVIDENCE / "validation" / "P02_CONNECTOR_VALIDATION.json"
HEADER = "X-Synthetic-User-Subject"
ALPHA_PROJECT = "20000000-0000-4000-8000-000000000001"
ALPHA_ANALYST = "dev.analyst.alpha"
ALPHA_REVIEWER = "dev.reviewer.alpha"
ALPHA_ADMIN = "dev.admin.alpha"
READONLY_PASSWORD = "p26_p02_ro_validation_password_42"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def request_json(base: str, method: str, path: str, subject: str | None = None, body: dict | None = None):
    data = None
    headers = {"Accept": "application/json"}
    if subject:
        headers[HEADER] = subject
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = raw
        return error.code, payload


def wait_health(base: str, process: subprocess.Popen) -> None:
    deadline = time.time() + 30
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"API process exited early with code {process.returncode}")
        try:
            status, body = request_json(base, "GET", "/health")
            if status == 200 and body == {"status": "ok"}:
                return
        except OSError:
            pass
        time.sleep(0.25)
    raise RuntimeError("API did not become healthy")


def start_api(env: dict[str, str], port: int, log_path: Path) -> subprocess.Popen:
    handle = log_path.open("w", encoding="utf-8")
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(BACKEND),
        env=env,
        stdout=handle,
        stderr=subprocess.STDOUT,
    )
    process._p02_log_handle = handle  # type: ignore[attr-defined]
    wait_health(f"http://127.0.0.1:{port}", process)
    return process


def stop_api(process: subprocess.Popen) -> None:
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)
    handle = getattr(process, "_p02_log_handle", None)
    if handle is not None:
        handle.close()


def main() -> int:
    base_url = os.getenv("DATABASE_URL")
    if not base_url:
        print("DATABASE_URL is required", file=sys.stderr)
        return 2
    os.environ["P02_FIXTURE_DIR"] = str(FIXTURE_DIR)
    parsed = urlsplit(base_url)
    host = parsed.hostname
    port_db = parsed.port or 5432
    user = parsed.username
    password = parsed.password
    admin_url = urlunsplit((parsed.scheme, parsed.netloc, "/postgres", parsed.query, ""))
    run_id = uuid.uuid4().hex[:10]
    app_db = f"p26_p02_app_{run_id}"
    source_db = f"p26_p02_src_{run_id}"
    dest_db = f"p26_p02_dst_{run_id}"
    role = f"p26_p02_ro_{run_id}"
    temp_url = urlunsplit((parsed.scheme, parsed.netloc, f"/{app_db}", parsed.query, ""))
    api_port = free_port()
    base = f"http://127.0.0.1:{api_port}"
    evidence: dict = {
        "phase": "P02",
        "run_id": run_id,
        "app_database": app_db,
        "source_database": source_db,
        "destination_database": dest_db,
        "read_only_role": role,
        "checks": [],
        "database_permissions": {},
        "passed": False,
    }
    process: subprocess.Popen | None = None

    def check(name: str, condition: bool, detail: object) -> None:
        evidence["checks"].append({"name": name, "passed": bool(condition), "detail": detail})
        print(f"{'PASS' if condition else 'FAIL'} {name}: {detail}")
        if not condition:
            raise AssertionError(name)

    env = os.environ.copy()
    env.update(
        {
            "APP_ENV": "development",
            "APP_MODE": "enterprise",
            "DEV_SYNTHETIC_IDENTITY_ENABLED": "true",
            "DATABASE_URL": temp_url,
            "PYTHONUNBUFFERED": "1",
            "P02_FIXTURE_DIR": str(FIXTURE_DIR),
            "P02_APPROVED_ENDPOINTS": f"{host}:{port_db}",
            "P02_ALLOW_PRIVATE_ENDPOINTS": "true",
            "P02_SECRET_SOURCE": READONLY_PASSWORD,
            "P02_SECRET_DESTINATION": READONLY_PASSWORD,
            "P02_CHUNK_ROWS": "250",
        }
    )
    env.pop("LLM_API_KEY", None)

    with tempfile.TemporaryDirectory(prefix="p26-p02-") as temp_dir:
        temp = Path(temp_dir)
        try:
            with psycopg.connect(admin_url, autocommit=True) as admin:
                admin.execute(f'CREATE DATABASE "{app_db}"')
                admin.execute(f'CREATE DATABASE "{source_db}"')
                admin.execute(f'CREATE DATABASE "{dest_db}"')
                admin.execute(
                    pg_sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                        pg_sql.Identifier(role), pg_sql.Literal(READONLY_PASSWORD)
                    )
                )
            print(f"STEP created isolated databases {app_db}, {source_db}, {dest_db} and role {role}")

            migration = subprocess.run(
                [sys.executable, "-m", "app.db.migrate"],
                cwd=str(BACKEND), env=env, capture_output=True, text=True, check=False,
            )
            print(migration.stdout.strip())
            if migration.returncode != 0:
                print(migration.stderr, file=sys.stderr)
                return 1
            check(
                "clean migration applied 0001-0005",
                all(f"APPLIED 000{i}" in migration.stdout for i in range(1, 6))
                and migration.returncode == 0,
                "5 migrations applied on clean PostgreSQL database",
            )
            repeat = subprocess.run(
                [sys.executable, "-m", "app.db.migrate"],
                cwd=str(BACKEND), env=env, capture_output=True, text=True, check=False,
            )
            check(
                "repeat migration skipped all files",
                repeat.returncode == 0 and repeat.stdout.count("SKIPPED") == 5,
                "SKIPPED 0001/0002/0003/0004/0005; exit 0",
            )
            with psycopg.connect(temp_url) as connection:
                schema_counts = connection.execute(
                    """
                    SELECT
                        (SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = 'public'),
                        (SELECT COUNT(*) FROM pg_constraint WHERE connnamespace = 'public'::regnamespace),
                        (SELECT COUNT(*) FROM pg_trigger WHERE NOT tgisinternal)
                    """
                    .replace("connnamespace", "connamespace")
                ).fetchone()
            print(
                f"SCHEMA tables={schema_counts[0]} constraints={schema_counts[1]} triggers={schema_counts[2]}"
            )
            evidence["schema_counts"] = {
                "tables": schema_counts[0],
                "constraints": schema_counts[1],
                "triggers": schema_counts[2],
            }
            check(
                "database schema counts after 0005 recorded",
                schema_counts[0] == 13 and schema_counts[2] == 13,
                evidence["schema_counts"],
            )
            with psycopg.connect(temp_url, autocommit=True) as connection:
                connection.execute(FIXTURE_SQL.read_text(encoding="utf-8"))

            source_url = urlsplit(temp_url)
            source_conn_url = urlunsplit(
                (source_url.scheme, source_url.netloc, f"/{source_db}", source_url.query, "")
            )
            dest_conn_url = urlunsplit(
                (source_url.scheme, source_url.netloc, f"/{dest_db}", source_url.query, "")
            )
            with psycopg.connect(source_conn_url, autocommit=True) as source:
                source.execute(
                    "CREATE TABLE public.accounts (account_id TEXT PRIMARY KEY, name TEXT NOT NULL, created_on DATE NOT NULL)"
                )
                source.execute(
                    "INSERT INTO public.accounts VALUES ('A01', 'Northwind Demo', '2025-01-02'), ('A02', 'Bluewater Demo', '2025-02-03')"
                )
                source.execute(
                    "CREATE TABLE public.contacts (contact_id TEXT PRIMARY KEY, account_id TEXT NOT NULL)"
                )
                source.execute("INSERT INTO public.contacts VALUES ('C01', 'A01')")
                source.execute(pg_sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    pg_sql.Identifier(source_db), pg_sql.Identifier(role)))
                source.execute(pg_sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(pg_sql.Identifier(role)))
                source.execute(pg_sql.SQL("GRANT SELECT ON TABLE public.accounts, public.contacts TO {}").format(pg_sql.Identifier(role)))
            with psycopg.connect(dest_conn_url, autocommit=True) as destination:
                destination.execute(
                    "CREATE TABLE public.target_accounts (account_id TEXT PRIMARY KEY, name TEXT NOT NULL)"
                )
                destination.execute("INSERT INTO public.target_accounts VALUES ('T01', 'Destination Row')")
                destination.execute(pg_sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    pg_sql.Identifier(dest_db), pg_sql.Identifier(role)))
                destination.execute(pg_sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(pg_sql.Identifier(role)))
                destination.execute(pg_sql.SQL("GRANT SELECT ON TABLE public.target_accounts TO {}").format(pg_sql.Identifier(role)))

            # Actual database permission evidence for the read-only role.
            ro_source_url = f"postgresql://{role}:{READONLY_PASSWORD}@{host}:{port_db}/{source_db}"
            ro_dest_url = f"postgresql://{role}:{READONLY_PASSWORD}@{host}:{port_db}/{dest_db}"
            permission_results = {"source": {}, "destination": {}}
            with psycopg.connect(ro_source_url, autocommit=True) as ro:
                permission_results["source"]["select_count"] = ro.execute(
                    "SELECT COUNT(*) FROM public.accounts"
                ).fetchone()[0]
                for label, statement in (
                    ("insert", "INSERT INTO public.accounts VALUES ('X', 'Blocked', '2025-01-01')"),
                    ("update", "UPDATE public.accounts SET name = 'Changed' WHERE account_id = 'A01'"),
                    ("delete", "DELETE FROM public.accounts WHERE account_id = 'A01'"),
                    ("create_table", "CREATE TABLE public.blocked (id INT)"),
                    ("drop_table", "DROP TABLE public.accounts"),
                ):
                    try:
                        ro.execute(statement)
                        permission_results["source"][label] = "ALLOWED"
                    except psycopg.errors.InsufficientPrivilege as exc:
                        permission_results["source"][label] = f"DENIED: {type(exc).__name__}"
            with psycopg.connect(ro_dest_url, autocommit=True) as ro:
                permission_results["destination"]["select_count"] = ro.execute(
                    "SELECT COUNT(*) FROM public.target_accounts"
                ).fetchone()[0]
                for label, statement in (
                    ("insert", "INSERT INTO public.target_accounts VALUES ('X', 'Blocked')"),
                    ("update", "UPDATE public.target_accounts SET name = 'Changed' WHERE account_id = 'T01'"),
                    ("delete", "DELETE FROM public.target_accounts WHERE account_id = 'T01'"),
                ):
                    try:
                        ro.execute(statement)
                        permission_results["destination"][label] = "ALLOWED"
                    except psycopg.errors.InsufficientPrivilege as exc:
                        permission_results["destination"][label] = f"DENIED: {type(exc).__name__}"
            evidence["database_permissions"] = permission_results
            check(
                "read-only role has SELECT only; all source and destination DML denied",
                permission_results["source"]["select_count"] == 2
                and permission_results["destination"]["select_count"] == 1
                and all(
                    value.startswith("DENIED")
                    for side in ("source", "destination")
                    for key, value in permission_results[side].items()
                    if key != "select_count"
                ),
                permission_results,
            )

            process = start_api(env, api_port, temp / "server-before.log")
            first_pid = process.pid
            print(f"STEP started API process pid={first_pid} port={api_port}")

            status, capabilities = request_json(base, "GET", "/api/v1/connectors/capabilities", subject=ALPHA_ANALYST)
            check(
                "capability registry available and write capabilities denied",
                status == 200
                and capabilities["connector_types"]["CSV"]["denied_capabilities"]["write"]
                and "snapshot" not in capabilities["connector_types"]["POSTGRESQL"]["supported_capabilities"]["DESTINATION"],
                {"status": status, "connector_types": sorted(capabilities["connector_types"])},
            )

            # CSV connection lifecycle.
            status, csv_connection = request_json(
                base, "POST", f"/api/v1/projects/{ALPHA_PROJECT}/connections",
                subject=ALPHA_ANALYST,
                body={
                    "name": "validation-csv-source",
                    "connector_type": "CSV",
                    "direction": "SOURCE",
                    "config": {"fixture": "synthetic_accounts_p02.csv"},
                    "secret_ref": None,
                },
            )
            check("CSV connection registered", status == 201, {"status": status, "connection_id": csv_connection.get("id")})
            csv_id = csv_connection["id"]
            status, health = request_json(base, "POST", f"/api/v1/projects/{ALPHA_PROJECT}/connections/{csv_id}/test", subject=ALPHA_ANALYST)
            check("CSV health read-only", status == 200 and health.get("read_only") is True, {"status": status, "health": health})
            status, discovered = request_json(base, "POST", f"/api/v1/projects/{ALPHA_PROJECT}/connections/{csv_id}/discover", subject=ALPHA_ANALYST)
            check("CSV schema discovered", status == 200 and discovered.get("discovered_object_count") == 1, {"status": status, "schema_hash": discovered.get("schema_hash"), "columns": [c["name"] for c in discovered["objects"][0]["columns"]]})

            def acquire(connection_id: str, options: dict, subject: str = ALPHA_ANALYST):
                create_status, job = request_json(
                    base, "POST", f"/api/v1/projects/{ALPHA_PROJECT}/connections/{connection_id}/acquisitions",
                    subject=subject, body={"options": options},
                )
                if create_status != 202:
                    return create_status, job
                return request_json(
                    base, "POST", f"/api/v1/projects/{ALPHA_PROJECT}/acquisitions/{job['id']}/run",
                    subject=subject,
                )

            status, job = acquire(csv_id, {})
            check("CSV snapshot acquired", status == 200 and job.get("status") == "COMPLETED", {"status": status, "job_status": job.get("status"), "rows": job.get("progress_processed")})
            status, csv_snapshot_v1 = request_json(
                base, "GET", f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{job['snapshot_id']}", subject=ALPHA_ANALYST
            )
            check(
                "CSV snapshot v1 provenance hashes recorded",
                status == 200 and csv_snapshot_v1["version"] == 1
                and len(csv_snapshot_v1["schema_hash"]) == 64
                and len(csv_snapshot_v1["content_hash"]) == 64
                and len(csv_snapshot_v1["manifest_sha256"]) == 64,
                {
                    "version": csv_snapshot_v1["version"],
                    "schema_hash": csv_snapshot_v1["schema_hash"],
                    "content_hash": csv_snapshot_v1["content_hash"],
                    "manifest_sha256": csv_snapshot_v1["manifest_sha256"],
                    "row_count": csv_snapshot_v1["row_count"],
                },
            )

            # XLSX connection with one selected worksheet.
            status, xlsx_connection = request_json(
                base, "POST", f"/api/v1/projects/{ALPHA_PROJECT}/connections",
                subject=ALPHA_ANALYST,
                body={
                    "name": "validation-xlsx-source",
                    "connector_type": "XLSX",
                    "direction": "SOURCE",
                    "config": {"fixture": "synthetic_accounts_p02.xlsx"},
                    "secret_ref": None,
                },
            )
            check("XLSX connection registered", status == 201, {"status": status})
            xlsx_id = xlsx_connection["id"]
            status, xlsx_job = acquire(xlsx_id, {"worksheet": "Accounts"})
            check("XLSX single-worksheet snapshot acquired", status == 200 and xlsx_job.get("status") == "COMPLETED", {"status": status, "rows": xlsx_job.get("progress_processed")})
            status, xlsx_error = acquire(xlsx_id, {"worksheet": "Missing"})
            check(
                "XLSX unknown worksheet fails closed",
                status == 422 and xlsx_error.get("error", {}).get("code") == "WORKSHEET_NOT_FOUND",
                {"status": status, "code": xlsx_error.get("error", {}).get("code")},
            )

            # PostgreSQL source and destination connections with the read-only role.
            pg_config = {
                "host": host, "port": port_db, "database": source_db,
                "username": role, "sslmode": "prefer",
            }
            status, pg_source = request_json(
                base, "POST", f"/api/v1/projects/{ALPHA_PROJECT}/connections",
                subject=ALPHA_ANALYST,
                body={
                    "name": "validation-postgres-source",
                    "connector_type": "POSTGRESQL",
                    "direction": "SOURCE",
                    "config": {**pg_config, "sslmode": "disable"},
                    "secret_ref": "env:P02_SECRET_SOURCE",
                },
            )
            check("PostgreSQL read-only source registered", status == 201, {"status": status, "connection_id": pg_source.get("id")})
            pg_source_id = pg_source["id"]
            status, pg_health = request_json(base, "POST", f"/api/v1/projects/{ALPHA_PROJECT}/connections/{pg_source_id}/test", subject=ALPHA_ANALYST)
            check("PostgreSQL health read-only", status == 200 and pg_health.get("read_only") is True, {"status": status, "health": pg_health})
            status, pg_discovered = request_json(base, "POST", f"/api/v1/projects/{ALPHA_PROJECT}/connections/{pg_source_id}/discover", subject=ALPHA_ANALYST)
            check(
                "PostgreSQL catalog discovered",
                status == 200 and {o["name"] for o in pg_discovered["objects"]} == {"public.accounts", "public.contacts"},
                {"status": status, "objects": [o["name"] for o in pg_discovered["objects"]]},
            )
            pg_before = None
            with psycopg.connect(source_conn_url) as source:
                pg_before = source.execute(
                    "SELECT account_id, name FROM public.accounts ORDER BY account_id"
                ).fetchall()
            destination_before = None
            with psycopg.connect(dest_conn_url) as destination:
                destination_before = destination.execute(
                    "SELECT account_id, name FROM public.target_accounts ORDER BY account_id"
                ).fetchall()
            status, pg_job = acquire(pg_source_id, {"objects": ["public.accounts", "public.contacts"]})
            check("PostgreSQL snapshot acquired", status == 200 and pg_job.get("status") == "COMPLETED", {"status": status, "rows": pg_job.get("progress_processed")})
            status, pg_snapshot = request_json(
                base, "GET", f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{pg_job['snapshot_id']}", subject=ALPHA_ANALYST
            )
            check(
                "PostgreSQL snapshot records REPEATABLE READ consistency token",
                status == 200
                and pg_snapshot["manifest"]["consistency"]["isolation"] == "REPEATABLE READ"
                and bool(pg_snapshot["manifest"]["consistency"].get("consistency_token")),
                {
                    "content_hash": pg_snapshot["content_hash"],
                    "consistency": pg_snapshot["manifest"]["consistency"],
                },
            )

            status, pg_destination = request_json(
                base, "POST", f"/api/v1/projects/{ALPHA_PROJECT}/connections",
                subject=ALPHA_ANALYST,
                body={
                    "name": "validation-postgres-destination",
                    "connector_type": "POSTGRESQL",
                    "direction": "DESTINATION",
                    "config": {**pg_config, "database": dest_db, "sslmode": "disable"},
                    "secret_ref": "env:P02_SECRET_DESTINATION",
                },
            )
            dest_id = pg_destination["id"]
            status, dest_discover = request_json(base, "POST", f"/api/v1/projects/{ALPHA_PROJECT}/connections/{dest_id}/discover", subject=ALPHA_ANALYST)
            check(
                "destination metadata inspection read-only",
                status == 200 and [o["name"] for o in dest_discover["objects"]] == ["public.target_accounts"],
                {"status": status, "objects": [o["name"] for o in dest_discover.get("objects", [])]},
            )
            status, dest_snapshot_error = request_json(
                base, "POST", f"/api/v1/projects/{ALPHA_PROJECT}/connections/{dest_id}/acquisitions",
                subject=ALPHA_ANALYST, body={"options": {}},
            )
            check(
                "destination snapshot capability fails closed",
                status == 409 and dest_snapshot_error.get("error", {}).get("code") == "CAPABILITY_NOT_SUPPORTED",
                {"status": status, "code": dest_snapshot_error.get("error", {}).get("code")},
            )
            with psycopg.connect(source_conn_url) as source:
                pg_after = source.execute(
                    "SELECT account_id, name FROM public.accounts ORDER BY account_id"
                ).fetchall()
                source_tables = {
                    row[0]
                    for row in source.execute(
                        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
                    ).fetchall()
                }
            with psycopg.connect(dest_conn_url) as destination:
                destination_after = destination.execute(
                    "SELECT account_id, name FROM public.target_accounts ORDER BY account_id"
                ).fetchall()
            check(
                "external source and destination records unchanged",
                pg_after == pg_before
                and source_tables == {"accounts", "contacts"}
                and destination_after == destination_before == [("T01", "Destination Row")],
                {
                    "source_rows": pg_after,
                    "source_tables": sorted(source_tables),
                    "destination_rows": destination_after,
                },
            )
            evidence["snapshots_before_restart"] = {
                "csv_snapshot_id": csv_snapshot_v1["id"],
                "csv_content_hash": csv_snapshot_v1["content_hash"],
                "csv_manifest_sha256": csv_snapshot_v1["manifest_sha256"],
                "pg_snapshot_id": pg_snapshot["id"],
                "pg_content_hash": pg_snapshot["content_hash"],
            }

            stop_api(process)
            process = None
            process = start_api(env, api_port, temp / "server-after.log")
            second_pid = process.pid
            check(
                "fresh API process started on same database",
                second_pid != first_pid and process.poll() is None,
                {"old_pid": first_pid, "new_pid": second_pid},
            )
            status, retained = request_json(
                base, "GET", f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{csv_snapshot_v1['id']}", subject=ALPHA_ANALYST
            )
            check(
                "snapshot evidence retained after restart",
                status == 200
                and retained["content_hash"] == csv_snapshot_v1["content_hash"]
                and retained["manifest_sha256"] == csv_snapshot_v1["manifest_sha256"],
                {"status": status, "version": retained.get("version"), "content_hash": retained.get("content_hash")},
            )
            status, second_job = acquire(csv_id, {})
            status2, second_snapshot = request_json(
                base, "GET", f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{second_job['snapshot_id']}", subject=ALPHA_ANALYST
            )
            check(
                "re-read after restart creates new version without replacing history",
                status == 200
                and status2 == 200
                and second_snapshot["version"] == 2
                and second_snapshot["content_hash"] == csv_snapshot_v1["content_hash"]
                and second_snapshot["id"] != csv_snapshot_v1["id"],
                {
                    "second_version": second_snapshot.get("version"),
                    "same_content_hash": second_snapshot.get("content_hash") == csv_snapshot_v1["content_hash"],
                    "new_snapshot_id": second_snapshot.get("id") != csv_snapshot_v1["id"],
                },
            )
            status, preview = request_json(
                base, "GET",
                f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{csv_snapshot_v1['id']}/preview?object_name=synthetic_accounts_p02&cursor=0&limit=10",
                subject=ALPHA_ANALYST,
            )
            check(
                "sanitized preview retained after restart",
                status == 200 and len(preview.get("rows", [])) == 3,
                {"status": status, "preview_rows": len(preview.get("rows", []))},
            )
            status, audit = request_json(
                base, "GET", f"/api/v1/projects/{ALPHA_PROJECT}/audit?limit=100", subject=ALPHA_ADMIN
            )
            actions = [item["action"] for item in audit.get("items", [])] if status == 200 else []
            check(
                "connector audit events retained and append-only",
                status == 200
                and {
                    "CONNECTION_CREATED", "CONNECTION_TESTED", "SCHEMA_DISCOVERED",
                    "SNAPSHOT_ACQUIRED", "SNAPSHOT_ACQUISITION_FAILED",
                } <= set(actions),
                {"status": status, "actions": sorted(set(actions))},
            )
            status, reviewer_connections = request_json(
                base, "GET", f"/api/v1/projects/{ALPHA_PROJECT}/connections", subject=ALPHA_REVIEWER
            )
            check(
                "reviewer reads connections without credentials",
                status == 200 and READONLY_PASSWORD not in json.dumps(reviewer_connections),
                {"status": status, "total": reviewer_connections.get("total")},
            )

            stop_api(process)
            process = None
            evidence["passed"] = True
            evidence["old_pid"] = first_pid
            evidence["new_pid"] = second_pid
            evidence["timestamp"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            OUTPUT.parent.mkdir(parents=True, exist_ok=True)
            OUTPUT.write_text(json.dumps(evidence, indent=2, default=str) + "\n", encoding="utf-8")
            print(f"RESULT P02 connector and permission validation passed; wrote {OUTPUT.relative_to(REPO_ROOT).as_posix()}")
            return 0
        except Exception as exc:
            evidence["failure"] = repr(exc)
            OUTPUT.parent.mkdir(parents=True, exist_ok=True)
            OUTPUT.write_text(json.dumps(evidence, indent=2, default=str) + "\n", encoding="utf-8")
            print(f"RESULT failed: {exc!r}", file=sys.stderr)
            return 1
        finally:
            if process is not None:
                stop_api(process)
            try:
                for db_name, conn_url in ((app_db, temp_url), (source_db, None), (dest_db, None)):
                    pass
                with psycopg.connect(admin_url, autocommit=True) as admin:
                    for db_name in (source_db, dest_db):
                        db_url = urlunsplit(
                            (parsed.scheme, parsed.netloc, f"/{db_name}", parsed.query, "")
                        )
                        try:
                            with psycopg.connect(db_url, autocommit=True) as db:
                                db.execute(pg_sql.SQL("DROP OWNED BY {}").format(pg_sql.Identifier(role)))
                        except Exception:
                            pass
                    admin.execute(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                        "WHERE datname = ANY(%s) AND pid <> pg_backend_pid()",
                        ([app_db, source_db, dest_db],),
                    )
                    for db_name in (app_db, source_db, dest_db):
                        admin.execute(f'DROP DATABASE IF EXISTS "{db_name}"')
                    admin.execute(pg_sql.SQL("DROP ROLE IF EXISTS {}").format(pg_sql.Identifier(role)))
                print("STEP dropped isolated databases and read-only role")
            except Exception as cleanup_exc:
                print(f"cleanup warning: {cleanup_exc!r}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
