"""Print live fixture IDs for the P08.1 negative API checks.

Reads the local dev database and picks the latest READY_FOR_APPROVAL
simulation in the demo project that has a recorded signoff and an export.
Output: PROJECT SIMULATION EXPORT PACKAGE_SHA256 on one line.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
import psycopg

PROJECT = "20000000-0000-4000-8000-000000000001"


def main() -> int:
    load_dotenv(Path(__file__).resolve().parents[4] / ".env")
    url = os.environ.get("DATABASE_URL")
    if not url:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 1
    with psycopg.connect(url) as conn:
        row = conn.execute(
            """
            SELECT r.id, e.id, r.package_sha256
            FROM simulation_runs r
            JOIN simulation_signoffs s ON s.simulation_id = r.id
            JOIN simulation_exports e ON e.simulation_id = r.id
            WHERE r.project_id = %s
              AND r.status = 'READY_FOR_APPROVAL'
              AND s.decision = 'APPROVED'
            ORDER BY e.created_at DESC, r.created_at DESC
            LIMIT 1
            """,
            (PROJECT,),
        ).fetchone()
    if row is None:
        print("No signed-off simulation with an export was found.", file=sys.stderr)
        return 1
    print(PROJECT, row[0], row[1], row[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
