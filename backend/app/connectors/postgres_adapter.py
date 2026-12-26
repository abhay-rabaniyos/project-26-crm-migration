"""P02-W01/W05 PostgreSQL metadata discovery and read-only snapshot adapter.

Connections use a dedicated read-only database account referenced by an
environment secret. The session is forced read-only and every snapshot runs in
a single REPEATABLE READ READ ONLY transaction. No arbitrary SQL is accepted:
table and column identifiers come from the discovered catalog and are quoted.
"""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Iterator
from uuid import UUID

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from app.connectors.base import (
    ObjectCapture,
    ProgressCallback,
    ReadAdapter,
    RowSink,
    SnapshotCapture,
    capture_rows,
    combine_hashes,
    schema_columns_hash,
)
from app.connectors.safety import (
    ConnectorError,
    load_limits,
    resolve_secret,
    validate_endpoint,
)

SYSTEM_SCHEMAS = ("pg_catalog", "information_schema")


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "hex:" + bytes(value).hex()
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    return str(value)


class PostgresReadAdapter(ReadAdapter):
    connector_type = "POSTGRESQL"

    def __init__(self, config: dict[str, Any], secret_ref: str | None = None) -> None:
        self._host = str(config.get("host") or "")
        self._port = int(config.get("port") or 5432)
        self._database = str(config.get("database") or "")
        self._username = str(config.get("username") or "")
        self._sslmode = str(config.get("sslmode") or "prefer")
        self._secret_ref = secret_ref
        self._limits = load_limits()
        self._connection: psycopg.Connection | None = None

    def _translate(self, exc: Exception) -> ConnectorError:
        if isinstance(exc, ConnectorError):
            return exc
        text = str(exc).lower()
        if isinstance(exc, psycopg.errors.InsufficientPrivilege) or "permission denied" in text:
            return ConnectorError(
                "CONNECTOR_PERMISSION_DENIED",
                "The configured read-only account is not permitted to perform this operation.",
                403,
            )
        if "password authentication failed" in text or "authentication failed" in text or "no password supplied" in text:
            return ConnectorError(
                "CONNECTOR_AUTH_FAILED",
                "Authentication failed for the configured read-only endpoint.",
                502,
            )
        if "timeout" in text or isinstance(exc, psycopg.errors.QueryCanceled):
            return ConnectorError(
                "CONNECTOR_TIMEOUT",
                "The configured read-only endpoint did not answer in time.",
                504,
            )
        if "read-only transaction" in text:
            return ConnectorError(
                "READ_ONLY_TRANSACTION",
                "The read-only session rejected a non-read operation.",
                403,
            )
        return ConnectorError(
            "CONNECTOR_UNAVAILABLE",
            "The configured read-only endpoint is not available.",
            502,
        )

    def _connect(self) -> psycopg.Connection:
        validate_endpoint(self._host, self._port, sslmode=self._sslmode)
        password = resolve_secret(self._secret_ref)
        try:
            connection = psycopg.connect(
                host=self._host,
                port=self._port,
                dbname=self._database,
                user=self._username,
                password=password,
                sslmode=self._sslmode,
                connect_timeout=5,
                application_name="p26-p02-readonly",
                row_factory=dict_row,
                autocommit=False,
            )
        except Exception as exc:
            raise self._translate(exc) from exc
        try:
            connection.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
            connection.execute("SET statement_timeout = '10s'")
            connection.commit()
        except Exception as exc:
            connection.close()
            raise self._translate(exc) from exc
        return connection

    def _open(self) -> psycopg.Connection:
        if self._connection is None:
            self._connection = self._connect()
        return self._connection

    def close(self) -> None:
        if self._connection is not None:
            try:
                self._connection.close()
            finally:
                self._connection = None

    def _source_identity(self) -> dict[str, Any]:
        return {
            "connector_type": self.connector_type,
            "host": self._host,
            "port": self._port,
            "database": self._database,
            "username": self._username,
            "sslmode": self._sslmode,
        }

    def test_connection(self) -> dict[str, Any]:
        connection = self._open()
        try:
            row = connection.execute("SELECT 1 AS ok, current_user AS role").fetchone()
            connection.rollback()
            tls = None
            try:
                tls = bool(connection.info.ssl_in_use)
            except Exception:
                tls = None
        except Exception as exc:
            raise self._translate(exc) from exc
        return {
            "connector_type": self.connector_type,
            "status": "ok",
            "read_only": True,
            "endpoint_label": f"postgresql://{self._host}:{self._port}/{self._database}",
            "tls_mode": self._sslmode,
            "tls_in_use": tls,
            "detail": "Read-only PostgreSQL session established.",
            "database_role": row["role"] if row else self._username,
        }

    def _discover_rows(self, connection: psycopg.Connection) -> list[dict[str, Any]]:
        # Catalog queries use pg_catalog so a role whose SELECT was revoked is
        # still visible in the catalog and the read attempt fails visibly with
        # a permission error instead of silently hiding the object.
        tables = connection.execute(
            """
            SELECT n.nspname AS table_schema, c.relname AS table_name
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE c.relkind IN ('r', 'p')
              AND n.nspname NOT IN ('pg_catalog', 'information_schema')
              AND n.nspname NOT LIKE 'pg_toast%%'
              AND n.nspname NOT LIKE 'pg_temp%%'
            ORDER BY n.nspname, c.relname
            LIMIT 500
            """
        ).fetchall()
        if not tables:
            return []
        columns = connection.execute(
            """
            SELECT n.nspname AS table_schema,
                   c.relname AS table_name,
                   a.attname AS column_name,
                   format_type(a.atttypid, a.atttypmod) AS data_type,
                   NOT a.attnotnull AS is_nullable,
                   a.attnum AS ordinal,
                   a.attgenerated AS generated,
                   a.attidentity AS identity,
                   (SELECT collname FROM pg_collation WHERE oid = a.attcollation) AS collation
            FROM pg_attribute a
            JOIN pg_class c ON c.oid = a.attrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE c.relkind IN ('r', 'p')
              AND n.nspname NOT IN ('pg_catalog', 'information_schema')
              AND n.nspname NOT LIKE 'pg_toast%%'
              AND n.nspname NOT LIKE 'pg_temp%%'
              AND a.attnum > 0
              AND NOT a.attisdropped
            ORDER BY n.nspname, c.relname, a.attnum
            """
        ).fetchall()
        primary = connection.execute(
            """
            SELECT n.nspname AS table_schema,
                   c.relname AS table_name,
                   a.attname AS column_name
            FROM pg_index i
            JOIN pg_class c ON c.oid = i.indrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            JOIN pg_attribute a ON a.attrelid = c.oid
             AND a.attnum = ANY(i.indkey)
            WHERE i.indisprimary
              AND n.nspname NOT IN ('pg_catalog', 'information_schema')
              AND n.nspname NOT LIKE 'pg_toast%%'
              AND n.nspname NOT LIKE 'pg_temp%%'
            ORDER BY n.nspname, c.relname,
                     array_position(i.indkey, a.attnum)
            """
        ).fetchall()
        unique_rows = connection.execute(
            """
            SELECT n.nspname AS table_schema,
                   c.relname AS table_name,
                   i.relname AS index_name,
                   array_agg(a.attname ORDER BY array_position(ix.indkey, a.attnum)) AS columns
            FROM pg_index ix
            JOIN pg_class i ON i.oid = ix.indexrelid
            JOIN pg_class c ON c.oid = ix.indrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            JOIN pg_attribute a ON a.attrelid = c.oid
             AND a.attnum = ANY(ix.indkey)
            WHERE ix.indisunique
              AND NOT ix.indisprimary
              AND n.nspname NOT IN ('pg_catalog', 'information_schema')
              AND n.nspname NOT LIKE 'pg_toast%%'
              AND n.nspname NOT LIKE 'pg_temp%%'
            GROUP BY n.nspname, c.relname, i.relname
            ORDER BY n.nspname, c.relname, i.relname
            """
        ).fetchall()
        fk_rows = connection.execute(
            """
            SELECT n.nspname AS table_schema,
                   c.relname AS table_name,
                   con.conname AS constraint_name,
                   a.attname AS column_name,
                   rn.nspname AS ref_schema,
                   rc.relname AS ref_table,
                   ra.attname AS ref_column,
                   k.ord AS position
            FROM pg_constraint con
            JOIN pg_class c ON c.oid = con.conrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            JOIN pg_class rc ON rc.oid = con.confrelid
            JOIN pg_namespace rn ON rn.oid = rc.relnamespace
            JOIN LATERAL unnest(con.conkey, con.confkey)
                 WITH ORDINALITY AS k(local_attnum, ref_attnum, ord) ON true
            JOIN pg_attribute a ON a.attrelid = con.conrelid
             AND a.attnum = k.local_attnum
            JOIN pg_attribute ra ON ra.attrelid = con.confrelid
             AND ra.attnum = k.ref_attnum
            WHERE con.contype = 'f'
              AND n.nspname NOT IN ('pg_catalog', 'information_schema')
              AND n.nspname NOT LIKE 'pg_toast%%'
              AND n.nspname NOT LIKE 'pg_temp%%'
            ORDER BY n.nspname, c.relname, con.conname, k.ord
            """
        ).fetchall()
        check_rows = connection.execute(
            """
            SELECT n.nspname AS table_schema,
                   c.relname AS table_name,
                   con.conname AS constraint_name,
                   pg_get_constraintdef(con.oid) AS definition
            FROM pg_constraint con
            JOIN pg_class c ON c.oid = con.conrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE con.contype = 'c'
              AND n.nspname NOT IN ('pg_catalog', 'information_schema')
              AND n.nspname NOT LIKE 'pg_toast%%'
              AND n.nspname NOT LIKE 'pg_temp%%'
            ORDER BY n.nspname, c.relname, con.conname
            """
        ).fetchall()
        column_map: dict[str, list[dict[str, Any]]] = {}
        for row in columns:
            key = f"{row['table_schema']}.{row['table_name']}"
            column_map.setdefault(key, []).append(
                {
                    "name": row["column_name"],
                    "type": row["data_type"],
                    "nullable": row["is_nullable"] == "YES",
                    "primary_key": False,
                    "ordinal": row["ordinal"],
                    "generated": bool(row["generated"]),
                    "identity": row["identity"] or None,
                    "collation": row["collation"],
                }
            )
        pk_map: dict[str, list[str]] = {}
        for row in primary:
            key = f"{row['table_schema']}.{row['table_name']}"
            pk_map.setdefault(key, []).append(row["column_name"])
        unique_map: dict[str, list[dict[str, Any]]] = {}
        for row in unique_rows:
            key = f"{row['table_schema']}.{row['table_name']}"
            unique_map.setdefault(key, []).append(
                {
                    "name": row["index_name"],
                    "columns": list(row["columns"] or []),
                }
            )
        fk_map: dict[str, dict[str, dict[str, Any]]] = {}
        for row in fk_rows:
            key = f"{row['table_schema']}.{row['table_name']}"
            grouped = fk_map.setdefault(key, {})
            entry = grouped.setdefault(
                row["constraint_name"],
                {
                    "name": row["constraint_name"],
                    "columns": [],
                    "ref_schema": row["ref_schema"],
                    "ref_table": row["ref_table"],
                    "ref_columns": [],
                },
            )
            entry["columns"].append(row["column_name"])
            entry["ref_columns"].append(row["ref_column"])
        check_map: dict[str, list[dict[str, Any]]] = {}
        for row in check_rows:
            key = f"{row['table_schema']}.{row['table_name']}"
            check_map.setdefault(key, []).append(
                {
                    "name": row["constraint_name"],
                    "definition": row["definition"],
                }
            )
        objects = []
        for row in tables:
            key = f"{row['table_schema']}.{row['table_name']}"
            object_columns = column_map.get(key, [])
            if not object_columns:
                continue
            pk_columns = pk_map.get(key, [])
            unique_keys = unique_map.get(key, [])
            foreign_keys = list(fk_map.get(key, {}).values())
            check_constraints = check_map.get(key, [])
            for column in object_columns:
                if column["name"] in pk_columns:
                    column["primary_key"] = True
                column["unique"] = any(
                    list(item.get("columns") or []) == [column["name"]]
                    for item in unique_keys
                )
                column["foreign_key"] = next(
                    (
                        item
                        for item in foreign_keys
                        if column["name"] in list(item.get("columns") or [])
                    ),
                    None,
                )
                column["checks"] = [
                    item
                    for item in check_constraints
                    if column["name"] in str(item.get("definition") or "")
                ]
            objects.append(
                {
                    "name": key,
                    "schema": row["table_schema"],
                    "table": row["table_name"],
                    "columns": object_columns,
                    "primary_key": pk_columns,
                    "unique_keys": unique_keys,
                    "foreign_keys": foreign_keys,
                    "check_constraints": check_constraints,
                }
            )
        return objects

    def discover(self, objects: list[str] | None = None) -> dict[str, Any]:
        connection = self._open()
        try:
            discovered = self._discover_rows(connection)
            connection.rollback()
        except Exception as exc:
            raise self._translate(exc) from exc
        schema_payload = [
            {"name": item["name"], "columns": item["columns"]} for item in discovered
        ]
        return {
            "connector_type": self.connector_type,
            "source_identity": self._source_identity(),
            "objects": discovered,
            "schema_hash": schema_columns_hash(schema_payload),
            "discovered_object_count": len(discovered),
        }

    def snapshot(
        self,
        options: dict[str, Any],
        progress: ProgressCallback | None = None,
        row_sink: RowSink | None = None,
    ) -> SnapshotCapture:
        connection = self._open()
        try:
            discovered = {item["name"]: item for item in self._discover_rows(connection)}
            connection.rollback()
        except Exception as exc:
            raise self._translate(exc) from exc
        if not discovered:
            raise ConnectorError(
                "NO_DISCOVERABLE_OBJECTS",
                "No selectable tables were found on the read-only endpoint.",
                422,
            )
        requested = options.get("objects")
        if requested is None:
            selected_names = sorted(discovered)
        else:
            if not isinstance(requested, list) or not all(
                isinstance(item, str) for item in requested
            ):
                raise ConnectorError(
                    "OBJECT_SELECTION_INVALID",
                    "Selected objects must be a list of discovered table names.",
                    422,
                )
            selected_names = []
            for name in requested:
                if name not in discovered:
                    raise ConnectorError(
                        "OBJECT_NOT_FOUND",
                        "A selected object is not a discovered catalog table.",
                        422,
                    )
                if name not in selected_names:
                    selected_names.append(name)
        if len(selected_names) > self._limits.max_tables:
            raise ConnectorError(
                "OBJECT_LIMIT_EXCEEDED",
                "More tables were selected than the approved snapshot limit.",
                413,
            )

        captures: list[ObjectCapture] = []
        consistency: dict[str, Any] = {
            "isolation": "REPEATABLE READ",
            "read_only": True,
        }
        try:
            connection.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            with connection.transaction():
                connection.execute("SET TRANSACTION READ ONLY")
                token_row = connection.execute(
                    "SELECT pg_current_snapshot()::text AS token, version() AS version"
                ).fetchone()
                consistency["consistency_token"] = token_row["token"]
                consistency["server_version"] = str(token_row["version"]).split(" on ")[0][:80]
                for index, name in enumerate(selected_names):
                    info = discovered[name]
                    column_names = [column["name"] for column in info["columns"]]
                    pk_columns = [col for col in info["primary_key"] if col in column_names]
                    order_columns = pk_columns + [
                        col for col in column_names if col not in pk_columns
                    ]
                    columns = info["columns"]
                    query = sql.SQL("SELECT {} FROM {}.{} ORDER BY {}").format(
                        sql.SQL(", ").join(sql.Identifier(col) for col in column_names),
                        sql.Identifier(info["schema"]),
                        sql.Identifier(info["table"]),
                        sql.SQL(", ").join(sql.Identifier(col) for col in order_columns),
                    )
                    cursor_name = f"p02_snapshot_{index}"
                    with connection.cursor(name=cursor_name) as cursor:
                        cursor.execute(query)

                        def rows() -> Iterator[dict[str, Any]]:
                            count = 0
                            while True:
                                batch = cursor.fetchmany(self._limits.chunk_rows)
                                if not batch:
                                    return
                                for record in batch:
                                    count += 1
                                    if count > self._limits.max_rows:
                                        raise ConnectorError(
                                            "ROW_LIMIT_EXCEEDED",
                                            "The table has more rows than the approved limit.",
                                            413,
                                        )
                                    yield {
                                        column_name: _json_safe(record[column_name])
                                        for column_name in column_names
                                    }

                        captures.append(
                            capture_rows(
                                object_name=name,
                                columns=columns,
                                rows=rows(),
                                preview_rows=self._limits.preview_rows,
                                chunk_rows=self._limits.chunk_rows,
                                progress=progress,
                                row_sink=row_sink,
                            )
                        )
        except ConnectorError:
            raise
        except Exception as exc:
            raise self._translate(exc) from exc
        return SnapshotCapture(
            source_identity=self._source_identity(),
            selected_objects=selected_names,
            objects=captures,
            consistency=consistency,
            schema_hash=combine_hashes(captures, "schema_hash"),
            content_hash=combine_hashes(captures, "content_hash"),
            row_count=sum(item.row_count for item in captures),
        )
