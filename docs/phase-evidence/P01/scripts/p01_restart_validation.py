"""P01 actual API process restart validation against real PostgreSQL.

Creates an isolated database, applies all migrations, seeds synthetic fixtures,
starts a real Uvicorn process, creates project evidence, stops the process,
starts a new Uvicorn process on the same database and verifies retained state.
"""

from __future__ import annotations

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

REPO_ROOT = Path(__file__).resolve().parents[4]
BACKEND = REPO_ROOT / "backend"
FIXTURE = BACKEND / "fixtures" / "w01_development_fixtures.sql"
EVIDENCE = Path(__file__).resolve().parents[1]
OUTPUT = EVIDENCE / "validation" / "P01_RESTART_VALIDATION.json"
HEADER = "X-Synthetic-User-Subject"
ALPHA_PROJECT = "20000000-0000-4000-8000-000000000001"
BETA_PROJECT = "20000000-0000-4000-8000-000000000003"
ALPHA_ANALYST = "dev.analyst.alpha"
ALPHA_REVIEWER = "dev.reviewer.alpha"
ALPHA_ADMIN = "dev.admin.alpha"
BETA_ANALYST = "dev.analyst.beta"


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
        with urllib.request.urlopen(request, timeout=30) as response:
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
    log_handle = log_path.open("w", encoding="utf-8")
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(BACKEND),
        env=env,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
    )
    process._p01_log_handle = log_handle  # type: ignore[attr-defined]
    wait_health(f"http://127.0.0.1:{port}", process)
    return process


def stop_api(process: subprocess.Popen) -> None:
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)
    handle = getattr(process, "_p01_log_handle", None)
    if handle is not None:
        handle.close()


def main() -> int:
    base_url = os.getenv("DATABASE_URL")
    if not base_url:
        print("DATABASE_URL is required", file=sys.stderr)
        return 2

    parsed = urlsplit(base_url)
    admin_url = urlunsplit((parsed.scheme, parsed.netloc, "/postgres", parsed.query, ""))
    database_name = f"p26_p01_restart_{uuid.uuid4().hex[:10]}"
    temp_url = urlunsplit((parsed.scheme, parsed.netloc, f"/{database_name}", parsed.query, ""))
    port = free_port()
    base = f"http://127.0.0.1:{port}"

    env = os.environ.copy()
    env.update(
        {
            "APP_ENV": "development",
            "APP_MODE": "enterprise",
            "DEV_SYNTHETIC_IDENTITY_ENABLED": "true",
            "DATABASE_URL": temp_url,
            "PYTHONUNBUFFERED": "1",
        }
    )
    env.pop("LLM_API_KEY", None)

    checks: dict[str, object] = {
        "phase": "P01",
        "database": database_name,
        "port": port,
        "checks": [],
        "passed": False,
    }
    process: subprocess.Popen | None = None

    def check(name: str, condition: bool, detail: object) -> None:
        checks["checks"].append({"name": name, "passed": bool(condition), "detail": detail})
        print(f"{'PASS' if condition else 'FAIL'} {name}: {detail}")
        if not condition:
            raise AssertionError(name)

    with tempfile.TemporaryDirectory(prefix="p26-restart-") as temp_dir:
        temp = Path(temp_dir)
        try:
            with psycopg.connect(admin_url, autocommit=True) as admin:
                admin.execute(f'CREATE DATABASE "{database_name}"')
            print(f"STEP created isolated PostgreSQL database {database_name}")

            migration = subprocess.run(
                [sys.executable, "-m", "app.db.migrate"],
                cwd=str(BACKEND),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            print(migration.stdout.strip())
            if migration.returncode != 0:
                print(migration.stderr, file=sys.stderr)
                return 1
            check(
                "clean migration applied 0001-0004",
                "APPLIED 0001" in migration.stdout
                and "APPLIED 0002" in migration.stdout
                and "APPLIED 0003" in migration.stdout
                and "APPLIED 0004" in migration.stdout
                and migration.returncode == 0,
                "4 migrations applied on clean PostgreSQL database",
            )
            repeat = subprocess.run(
                [sys.executable, "-m", "app.db.migrate"],
                cwd=str(BACKEND),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            print(repeat.stdout.strip())
            check(
                "repeat migration skipped all files",
                repeat.returncode == 0 and repeat.stdout.count("SKIPPED") == 4,
                "SKIPPED 0001/0002/0003/0004; exit 0",
            )
            with psycopg.connect(temp_url) as connection:
                schema_counts = connection.execute(
                    """
                    SELECT
                        (SELECT COUNT(*) FROM information_schema.tables
                         WHERE table_schema = 'public') AS tables,
                        (SELECT COUNT(*) FROM pg_constraint
                         WHERE connamespace = 'public'::regnamespace) AS constraints,
                        (SELECT COUNT(*) FROM pg_trigger
                         WHERE NOT tgisinternal) AS triggers
                    """
                ).fetchone()
            print(
                f"SCHEMA tables={schema_counts[0]} constraints={schema_counts[1]} "
                f"triggers={schema_counts[2]}"
            )
            check(
                "database schema counts after 0004",
                tuple(schema_counts) == (10, 77, 8),
                {
                    "tables": schema_counts[0],
                    "constraints": schema_counts[1],
                    "triggers": schema_counts[2],
                },
            )

            with psycopg.connect(temp_url, autocommit=True) as connection:
                connection.execute(FIXTURE.read_text(encoding="utf-8"))

            process = start_api(env, port, temp / "server-before.log")
            first_pid = process.pid
            print(f"STEP started API process pid={first_pid} port={port}")

            status, scenarios = request_json(base, "GET", "/api/v1/scenarios", subject=ALPHA_ANALYST)
            check("first API process healthy and scoped scenarios available", status == 200 and len(scenarios) == 3, {"status": status, "scenario_count": len(scenarios) if isinstance(scenarios, list) else None})
            request = scenarios[0]["request"]

            status, analysis = request_json(
                base,
                "POST",
                f"/api/v1/projects/{ALPHA_PROJECT}/analyses",
                subject=ALPHA_ANALYST,
                body=request,
            )
            check("analysis created before restart", status == 201, {"status": status, "workflow_id": analysis.get("workflow_id") if isinstance(analysis, dict) else None})
            workflow_id = analysis["workflow_id"]
            original_result = analysis

            status, draft = request_json(
                base,
                "POST",
                f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts",
                subject=ALPHA_ANALYST,
                body={"workflow_id": workflow_id},
            )
            check("mapping draft created before restart", status == 201 and draft.get("status") == "DRAFT", {"status": status, "draft_id": draft.get("id"), "artifact_sha256": draft.get("artifact_sha256")})
            draft_id = draft["id"]
            artifact_sha256 = draft["artifact_sha256"]

            status, submitted = request_json(
                base,
                "POST",
                f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft_id}/submit",
                subject=ALPHA_ANALYST,
            )
            check("draft submitted for review before restart", status == 200 and submitted.get("status") == "IN_REVIEW", {"status": status, "draft_status": submitted.get("status")})

            status, approval = request_json(
                base,
                "POST",
                f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft_id}/approvals",
                subject=ALPHA_REVIEWER,
                body={
                    "decision": "APPROVED",
                    "reason": "Approved for restart persistence validation",
                    "artifact_sha256": artifact_sha256,
                },
            )
            check("independent approval created before restart", status == 201 and approval.get("decision") == "APPROVED", {"status": status, "approval_id": approval.get("id")})
            approval_id = approval["id"]

            status, archived = request_json(
                base,
                "POST",
                f"/api/v1/projects/{ALPHA_PROJECT}/archive",
                subject=ALPHA_ADMIN,
                body={"reason": "Restart persistence check"},
            )
            check("project archived before restart", status == 200 and archived.get("status") == "ARCHIVED" and archived.get("version") == 2, {"status": status, "project_status": archived.get("status"), "version": archived.get("version")})

            status, audit_before = request_json(base, "GET", f"/api/v1/projects/{ALPHA_PROJECT}/audit", subject=ALPHA_ADMIN)
            actions_before = [item["action"] for item in audit_before["items"]] if status == 200 else []
            check("audit recorded before restart", status == 200 and {"ADVISORY_ANALYSIS_RECORDED", "MAPPING_DRAFT_CREATED", "MAPPING_DRAFT_SUBMITTED", "MAPPING_APPROVED", "PROJECT_ARCHIVED"} <= set(actions_before), {"status": status, "actions": actions_before})

            stop_api(process)
            process = None
            port_closed = False
            deadline = time.time() + 10
            while time.time() < deadline:
                try:
                    request_json(base, "GET", "/health")
                except OSError:
                    port_closed = True
                    break
                time.sleep(0.2)
            check("first API process stopped", port_closed, {"old_pid": first_pid, "port_closed": port_closed})

            process = start_api(env, port, temp / "server-after.log")
            second_pid = process.pid
            print(f"STEP started fresh API process pid={second_pid} port={port}")
            check("fresh API process started on same database", second_pid != first_pid and process.poll() is None, {"old_pid": first_pid, "new_pid": second_pid})

            status, project = request_json(base, "GET", f"/api/v1/projects/{ALPHA_PROJECT}", subject=ALPHA_ANALYST)
            check("project lifecycle state retained after restart", status == 200 and project.get("status") == "ARCHIVED" and project.get("version") == 2 and project.get("archive_reason") == "Restart persistence check", {"status": status, "project_status": project.get("status"), "version": project.get("version"), "archive_reason": project.get("archive_reason")})

            status, fetched_result = request_json(base, "GET", f"/api/v1/projects/{ALPHA_PROJECT}/analyses/{workflow_id}", subject=ALPHA_ANALYST)
            check("workflow evidence retained after restart", status == 200 and fetched_result == original_result, {"status": status, "workflow_id": workflow_id, "same_result": fetched_result == original_result})

            status, fetched_draft = request_json(base, "GET", f"/api/v1/projects/{ALPHA_PROJECT}/mapping-drafts/{draft_id}", subject=ALPHA_REVIEWER)
            check("approved draft retained after restart", status == 200 and fetched_draft.get("status") == "APPROVED" and fetched_draft.get("artifact_sha256") == artifact_sha256, {"status": status, "draft_status": fetched_draft.get("status"), "artifact_sha256": fetched_draft.get("artifact_sha256")})

            status, summary = request_json(base, "GET", f"/api/v1/projects/{ALPHA_PROJECT}/summary", subject=ALPHA_ADMIN)
            check("scoped summary retained after restart", status == 200 and summary.get("status") == "ARCHIVED" and summary.get("workflow_run_count") == 1 and summary.get("mapping_draft_count") == 1 and summary.get("approved_draft_count") == 1 and summary.get("pending_draft_count") == 0 and summary.get("audit_event_count", 0) == audit_before.get("total", 0), summary)

            status, audit_after = request_json(base, "GET", f"/api/v1/projects/{ALPHA_PROJECT}/audit", subject=ALPHA_ADMIN)
            actions_after = [item["action"] for item in audit_after["items"]] if status == 200 else []
            check("audit retained after restart", status == 200 and actions_after == actions_before and audit_after.get("total") == audit_before.get("total"), {"status": status, "total": audit_after.get("total"), "actions": actions_after})

            status, denied_work = request_json(
                base,
                "POST",
                f"/api/v1/projects/{ALPHA_PROJECT}/analyses",
                subject=ALPHA_ANALYST,
                body=request,
            )
            check("archived new-work denial retained after restart", status == 409 and denied_work.get("error", {}).get("code") == "PROJECT_ARCHIVED", {"status": status, "code": denied_work.get("error", {}).get("code")})

            status, cross_tenant = request_json(base, "GET", f"/api/v1/projects/{ALPHA_PROJECT}", subject=BETA_ANALYST)
            check("cross-tenant direct ID remains hidden after restart", status == 404 and "Alpha CRM Migration" not in json.dumps(cross_tenant), {"status": status})

            status, legacy_audit = request_json(base, "GET", "/api/audit", subject=ALPHA_ANALYST)
            check("legacy global audit remains disabled in enterprise mode", status == 403 and legacy_audit.get("error", {}).get("code") == "LEGACY_SYNTHETIC_DEMO_DISABLED", {"status": status, "code": legacy_audit.get("error", {}).get("code")})

            with psycopg.connect(temp_url) as connection:
                approval_row = connection.execute(
                    "SELECT decision, artifact_sha256 FROM approvals WHERE id = %s",
                    (approval_id,),
                ).fetchone()
                draft_row = connection.execute(
                    "SELECT status, artifact_sha256 FROM mapping_drafts WHERE id = %s",
                    (draft_id,),
                ).fetchone()
            check("database approval and draft binding retained after restart", approval_row == ("APPROVED", artifact_sha256) and draft_row == ("APPROVED", artifact_sha256), {"approval": approval_row, "draft": draft_row})

            stop_api(process)
            process = None
            checks["passed"] = True
            checks["old_pid"] = first_pid
            checks["new_pid"] = second_pid
            OUTPUT.parent.mkdir(parents=True, exist_ok=True)
            OUTPUT.write_text(json.dumps(checks, indent=2) + "\n", encoding="utf-8")
            print(f"RESULT actual API restart validation passed; wrote {OUTPUT.relative_to(REPO_ROOT).as_posix()}")
            return 0
        except Exception as exc:
            checks["failure"] = repr(exc)
            OUTPUT.parent.mkdir(parents=True, exist_ok=True)
            OUTPUT.write_text(json.dumps(checks, indent=2) + "\n", encoding="utf-8")
            print(f"RESULT failed: {exc!r}", file=sys.stderr)
            return 1
        finally:
            if process is not None:
                stop_api(process)
            try:
                with psycopg.connect(admin_url, autocommit=True) as admin:
                    admin.execute(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                        "WHERE datname = %s AND pid <> pg_backend_pid()",
                        (database_name,),
                    )
                    admin.execute(f'DROP DATABASE IF EXISTS "{database_name}"')
                print(f"STEP dropped isolated database {database_name}")
            except Exception as cleanup_exc:
                print(f"cleanup warning: {cleanup_exc!r}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
