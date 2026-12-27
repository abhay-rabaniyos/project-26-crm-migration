"""Run P04 deterministic mapping validation on isolated synthetic PostgreSQL databases.

Uses actual backend processes (including a stop/start restart), real PostgreSQL
source and destination metadata discovery, and the provisional golden labels.
Never uses customer data or external writes.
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
from psycopg import sql as pg_sql

REPO_ROOT = Path(__file__).resolve().parents[4]
BACKEND = REPO_ROOT / "backend"
FIXTURE_SQL = BACKEND / "fixtures" / "w01_development_fixtures.sql"
P03_FIXTURES = BACKEND / "fixtures" / "p03"
GOLDEN_PATH = BACKEND / "fixtures" / "p04" / "golden_labels.json"
EVIDENCE = Path(__file__).resolve().parents[1]
OUT_JSON = EVIDENCE / "validation" / "P04_MAPPING_VALIDATION.json"

HEADER = "X-Synthetic-User-Subject"
ALPHA_PROJECT = "20000000-0000-4000-8000-000000000001"
ALPHA_ANALYST = "dev.analyst.alpha"
ALPHA_REVIEWER = "dev.reviewer.alpha"
BETA_ANALYST = "dev.analyst.beta"
READONLY_PASSWORD = "p26_p04_ro_password_43210"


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
    host = parsed.hostname
    port = parsed.port or 5432
    admin_user = parsed.username
    admin_password = parsed.password
    admin_url = urlunsplit((parsed.scheme, parsed.netloc, "/postgres", parsed.query, ""))
    run_id = uuid.uuid4().hex[:10]
    app_db = f"p26_p04_app_{run_id}"
    temp_url = urlunsplit((parsed.scheme, parsed.netloc, f"/{app_db}", parsed.query, ""))
    api_port = free_port()
    base = f"http://127.0.0.1:{api_port}"
    role_name = f"p26_p04_ro_{run_id}"
    env_name = "P04_SECRET_DEST"
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    evidence: dict = {
        "phase": "P04",
        "run_id": run_id,
        "app_database": app_db,
        "golden_status": golden["status"],
        "checks": [],
        "passed": False,
    }
    process: subprocess.Popen | None = None
    created_dbs: list[str] = []

    def check(name: str, condition: bool, detail: object) -> None:
        evidence["checks"].append({"name": name, "passed": bool(condition), "detail": detail})
        print(f"{'PASS' if condition else 'FAIL'} {name}: {detail}", flush=True)
        if not condition:
            raise AssertionError(name)

    def setup_domain(domain: str, api_port_env: dict[str, str]) -> dict:
        spec = golden["domains"][domain]
        suffix = uuid.uuid4().hex[:6]
        source_name = f"p26_p04_src_{domain}_{suffix}"
        target_name = f"p26_p04_dst_{domain}_{suffix}"
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(f'CREATE DATABASE "{source_name}"')
            admin.execute(f'CREATE DATABASE "{target_name}"')
        created_dbs.extend([source_name, target_name])
        source_url = urlunsplit((parsed.scheme, parsed.netloc, f"/{source_name}", parsed.query, ""))
        target_url = urlunsplit((parsed.scheme, parsed.netloc, f"/{target_name}", parsed.query, ""))
        with psycopg.connect(source_url, autocommit=True) as db:
            for object_name, fixture in spec["source_fixtures"].items():
                header = (P03_FIXTURES / fixture).read_text(encoding="utf-8").splitlines()[0]
                columns = ", ".join(f'"{name.strip()}" TEXT' for name in header.split(","))
                db.execute(f'CREATE TABLE public."{object_name}" ({columns})')
            db.execute(f'GRANT CONNECT ON DATABASE "{source_name}" TO "{role_name}"')
            db.execute(f'GRANT USAGE ON SCHEMA public TO "{role_name}"')
            db.execute(f'GRANT SELECT ON ALL TABLES IN SCHEMA public TO "{role_name}"')
        with psycopg.connect(target_url, autocommit=True) as db:
            for object_name, columns in spec["target_objects"].items():
                definitions = []
                for column in columns:
                    sql_type = "TEXT" if column["type"] == "text" else column["type"].upper()
                    nullable = "" if column["nullable"] else " NOT NULL"
                    pk = " PRIMARY KEY" if column["primary_key"] else ""
                    definitions.append(f'"{column["name"]}" {sql_type}{nullable}{pk}')
                db.execute(
                    f'CREATE TABLE public."{object_name}" ({", ".join(definitions)})'
                )
            db.execute(f'GRANT CONNECT ON DATABASE "{target_name}" TO "{role_name}"')
            db.execute(f'GRANT USAGE ON SCHEMA public TO "{role_name}"')
            db.execute(f'GRANT SELECT ON ALL TABLES IN SCHEMA public TO "{role_name}"')
        status, source_conn = call(
            base,
            "POST",
            f"/api/v1/projects/{ALPHA_PROJECT}/connections",
            payload={
                "name": f"p04-{domain}-source",
                "connector_type": "POSTGRESQL",
                "direction": "SOURCE",
                "config": {
                    "host": host,
                    "port": port,
                    "database": source_name,
                    "username": role_name,
                    "sslmode": "disable",
                },
                "secret_ref": f"env:{env_name}",
            },
        )
        if status != 201:
            raise RuntimeError(f"source connection failed: {status} {source_conn}")
        status, source_schema = call(
            base,
            "POST",
            f"/api/v1/projects/{ALPHA_PROJECT}/connections/{source_conn['id']}/schema-snapshots",
            payload={"options": {}},
        )
        if status != 201:
            raise RuntimeError(f"source schema failed: {status} {source_schema}")
        status, target_conn = call(
            base,
            "POST",
            f"/api/v1/projects/{ALPHA_PROJECT}/connections",
            payload={
                "name": f"p04-{domain}-destination",
                "connector_type": "POSTGRESQL",
                "direction": "DESTINATION",
                "config": {
                    "host": host,
                    "port": port,
                    "database": target_name,
                    "username": role_name,
                    "sslmode": "disable",
                },
                "secret_ref": f"env:{env_name}",
            },
        )
        if status != 201:
            raise RuntimeError(f"target connection failed: {status} {target_conn}")
        status, target_schema = call(
            base,
            "POST",
            f"/api/v1/projects/{ALPHA_PROJECT}/connections/{target_conn['id']}/schema-snapshots",
            payload={"options": {}},
        )
        if status != 201:
            raise RuntimeError(f"target schema failed: {status} {target_schema}")
        return {
            "source_connection": source_conn,
            "target_connection": target_conn,
            "source_schema": source_schema,
            "target_schema": target_schema,
            "source_url": source_url,
            "target_url": target_url,
        }

    def strip_public(field_key: str) -> str:
        return field_key.replace("public.", "")

    def golden_metrics(version: dict, domain: str) -> dict:
        spec = golden["domains"][domain]
        labels = {(item["source_field"], item["target_field"]) for item in spec["labels"]}
        fields = version["fields"]
        auto = [
            item
            for item in fields
            if item["disposition"] == "AUTO_DIRECT" and item["source_field"]
        ]
        pairs_auto = [
            (strip_public(item["source_field"]), strip_public(item["target_field"]))
            for item in auto
        ]
        correct_auto = [pair for pair in pairs_auto if pair in labels]
        wrong_auto = [pair for pair in pairs_auto if pair not in labels]
        proposed = [
            (strip_public(item["source_field"]), strip_public(item["target_field"]))
            for item in fields
            if item["source_field"]
        ]
        correct_proposed = [pair for pair in proposed if pair in labels]
        review = [item for item in fields if item["disposition"] == "REVIEW_REQUIRED"]
        required = spec["required_target_fields"]
        return {
            "required_fields": len(required),
            "gold_pairs": len(labels),
            "auto_accepted": len(auto),
            "correct_auto_accepted": len(correct_auto),
            "wrong_auto_accepted": len(wrong_auto),
            "precision": (len(correct_auto) / len(auto)) if auto else None,
            "recall": len(correct_proposed) / len(labels) if labels else None,
            "auto_coverage": len(auto) / len(required) if required else None,
            "review_required": len(review),
            "proposed_pairs": len(proposed),
            "correct_proposed": len(correct_proposed),
            "wrong_auto_examples": [
                {"source_field": pair[0], "target_field": pair[1]} for pair in wrong_auto
            ],
            "threshold_disposition": (
                "Zero wrong auto-accept on this provisional fixture. Coverage has no owner-approved target; "
                "provisional labels are NOT independent or frozen."
            ),
        }

    with tempfile.TemporaryDirectory(prefix="p26-p04-") as temp_dir:
        temp = Path(temp_dir)
        env = os.environ.copy()
        env.update(
            {
                "APP_ENV": "development",
                "APP_MODE": "enterprise",
                "DEV_SYNTHETIC_IDENTITY_ENABLED": "true",
                "DATABASE_URL": temp_url,
                "PYTHONUNBUFFERED": "1",
                "P02_APPROVED_ENDPOINTS": f"{host}:{port}",
                "P02_ALLOW_PRIVATE_ENDPOINTS": "true",
                "P02_REQUIRE_TLS": "false",
                env_name: READONLY_PASSWORD,
            }
        )
        env.pop("LLM_API_KEY", None)
        try:
            with psycopg.connect(admin_url, autocommit=True) as admin:
                admin.execute(
                    pg_sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                        pg_sql.Identifier(role_name), pg_sql.Literal(READONLY_PASSWORD)
                    )
                )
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
                "clean migration applied 0001-0007",
                all(f"APPLIED 000{i}" in migration.stdout for i in range(1, 8)),
                "7 migrations applied on clean PostgreSQL database",
            )
            repeat = subprocess.run(
                [sys.executable, "-m", "app.db.migrate"],
                cwd=str(BACKEND), env=env, capture_output=True, text=True, check=False,
            )
            check(
                "repeat migration skipped all files",
                repeat.returncode == 0 and repeat.stdout.count("SKIPPED") == 7,
                "SKIPPED 0001-0007; exit 0",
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
                "schema after 0007 recorded (21 tables, mapping tables and triggers present)",
                schema_counts[0] == 21 and schema_counts[2] >= 26,
                evidence["schema_counts"],
            )
            with psycopg.connect(temp_url, autocommit=True) as connection:
                connection.execute(FIXTURE_SQL.read_text(encoding="utf-8"))

            process = start_api(env, api_port, log_path)

            domain_versions: dict[str, dict] = {}
            domain_ids: dict[str, dict] = {}
            for domain in ("crm", "academic"):
                ids = setup_domain(domain, env)
                domain_ids[domain] = ids
                status, created = call(
                    base,
                    "POST",
                    f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets",
                    payload={
                        "source_schema_snapshot_id": ids["source_schema"]["id"],
                        "target_schema_snapshot_id": ids["target_schema"]["id"],
                    },
                )
                check(
                    f"{domain} mapping version 1 generated with bindings",
                    status == 201
                    and created["version"] == 1
                    and created["approval_inherited"] is False
                    and created["rules_version"] == "p04-rules-v1"
                    and created["bindings" if False else "artifact"]["bindings"]["source_connection_id"]
                    == ids["source_connection"]["id"]
                    and created["artifact"]["bindings"]["target_connection_id"]
                    == ids["target_connection"]["id"]
                    and created["source_schema_hash"] == ids["source_schema"]["schema_hash"]
                    and created["target_schema_hash"] == ids["target_schema"]["schema_hash"],
                    {
                        "version_id": created.get("id"),
                        "artifact_sha256": created.get("artifact_sha256"),
                        "rules_version": created.get("rules_version"),
                    },
                )
                fields = created["fields"]
                dispositions = {item["disposition"] for item in fields}
                review_fields = [
                    item for item in fields if item["disposition"] == "REVIEW_REQUIRED"
                ]
                check(
                    f"{domain} V04-01 candidate rules and explicit dispositions",
                    "AUTO_DIRECT" in dispositions
                    and "REVIEW_REQUIRED" in dispositions
                    and all(item["review_reasons"] for item in review_fields)
                    and created["coverage"]["every_field_has_explicit_disposition"] is True,
                    {
                        "field_count": len(fields),
                        "auto": created["coverage"]["auto_accepted"],
                        "review": created["coverage"]["review_required"],
                        "review_reasons": sorted(
                            {reason for item in review_fields for reason in item["review_reasons"]}
                        ),
                    },
                )
                metrics = golden_metrics(created, domain)
                evidence.setdefault("golden_metrics", {})[domain] = metrics
                check(
                    f"{domain} V04-03 precision/recall/coverage with zero wrong auto-accept",
                    metrics["wrong_auto_accepted"] == 0
                    and metrics["auto_accepted"] > 0
                    and metrics["precision"] == 1.0,
                    metrics,
                )
                domain_versions[domain] = created

            # V04-02 determinism: same inputs yield the same artifact hash and evidence.
            crm_ids = domain_ids["crm"]
            status, duplicate = call(
                base,
                "POST",
                f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets",
                payload={
                    "source_schema_snapshot_id": crm_ids["source_schema"]["id"],
                    "target_schema_snapshot_id": crm_ids["target_schema"]["id"],
                },
            )
            check(
                "V04-02 rerun identical inputs yields identical artifact hash and fields",
                status == 201
                and duplicate["artifact_sha256"] == domain_versions["crm"]["artifact_sha256"]
                and duplicate["fields"] == domain_versions["crm"]["fields"]
                and duplicate["mapping_set_id"] != domain_versions["crm"]["mapping_set_id"],
                {"artifact_sha256": duplicate.get("artifact_sha256")},
            )

            # V04-04 editing creates a new immutable version; no approval inherited.
            crm = domain_versions["crm"]
            dispositions = []
            for item in crm["fields"]:
                entry = {
                    "target_field": item["target_field"],
                    "disposition": item["disposition"],
                    "source_field": item["source_field"],
                }
                if item["disposition"] == "REVIEW_REQUIRED" and item["target_field"].endswith(
                    "created_at"
                ):
                    entry["disposition"] = "TRANSFORM"
                    entry["transform"] = "parse_date"
                    entry["reason"] = "Typed date transform; resolved in P07."
                dispositions.append(entry)
            status, v2 = call(
                base,
                "POST",
                f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{crm['mapping_set_id']}/versions",
                payload={
                    "expected_parent_version_id": crm["id"],
                    "dispositions": dispositions,
                },
            )
            check(
                "V04-04 edit creates version 2 with no inherited approval",
                status == 201
                and v2["version"] == 2
                and v2["parent_version_id"] == crm["id"]
                and v2["approval_inherited"] is False
                and v2["artifact_sha256"] != crm["artifact_sha256"]
                and v2["coverage"]["required_covered"] == v2["coverage"]["required_fields"],
                {
                    "v1_hash": crm["artifact_sha256"],
                    "v2_hash": v2["artifact_sha256"],
                    "v2_required": v2.get("coverage", {}).get("required_covered"),
                },
            )
            status, v1_read = call(
                base, "GET", f"/api/v1/projects/{ALPHA_PROJECT}/mapping-versions/{crm['id']}",
                subject=ALPHA_REVIEWER,
            )
            check(
                "V04-04 prior version readback unchanged",
                status == 200
                and v1_read["artifact_sha256"] == crm["artifact_sha256"]
                and v1_read["coverage"]["required_covered"]
                == crm["coverage"]["required_covered"]
                and v1_read["artifact"]["version"] == 1,
                {"version": v1_read.get("version"), "sha": v1_read.get("artifact_sha256")},
            )

            # Negative and bypass checks.
            status, _ = call(
                base,
                "POST",
                f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets",
                subject=ALPHA_REVIEWER,
                payload={
                    "source_schema_snapshot_id": crm_ids["source_schema"]["id"],
                    "target_schema_snapshot_id": crm_ids["target_schema"]["id"],
                },
            )
            check("reviewer cannot create mapping draft", status == 403, status)
            status, _ = call(
                base,
                "GET",
                f"/api/v1/projects/{ALPHA_PROJECT}/mapping-versions/{v2['id']}",
                subject=BETA_ANALYST,
            )
            check("cross-tenant mapping version read denied", status in (403, 404), status)
            status, missing = call(
                base,
                "POST",
                f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{crm['mapping_set_id']}/versions",
                payload={
                    "expected_parent_version_id": v2["id"],
                    "dispositions": dispositions[:-1],
                },
            )
            check(
                "missing explicit disposition rejected",
                status == 422
                and missing["error"]["code"] == "MAPPING_DISPOSITION_MISSING",
                missing.get("error"),
            )
            status, stale = call(
                base,
                "POST",
                f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{crm['mapping_set_id']}/versions",
                payload={
                    "expected_parent_version_id": crm["id"],
                    "dispositions": dispositions,
                },
            )
            with psycopg.connect(temp_url) as db:
                version_count = db.execute(
                    "SELECT COUNT(*) FROM mapping_versions WHERE mapping_set_id = %s",
                    (crm["mapping_set_id"],),
                ).fetchone()[0]
            check(
                "stale parent edit rejected with 409 and creates no version",
                status == 409
                and stale["error"]["code"] == "MAPPING_VERSION_CONFLICT"
                and version_count == 2,
                {"status": status, "version_count": version_count},
            )
            blocked_candidate = next(
                (
                    candidate
                    for item in crm["fields"]
                    if item["disposition"] == "REVIEW_REQUIRED"
                    for candidate in item["candidates"]
                    if candidate["blocking_reasons"]
                ),
                None,
            )
            blocked_field = next(
                item
                for item in crm["fields"]
                if item["disposition"] == "REVIEW_REQUIRED"
                and any(c["blocking_reasons"] for c in item["candidates"])
            )
            blocked_payload = [
                {
                    "target_field": item["target_field"],
                    "disposition": "UNMAPPED",
                    "source_field": None,
                }
                for item in v2["fields"]
            ]
            for entry in blocked_payload:
                if entry["target_field"] == blocked_field["target_field"]:
                    entry["disposition"] = "AUTO_DIRECT"
                    entry["source_field"] = blocked_field["source_field"]
            status, blocked = call(
                base,
                "POST",
                f"/api/v1/projects/{ALPHA_PROJECT}/mapping-sets/{crm['mapping_set_id']}/versions",
                payload={
                    "expected_parent_version_id": v2["id"],
                    "dispositions": blocked_payload,
                },
            )
            with psycopg.connect(temp_url) as db:
                version_count = db.execute(
                    "SELECT COUNT(*) FROM mapping_versions WHERE mapping_set_id = %s",
                    (crm["mapping_set_id"],),
                ).fetchone()[0]
            check(
                "blocked candidate AUTO_DIRECT rejected without new version",
                status == 422
                and blocked["error"]["code"] == "MAPPING_AUTO_CANDIDATE_INELIGIBLE"
                and version_count == 2
                and blocked_candidate is not None,
                {"status": status, "error": blocked.get("error")},
            )
            with psycopg.connect(temp_url) as db:
                immutable = False
                try:
                    db.execute(
                        "UPDATE mapping_versions SET artifact_sha256 = %s WHERE id = %s",
                        ("f" * 64, crm["id"]),
                    )
                except psycopg.errors.RaiseException as exc:
                    immutable = "immutable" in str(exc).lower()
                db.rollback()
                audit_text = " ".join(
                    str(row[0])
                    for row in db.execute(
                        "SELECT action || ' ' || metadata::text FROM audit_events WHERE action LIKE 'MAPPING_%'"
                    ).fetchall()
                )
            check(
                "direct database update of mapping version rejected",
                immutable,
                "mapping_versions immutable trigger raised",
            )
            check(
                "mapping audit metadata has no raw source values",
                "alpha@example.test" not in audit_text
                and "Northwind" not in audit_text
                and "MAPPING_VERSION_CREATED" in audit_text,
                {"audit_mapping_events_present": "MAPPING_VERSION_CREATED" in audit_text},
            )
            status, audit = call(
                base,
                "GET",
                f"/api/v1/projects/{ALPHA_PROJECT}/audit?limit=100",
                subject=ALPHA_ANALYST,
            )
            check(
                "project audit exposes mapping events without raw values",
                status == 200
                and any(item["action"] == "MAPPING_VERSION_CREATED" for item in audit["items"])
                and "alpha@example.test" not in json.dumps(audit),
                {"events": len(audit.get("items", []))},
            )

            # Restart the actual backend process and verify persistence.
            stop_api(process)
            process = start_api(env, api_port, temp / "api_restart.log")
            status, restart_read = call(
                base,
                "GET",
                f"/api/v1/projects/{ALPHA_PROJECT}/mapping-versions/{v2['id']}",
                subject=ALPHA_REVIEWER,
            )
            check(
                "restart retains mapping versions and hashes",
                status == 200
                and restart_read["artifact_sha256"] == v2["artifact_sha256"]
                and restart_read["version"] == 2
                and restart_read["coverage"]["required_covered"]
                == v2["coverage"]["required_covered"],
                {"version": restart_read.get("version"), "sha": restart_read.get("artifact_sha256")},
            )
            with psycopg.connect(temp_url) as db:
                counts = db.execute(
                    "SELECT (SELECT COUNT(*) FROM mapping_sets), (SELECT COUNT(*) FROM mapping_versions)"
                ).fetchone()
            evidence["mapping_counts"] = {"sets": counts[0], "versions": counts[1]}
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
                    for name in [app_db, *created_dbs]:
                        admin.execute(
                            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                            "WHERE datname = %s AND pid <> pg_backend_pid()",
                            (name,),
                        )
                        admin.execute(f'DROP DATABASE IF EXISTS "{name}"')
                    admin.execute(f'DROP ROLE IF EXISTS "{role_name}"')
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
