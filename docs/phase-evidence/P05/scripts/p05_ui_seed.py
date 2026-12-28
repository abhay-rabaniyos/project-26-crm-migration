"""Seed a synthetic P05 review scenario in the local development database.

Creates a mapping set with v1 (unresolved), v2 (resolved and approved) and v3
(resolved, supersedes v2). Adds one disabled-provider trace and one open
metadata-only proposal for the reviewer UI. No customer data and no write to a
destination. Run from `backend/` with the project virtual environment.
"""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path
from uuid import UUID

from psycopg.types.json import Jsonb

from app.db.connection import open_connection
from app.discovery.schema import normalize_discovered_schema, normalized_schema_hash
from app.scope.context import ScopeContext
from app.services import mappings as mapping_service
from app.services import review as review_service

PROJECT = UUID("20000000-0000-4000-8000-000000000001")
TENANT = UUID("11111111-1111-4111-8111-111111111111")
ROOT = Path(__file__).resolve().parents[4]
FIXTURES = ROOT / "backend" / "fixtures" / "p03"

TARGET = {
    "organizations": [
        {"name": "id", "type": "text", "nullable": False, "primary_key": True},
        {"name": "organization_name", "type": "text", "nullable": False, "primary_key": False},
        {"name": "created_at", "type": "date", "nullable": False, "primary_key": False},
    ],
    "people": [
        {"name": "id", "type": "text", "nullable": False, "primary_key": True},
        {"name": "organization_id", "type": "text", "nullable": False, "primary_key": False},
        {"name": "email_address", "type": "text", "nullable": False, "primary_key": False},
        {"name": "created_at", "type": "timestamp", "nullable": False, "primary_key": False},
    ],
}


def scope_for(db, subject: str) -> ScopeContext:
    row = db.execute(
        """
        SELECT m.user_id, m.tenant_id, m.id AS membership_id, m.role
        FROM memberships m JOIN users u ON u.id = m.user_id
        WHERE u.subject = %s AND m.status = 'ACTIVE' AND m.tenant_id = %s
        """,
        (subject, TENANT),
    ).fetchone()
    return ScopeContext(
        tenant_id=row["tenant_id"],
        membership_id=row["membership_id"],
        user_id=row["user_id"],
        role=row["role"],
    )


def source_schema() -> dict:
    objects = []
    for object_name, fixture in (
        ("crm_source_accounts", "crm_source_accounts.csv"),
        ("crm_source_contacts", "crm_source_contacts.csv"),
    ):
        with (FIXTURES / fixture).open(encoding="utf-8") as handle:
            header = next(csv.reader(handle))
        objects.append(
            {
                "name": object_name,
                "columns": [
                    {"name": column, "type": "text", "nullable": True, "primary_key": False}
                    for column in header
                ],
            }
        )
    return normalize_discovered_schema(
        {"objects": objects}, connector_type="CSV", direction="SOURCE"
    )


def target_schema() -> dict:
    objects = []
    for name, columns in TARGET.items():
        objects.append(
            {
                "name": name,
                "schema": "public",
                "table": name,
                "columns": columns,
                "primary_key": [c["name"] for c in columns if c["primary_key"]],
                "unique_keys": [],
                "foreign_keys": [],
                "check_constraints": [],
            }
        )
    return normalize_discovered_schema(
        {
            "connector_type": "POSTGRESQL",
            "source_identity": {"connector_type": "POSTGRESQL", "database": "p05_ui_target"},
            "objects": objects,
        },
        connector_type="POSTGRESQL",
        direction="DESTINATION",
    )


def main() -> None:
    with open_connection(os.environ["DATABASE_URL"]) as db:
        analyst = scope_for(db, "dev.analyst.alpha")
        reviewer = scope_for(db, "dev.reviewer.alpha")
        source = source_schema()
        target = target_schema()
        source_connection = db.execute(
            """
            INSERT INTO connector_connections (
                tenant_id, project_id, name, connector_type, direction, config,
                created_by_membership_id
            )
            VALUES (%s, %s, 'p05-ui-source', 'CSV', 'SOURCE', %s, %s)
            RETURNING id
            """,
            (
                TENANT,
                PROJECT,
                Jsonb({"fixture": "crm_source_accounts.csv"}),
                analyst.membership_id,
            ),
        ).fetchone()
        target_connection = db.execute(
            """
            INSERT INTO connector_connections (
                tenant_id, project_id, name, connector_type, direction, config,
                created_by_membership_id
            )
            VALUES (%s, %s, 'p05-ui-target', 'POSTGRESQL', 'DESTINATION', %s, %s)
            RETURNING id
            """,
            (
                TENANT,
                PROJECT,
                Jsonb({"host": "127.0.0.1", "port": 5432, "database": "p05_ui_target"}),
                analyst.membership_id,
            ),
        ).fetchone()
        snapshot_ids = {}
        for label, schema, connector, connection_id, direction in (
            ("source", source, "CSV", source_connection["id"], "SOURCE"),
            ("target", target, "POSTGRESQL", target_connection["id"], "DESTINATION"),
        ):
            row = db.execute(
                """
                INSERT INTO schema_snapshots (
                    tenant_id, project_id, connection_id, snapshot_id, connector_type,
                    direction, registry_version, schema_hash, normalized_schema,
                    source_identity, created_by_membership_id
                )
                VALUES (%s, %s, %s, NULL, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    TENANT,
                    PROJECT,
                    connection_id,
                    connector,
                    direction,
                    schema["registry_version"],
                    normalized_schema_hash(schema),
                    Jsonb(schema),
                    Jsonb({"connector_type": connector}),
                    analyst.membership_id,
                ),
            ).fetchone()
            snapshot_ids[label] = row["id"]

        v1 = mapping_service.generate_mapping_version(
            db,
            analyst,
            PROJECT,
            source_schema_snapshot_id=snapshot_ids["source"],
            target_schema_snapshot_id=snapshot_ids["target"],
        )

        def resolved(version: dict) -> list[dict]:
            items = []
            for field in version["fields"]:
                entry = {
                    "target_field": field["target_field"],
                    "disposition": field["disposition"],
                    "source_field": field["source_field"],
                }
                if field["target_field"].endswith("created_at") and field["source_field"]:
                    entry.update(
                        {
                            "disposition": "TRANSFORM",
                            "source_field": field["source_field"],
                            "transform": "parse_date",
                            "reason": "Synthetic UI seed: typed date conversion is resolved in P07.",
                        }
                    )
                items.append(entry)
            return items

        v2 = mapping_service.create_mapping_version(
            db,
            analyst,
            PROJECT,
            UUID(v1["mapping_set_id"]),
            expected_parent_version_id=UUID(v1["id"]),
            dispositions=resolved(v1),
        )
        state = review_service.create_mapping_approval(
            db,
            reviewer,
            PROJECT,
            UUID(v2["id"]),
            decision="APPROVED",
            reason="Synthetic UI seed: independent review of this exact version.",
            expected_artifact_sha256=v2["artifact_sha256"],
        )
        v3 = mapping_service.create_mapping_version(
            db,
            analyst,
            PROJECT,
            UUID(v1["mapping_set_id"]),
            expected_parent_version_id=UUID(v2["id"]),
            dispositions=resolved(v2),
        )
        run = review_service.generate_semantic_suggestions(
            db, analyst, PROJECT, UUID(v3["id"])
        )
        suggestion = db.execute(
            """
            INSERT INTO semantic_suggestions (
                tenant_id, project_id, run_id, mapping_version_id,
                target_field, source_field, transform, reason
            )
            VALUES (%s, %s, %s, %s, 'people.created_at',
                    'crm_source_contacts.created_on', 'parse_date',
                    'Synthetic metadata proposal for reviewer demonstration only.')
            RETURNING id
            """,
            (TENANT, PROJECT, run["id"], v3["id"]),
        ).fetchone()
        print(
            json.dumps(
                {
                    "mapping_set_id": v1["mapping_set_id"],
                    "v1": v1["id"],
                    "v2": v2["id"],
                    "v3": v3["id"],
                    "approved_state": state["approval_status"],
                    "semantic_run": run["id"],
                    "run_status": run["status"],
                    "suggestion": str(suggestion["id"]),
                }
            )
        )


if __name__ == "__main__":
    main()
