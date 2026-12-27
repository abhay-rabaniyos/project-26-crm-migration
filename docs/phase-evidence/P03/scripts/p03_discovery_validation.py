"""Run P03 schema discovery, profiling, drift, masking and RF-P02-03 checks.

Uses isolated synthetic PostgreSQL databases and actual backend processes
(including a stop/start restart check). Never uses customer data.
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
EVIDENCE = Path(__file__).resolve().parents[1]
OUT_JSON = EVIDENCE / "validation" / "P03_DISCOVERY_VALIDATION.json"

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


def call(
    base: str,
    method: str,
    path: str,
    *,
    subject: str = ALPHA_ANALYST,
    payload: dict | None = None,
) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {HEADER: subject}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8")
        try:
            return error.code, json.loads(body)
        except json.JSONDecodeError:
            return error.code, {"raw": body}


def wait_health(base: str, process: subprocess.Popen, timeout: float = 45) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"API exited early with code {process.returncode}")
        try:
            with urllib.request.urlopen(base + "/health", timeout=2) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.3)
    raise RuntimeError("API did not become healthy")


def start_api(env: dict[str, str], port: int, log_path: Path) -> subprocess.Popen:
    log_file = open(log_path, "ab")
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(BACKEND),
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    wait_health(f"http://127.0.0.1:{port}", process)
    return process


def stop_api(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)


def main() -> int:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        print("DATABASE_URL is required", file=sys.stderr)
        return 2
    parsed = urlsplit(database_url)
    admin_url = urlunsplit((parsed.scheme, parsed.netloc, "/postgres", parsed.query, ""))
    run_id = uuid.uuid4().hex[:10]
    app_db = f"p26_p03_app_{run_id}"
    temp_url = urlunsplit((parsed.scheme, parsed.netloc, f"/{app_db}", parsed.query, ""))
    api_port = free_port()
    base = f"http://127.0.0.1:{api_port}"
    evidence: dict = {
        "phase": "P03",
        "run_id": run_id,
        "app_database": app_db,
        "checks": [],
        "passed": False,
    }
    process: subprocess.Popen | None = None

    def check(name: str, condition: bool, detail: object) -> None:
        evidence["checks"].append({"name": name, "passed": bool(condition), "detail": detail})
        print(f"{'PASS' if condition else 'FAIL'} {name}: {detail}")
        if not condition:
            raise AssertionError(name)

    with tempfile.TemporaryDirectory(prefix="p26-p03-") as temp_dir:
        temp = Path(temp_dir)
        fixtures = temp / "fixtures"
        fixtures.mkdir()
        for name in (
            "crm_source_accounts.csv",
            "crm_source_contacts.csv",
            "academic_source_students.csv",
            "academic_source_enrolments.csv",
        ):
            (fixtures / name).write_text(
                (BACKEND / "fixtures" / "p03" / name).read_text(encoding="utf-8"),
                encoding="utf-8",
            )
        large_rows = [f"A{i:02d},Sample Name {i},2025-01-{i:02d}" for i in range(1, 7)]
        (fixtures / "accounts_large.csv").write_text(
            "account_id,name,created_on\n" + "\n".join(large_rows) + "\n",
            encoding="utf-8",
        )
        env = os.environ.copy()
        env.update(
            {
                "APP_ENV": "development",
                "APP_MODE": "enterprise",
                "DEV_SYNTHETIC_IDENTITY_ENABLED": "true",
                "DATABASE_URL": temp_url,
                "PYTHONUNBUFFERED": "1",
                "P02_FIXTURE_DIR": str(fixtures),
                "P02_PREVIEW_ROWS": "2",
                "P02_MAX_PAGE_SIZE": "50",
                "P02_CHUNK_ROWS": "2",
            }
        )
        env.pop("LLM_API_KEY", None)
        try:
            with psycopg.connect(admin_url, autocommit=True) as admin:
                admin.execute(f'CREATE DATABASE "{app_db}"')
            log_path = temp / "api.log"
            migration = subprocess.run(
                [sys.executable, "-m", "app.db.migrate"],
                cwd=str(BACKEND), env=env, capture_output=True, text=True, check=False,
            )
            if migration.returncode != 0:
                print(migration.stdout, migration.stderr, file=sys.stderr)
                return 1
            check(
                "clean migration applied 0001-0006",
                all(f"APPLIED 000{i}" in migration.stdout for i in range(1, 7)),
                "6 migrations applied on clean PostgreSQL database",
            )
            repeat = subprocess.run(
                [sys.executable, "-m", "app.db.migrate"],
                cwd=str(BACKEND), env=env, capture_output=True, text=True, check=False,
            )
            check(
                "repeat migration skipped all files",
                repeat.returncode == 0 and repeat.stdout.count("SKIPPED") == 6,
                "SKIPPED 0001-0006; exit 0",
            )
            with psycopg.connect(temp_url) as connection:
                schema_counts = connection.execute(
                    "SELECT "
                    "(SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = 'public'), "
                    "(SELECT COUNT(*) FROM pg_constraint WHERE connamespace = 'public'::regnamespace), "
                    "(SELECT COUNT(*) FROM pg_trigger WHERE NOT tgisinternal)"
                ).fetchone()
            evidence["schema_counts"] = {
                "tables": schema_counts[0],
                "constraints": schema_counts[1],
                "triggers": schema_counts[2],
            }
            check(
                "schema after 0006 recorded (19 tables)",
                schema_counts[0] == 19 and schema_counts[2] >= 20,
                evidence["schema_counts"],
            )
            with psycopg.connect(temp_url, autocommit=True) as connection:
                connection.execute(FIXTURE_SQL.read_text(encoding="utf-8"))

            process = start_api(env, api_port, log_path)

            status, connection = call(
                base, "POST", f"/api/v1/projects/{ALPHA_PROJECT}/connections",
                payload={
                    "name": "p03-large-source",
                    "connector_type": "CSV",
                    "direction": "SOURCE",
                    "config": {"fixture": "accounts_large.csv"},
                    "secret_ref": None,
                },
            )
            check("connection registered as ANALYST", status == 201, status)
            connection_id = connection["id"]

            status, job = call(
                base, "POST",
                f"/api/v1/projects/{ALPHA_PROJECT}/connections/{connection_id}/acquisitions",
                payload={"options": {}},
            )
            check("acquisition job created", status == 202, status)
            status, run = call(
                base, "POST", f"/api/v1/projects/{ALPHA_PROJECT}/acquisitions/{job['id']}/run"
            )
            check(
                "snapshot v1 completed with 6 rows",
                status == 200 and run["status"] == "COMPLETED",
                run.get("status"),
            )
            snapshot_v1 = run["snapshot_id"]

            status, detail = call(
                base, "GET", f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_v1}"
            )
            obj = detail["manifest"]["objects"][0]
            check(
                "manifest keeps bounded preview of 2 and row_count 6",
                len(obj["preview"]) == 2 and obj["row_count"] == 6,
                {"preview_rows": len(obj["preview"]), "row_count": obj["row_count"]},
            )

            status, preview = call(
                base, "GET",
                f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_v1}/masked-preview",
                subject=ALPHA_REVIEWER,
            )
            check(
                "complete snapshot rows accessible beyond preview with default masking",
                status == 200
                and preview["total_rows"] == 6
                and [row["account_id"] for row in preview["rows"]]
                == ["A01", "A02", "A03", "A04", "A05", "A06"]
                and preview["masking_applied"] is True
                and preview["rows"][0]["name"] == "[MASKED]"
                and "Sample Name" not in json.dumps(preview),
                {
                    "total_rows": preview.get("total_rows"),
                    "masked_columns": preview.get("masked_columns"),
                },
            )

            status, schema = call(
                base, "POST",
                f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_v1}/schema-snapshot",
            )
            check(
                "snapshot schema normalized and linked to snapshot",
                status == 201
                and schema["snapshot_id"] == snapshot_v1
                and schema["normalized_schema"]["objects"][0]["constraint_status"] == "UNKNOWN",
                {"schema_id": schema["id"], "schema_hash": schema["schema_hash"]},
            )
            schema_v1 = schema

            status, profile_v1 = call(
                base, "POST",
                f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_v1}/profiles",
                payload={},
            )
            check(
                "exact profile covers complete dataset",
                status == 201
                and profile_v1["profile_mode"] == "EXACT"
                and profile_v1["evaluated_rows"] == 6
                and profile_v1["result"]["exact_counts"] is True,
                {
                    "mode": profile_v1.get("profile_mode"),
                    "evaluated_rows": profile_v1.get("evaluated_rows"),
                    "result_hash": profile_v1.get("result_hash"),
                },
            )
            status, replay = call(
                base, "POST",
                f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_v1}/profiles",
                payload={},
            )
            check(
                "profile replay returns identical deterministic result",
                status == 201
                and replay["result_hash"] == profile_v1["result_hash"]
                and replay["id"] == profile_v1["id"],
                replay.get("result_hash"),
            )
            status, sampled = call(
                base, "POST",
                f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_v1}/profiles",
                payload={"options": {"sample_rows": 2}},
            )
            check(
                "sampled profile labelled and not exhaustive",
                status == 201
                and sampled["profile_mode"] == "SAMPLED"
                and sampled["result"]["exhaustive"] is False
                and sampled["result"]["exact_counts"] is False
                and "not exhaustive" in (sampled["result"]["warning"] or "").lower(),
                {"mode": sampled.get("profile_mode"), "warning": sampled["result"].get("warning")},
            )

            # Change the original source and acquire v2.
            (fixtures / "accounts_large.csv").write_text(
                "account_id,full_name,email\n"
                "B01,Changed Name One,one@example.test\n"
                "B02,Changed Name Two,two@example.test\n"
                "B03,Changed Name Three,three@example.test\n",
                encoding="utf-8",
            )
            status, job2 = call(
                base, "POST",
                f"/api/v1/projects/{ALPHA_PROJECT}/connections/{connection_id}/acquisitions",
                payload={"options": {}},
            )
            status, run2 = call(
                base, "POST", f"/api/v1/projects/{ALPHA_PROJECT}/acquisitions/{job2['id']}/run"
            )
            snapshot_v2 = run2["snapshot_id"]
            status, detail_v1 = call(
                base, "GET", f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_v1}"
            )
            status, detail_v2 = call(
                base, "GET", f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_v2}"
            )
            check(
                "source change creates new version while earlier snapshot stays unchanged",
                detail_v1["version"] == 1
                and detail_v1["row_count"] == 6
                and detail_v1["content_hash"] == detail["content_hash"]
                and detail_v2["version"] == 2
                and detail_v2["row_count"] == 3
                and detail_v2["content_hash"] != detail_v1["content_hash"],
                {
                    "v1_content_hash": detail_v1["content_hash"],
                    "v2_content_hash": detail_v2["content_hash"],
                },
            )

            status, schema_v2 = call(
                base, "POST",
                f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_v2}/schema-snapshot",
            )
            status, diff = call(
                base, "POST", f"/api/v1/projects/{ALPHA_PROJECT}/schema-diffs",
                payload={
                    "base_schema_snapshot_id": schema_v1["id"],
                    "target_schema_snapshot_id": schema_v2["id"],
                },
            )
            marker_pairs = {(m["artifact_type"], m["artifact_id"]) for m in diff["stale_markers"]}
            check(
                "material drift changes schema hash and marks dependent artifacts stale",
                status == 201
                and diff["material_drift"] is True
                and diff["base_schema_hash"] != diff["target_schema_hash"]
                and ("SCHEMA_SNAPSHOT", schema_v1["id"]) in marker_pairs
                and ("PROFILE_RESULT", profile_v1["id"]) in marker_pairs,
                {
                    "drift_categories": diff["diff"]["drift_categories"],
                    "stale_markers": len(diff["stale_markers"]),
                },
            )

            status, denied = call(
                base, "GET",
                f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_v1}/masked-preview?unmask=true",
                subject=ALPHA_REVIEWER,
            )
            check(
                "reviewer unmask denied with recorded permission error",
                status == 403 and denied["error"]["code"] == "MASKED_VALUE_ACCESS_DENIED",
                denied.get("error"),
            )
            status, unmasked = call(
                base, "GET",
                f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_v1}/masked-preview?unmask=true",
                subject=ALPHA_ANALYST,
            )
            check(
                "analyst explicit unmask allowed on active project",
                status == 200 and unmasked["masking_applied"] is False,
                {"masking_applied": unmasked.get("masking_applied")},
            )
            status, audit = call(
                base, "GET",
                f"/api/v1/projects/{ALPHA_PROJECT}/audit?limit=100",
                subject=ALPHA_ADMIN,
            )
            audit_text = json.dumps(audit)
            audit_items = audit.get("items") or []
            audit_ok = (
                status == 200
                and any(i["action"] == "MASKED_PREVIEW_ACCESS_DENIED" for i in audit_items)
                and any(i["action"] == "MASKED_PREVIEW_UNMASKED_ACCESSED" for i in audit_items)
                and "Sample Name" not in audit_text
                and "alpha@example.test" not in audit_text
            )
            check(
                "audit records masking decisions without raw sensitive values",
                audit_ok,
                {
                    "status": status,
                    "events": len(audit_items),
                    "denied_present": any(i["action"] == "MASKED_PREVIEW_ACCESS_DENIED" for i in audit_items),
                    "unmasked_present": any(i["action"] == "MASKED_PREVIEW_UNMASKED_ACCESSED" for i in audit_items),
                    "raw_name_present": "Sample Name" in audit_text,
                    "raw_email_present": "alpha@example.test" in audit_text,
                    "error": audit.get("error"),
                },
            )

            status, beta_preview = call(
                base, "GET",
                f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_v1}/masked-preview",
                subject=BETA_ANALYST,
            )
            check(
                "tenant isolation denies cross-tenant snapshot access",
                status in (403, 404),
                status,
            )

            # Restart the actual backend process and verify retained dataset and evidence.
            stop_api(process)
            process = start_api(env, api_port, temp / "api_restart.log")
            status, detail_restart = call(
                base, "GET", f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_v1}"
            )
            status, preview_restart = call(
                base, "GET",
                f"/api/v1/projects/{ALPHA_PROJECT}/snapshots/{snapshot_v1}/masked-preview?cursor=2&limit=10",
                subject=ALPHA_ANALYST,
            )
            status, profiles_restart = call(
                base,
                "GET",
                f"/api/v1/projects/{ALPHA_PROJECT}/profiles?snapshot_id={snapshot_v1}",
                subject=ALPHA_REVIEWER,
            )
            with psycopg.connect(temp_url) as connection:
                retained = connection.execute(
                    "SELECT count(*) FROM snapshot_rows WHERE snapshot_id = %s",
                    (snapshot_v1,),
                ).fetchone()[0]
                staging = connection.execute(
                    "SELECT count(*) FROM snapshot_row_staging"
                ).fetchone()[0]
            check(
                "restart retains complete snapshot dataset, preview beyond limit and profile evidence",
                status == 200
                and detail_restart["content_hash"] == detail_v1["content_hash"]
                and [row["account_id"] for row in preview_restart["rows"]]
                == ["A03", "A04", "A05", "A06"]
                and retained == 6
                and staging == 0
                and profiles_restart["total"] >= 2,
                {
                    "retained_rows": retained,
                    "staging_rows": staging,
                    "preview_after_restart": [
                        row["account_id"] for row in preview_restart["rows"]
                    ],
                    "profiles": profiles_restart.get("total"),
                },
            )
            evidence["passed"] = True
            return 0
        except Exception as exc:
            evidence["error"] = str(exc)
            print(f"VALIDATION ERROR: {exc}", file=sys.stderr)
            return 1
        finally:
            stop_api(process)
            OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
            OUT_JSON.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
            try:
                with psycopg.connect(admin_url, autocommit=True) as admin:
                    admin.execute(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                        "WHERE datname = %s AND pid <> pg_backend_pid()",
                        (app_db,),
                    )
                    admin.execute(f'DROP DATABASE IF EXISTS "{app_db}"')
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
