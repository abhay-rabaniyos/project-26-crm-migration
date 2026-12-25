from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

import psycopg

from app.config import load_settings
from app.errors import MigrationError

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
MIGRATION_NAME_PATTERN = re.compile(r"^\d{4}_[a-z0-9_]+$")
ADVISORY_LOCK_KEY = "p26_schema_migrations"


def _load_migration_files(migrations_dir: Path) -> dict[str, tuple[str, str]]:
    if not migrations_dir.is_dir():
        raise MigrationError(f"Migrations directory does not exist: {migrations_dir}")
    migrations: dict[str, tuple[str, str]] = {}
    for path in sorted(migrations_dir.glob("*.sql")):
        version = path.stem
        if not MIGRATION_NAME_PATTERN.fullmatch(version):
            raise MigrationError(
                f"Invalid migration filename '{path.name}': expected NNNN_snake_case.sql"
            )
        if version in migrations:
            raise MigrationError(f"Duplicate migration version: {version}")
        sql = path.read_text(encoding="utf-8")
        checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()
        migrations[version] = (checksum, sql)
    if not migrations:
        raise MigrationError(f"No migration files found in {migrations_dir}")
    return migrations


def apply_migrations(
    database_url: str | None = None,
    migrations_dir: Path | None = None,
) -> list[dict[str, str]]:
    """Apply versioned SQL migrations once, in order.

    Reapplying the same files is a no-op. A changed checksum for an already
    applied migration, or an applied migration missing from the files, fails
    closed without changing the database.
    """
    url = database_url or load_settings().database_url
    if not url:
        raise MigrationError("DATABASE_URL is not configured")
    directory = migrations_dir or MIGRATIONS_DIR
    migrations = _load_migration_files(directory)

    connection = psycopg.connect(url, autocommit=True, connect_timeout=5)
    try:
        with connection.transaction():
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                (ADVISORY_LOCK_KEY,),
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY,
                    checksum TEXT NOT NULL,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )

        rows = connection.execute(
            "SELECT version, checksum FROM schema_migrations ORDER BY version"
        ).fetchall()
        applied = {row[0]: row[1] for row in rows}

        missing = sorted(set(applied) - set(migrations))
        if missing:
            raise MigrationError(
                "Database has applied migration(s) not present in the migration files: "
                + ", ".join(missing)
            )
        for version, (checksum, _sql) in sorted(migrations.items()):
            if version in applied and applied[version] != checksum:
                raise MigrationError(
                    f"Checksum mismatch for applied migration {version}: "
                    "refusing to reapply a changed migration"
                )

        report: list[dict[str, str]] = []
        for version, (checksum, sql) in sorted(migrations.items()):
            if version in applied:
                report.append(
                    {"version": version, "status": "skipped", "checksum": checksum}
                )
                continue
            with connection.transaction():
                connection.execute(sql)
                connection.execute(
                    "INSERT INTO schema_migrations (version, checksum) VALUES (%s, %s)",
                    (version, checksum),
                )
            report.append(
                {"version": version, "status": "applied", "checksum": checksum}
            )
        return report
    finally:
        connection.close()


def main() -> int:
    try:
        report = apply_migrations()
    except MigrationError as exc:
        print(f"migration error: {exc}", file=sys.stderr)
        return 1
    except psycopg.OperationalError as exc:
        print(f"database connection error: {exc}", file=sys.stderr)
        return 2
    for item in report:
        print(f"{item['status'].upper()} {item['version']} {item['checksum']}")
    print(f"migrations complete: {len(report)} file(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
