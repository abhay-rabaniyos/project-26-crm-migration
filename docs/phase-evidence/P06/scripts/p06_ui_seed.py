"""Seed a synthetic P06 dependency scenario in an isolated development database.

Creates one source CSV connection with accounts and contacts rows, one target
PostgreSQL schema snapshot with a declared foreign key, one mapping version,
three identity registries (clean accounts, ambiguous alternate-key accounts,
contacts) and one relationship plan. The plan resolves C01 and C02, queues the
orphan C03 and remains BLOCKED_UNRESOLVED. The ambiguous registry queues
competing natural key exceptions.

Synthetic data only. No customer data and no destination write. Run from
`backend/` with the project virtual environment.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))

from psycopg.types.json import Jsonb

from app.db.connection import open_connection
from app.discovery.schema import normalize_discovered_schema, normalized_schema_hash
from app.scope.context import ScopeContext
from app.services import identity as identity_service
from app.services import mappings as mapping_service

PROJECT = UUID("20000000-0000-4000-8000-000000000001")
TENANT = UUID("11111111-1111-4111-8111-111111111111")

ACCOUNT_ROWS = [
    {"account_id": "A01", "name": "Northwind Demo", "created_on": "2025-01-02"},
    {"account_id": "A01", "name": "Northwind Demo", "created_on": "2025-01-02"},
    {"account_id": "A02", "name": "Northwind Demo", "created_on": "2025-02-03"},
]
CONTACT_ROWS = [
    {"contact_id": "C01", "account_id": "A01", "email": "alpha@example.test", "created_on": "2025-03-01"},
    {"contact_id": "C02", "account_id": "A02", "email": "beta@example.test", "created_on": "2025-03-02"},
    {"contact_id": "C03", "account_id": "A99", "email": "orphan@example.test", "created_on": "2025-03-03"},
]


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
    objects = [
        {
            "name": "crm_source_accounts",
            "columns": [
                {"name": column, "type": "text", "nullable": True, "primary_key": False}
                for column in ("account_id", "name", "created_on")
            ],
        },
        {
            "name": "crm_source_contacts",
            "columns": [
                {"name": column, "type": "text", "nullable": True, "primary_key": False}
                for column in ("contact_id", "account_id", "email", "created_on")
            ],
        },
    ]
    return normalize_discovered_schema(
        {"objects": objects}, connector_type="CSV", direction="SOURCE"
    )


def target_schema() -> dict:
    objects = [
        {
            "name": "organizations",
            "schema": "public",
            "table": "organizations",
            "columns": [
                {"name": "id", "type": "text", "nullable": False, "primary_key": True},
                {"name": "organization_name", "type": "text", "nullable": False, "primary_key": False},
                {"name": "created_at", "type": "date", "nullable": False, "primary_key": False},
            ],
            "primary_key": ["id"],
            "unique_keys": [
                {"name": "organizations_name_created_key", "columns": ["organization_name", "created_at"]}
            ],
            "foreign_keys": [],
            "check_constraints": [],
        },
        {
            "name": "people",
            "schema": "public",
            "table": "people",
            "columns": [
                {"name": "id", "type": "text", "nullable": False, "primary_key": True},
                {"name": "organization_id", "type": "text", "nullable": False, "primary_key": False},
                {"name": "email_address", "type": "text", "nullable": False, "primary_key": False},
                {"name": "created_at", "type": "date", "nullable": False, "primary_key": False},
            ],
            "primary_key": ["id"],
            "unique_keys": [],
            "foreign_keys": [
                {
                    "name": "people_organization_fk",
                    "columns": ["organization_id"],
                    "ref_schema": None,
                    "ref_table": "organizations",
                    "ref_columns": ["id"],
                }
            ],
            "check_constraints": [],
        },
    ]
    return normalize_discovered_schema(
        {
            "connector_type": "POSTGRESQL",
            "source_identity": {"connector_type": "POSTGRESQL", "database": "p06_ui_target"},
            "objects": objects,
        },
        connector_type="POSTGRESQL",
        direction="DESTINATION",
    )


def main() -> None:
    with open_connection(os.environ["DATABASE_URL"]) as db:
        analyst = scope_for(db, "dev.analyst.alpha")
        source = source_schema()
        target = target_schema()
        source_connection = db.execute(
            """
            INSERT INTO connector_connections (
                tenant_id, project_id, name, connector_type, direction, config,
                created_by_membership_id
            )
            VALUES (%s, %s, 'p06-ui-source', 'CSV', 'SOURCE', %s, %s)
            RETURNING id
            """,
            (TENANT, PROJECT, Jsonb({"fixture": "crm_source_accounts.csv"}), analyst.membership_id),
        ).fetchone()["id"]
        target_connection = db.execute(
            """
            INSERT INTO connector_connections (
                tenant_id, project_id, name, connector_type, direction, config,
                created_by_membership_id
            )
            VALUES (%s, %s, 'p06-ui-target', 'POSTGRESQL', 'DESTINATION', %s, %s)
            RETURNING id
            """,
            (
                TENANT,
                PROJECT,
                Jsonb({"host": "127.0.0.1", "port": 5432, "database": "p06_ui_target"}),
                analyst.membership_id,
            ),
        ).fetchone()["id"]

        snapshot_ids = {}
        for label, schema, connector, connection_id, direction in (
            ("source", source, "CSV", source_connection, "SOURCE"),
            ("target", target, "POSTGRESQL", target_connection, "DESTINATION"),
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

        data_snapshot = db.execute(
            """
            INSERT INTO connector_snapshots (
                tenant_id, project_id, connection_id, version, connector_type,
                direction, source_identity, selected_objects, captured_at,
                manifest, schema_hash, content_hash, manifest_sha256, row_count,
                created_by_membership_id
            )
            VALUES (%s, %s, %s, 1, 'CSV', 'SOURCE', '{}'::jsonb, %s, now(),
                    '{}'::jsonb, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                TENANT,
                PROJECT,
                source_connection,
                Jsonb(["crm_source_accounts", "crm_source_contacts"]),
                normalized_schema_hash(source),
                "1" * 64,
                "2" * 64,
                len(ACCOUNT_ROWS) + len(CONTACT_ROWS),
                analyst.membership_id,
            ),
        ).fetchone()["id"]
        for object_name, rows in (
            ("crm_source_accounts", ACCOUNT_ROWS),
            ("crm_source_contacts", CONTACT_ROWS),
        ):
            for index, row in enumerate(rows, start=1):
                db.execute(
                    """
                    INSERT INTO snapshot_rows (
                        tenant_id, project_id, snapshot_id, object_name,
                        row_index, row_data
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (TENANT, PROJECT, data_snapshot, object_name, index, Jsonb(row)),
                )
        db.commit()

        version = mapping_service.generate_mapping_version(
            db,
            analyst,
            PROJECT,
            source_schema_snapshot_id=snapshot_ids["source"],
            target_schema_snapshot_id=snapshot_ids["target"],
        )
        db.commit()

        def registry(source_object, target_entity, key_definition, alternate_keys=None):
            result = identity_service.create_identity_registry(
                db,
                analyst,
                PROJECT,
                source_snapshot_id=data_snapshot,
                source_schema_snapshot_id=snapshot_ids["source"],
                source_object=source_object,
                target_schema_snapshot_id=snapshot_ids["target"],
                target_entity=target_entity,
                key_definition=key_definition,
                alternate_keys=alternate_keys or [],
            )
            db.commit()
            return result

        clean_accounts = registry(
            "crm_source_accounts",
            "organizations",
            [{"source_column": "account_id", "target_column": "id", "type": "text"}],
        )
        ambiguous_accounts = registry(
            "crm_source_accounts",
            "organizations",
            [{"source_column": "account_id", "target_column": "id", "type": "text"}],
            alternate_keys=[
                {
                    "name": "name_key",
                    "parts": [
                        {"source_column": "name", "target_column": "organization_name", "type": "text"}
                    ],
                }
            ],
        )
        contacts = registry(
            "crm_source_contacts",
            "people",
            [{"source_column": "contact_id", "target_column": "id", "type": "text"}],
        )
        plan = identity_service.create_relationship_plan(
            db,
            analyst,
            PROJECT,
            mapping_version_id=UUID(version["id"]),
            identity_registry_ids=[UUID(clean_accounts["id"]), UUID(contacts["id"])],
            cycle_strategy="REJECT",
        )
        db.commit()
        print(
            json.dumps(
                {
                    "mapping_version_id": version["id"],
                    "clean_accounts_registry": clean_accounts["id"],
                    "ambiguous_accounts_registry": ambiguous_accounts["id"],
                    "contacts_registry": contacts["id"],
                    "plan_id": plan["id"],
                    "plan_status": plan["status"],
                    "plan_summary": plan["summary"],
                }
            )
        )


if __name__ == "__main__":
    main()
