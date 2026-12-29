"""Seed synthetic CRM and academic fixtures into the local development database.

Uses the accepted P02/P03/P04 API helpers from the existing P08 test module so the
data shape matches the synthetic fixtures. Creates connections, snapshots, schema
snapshots, mapping versions and reviewer mapping approvals only. Identity registries,
relationship plans, transformation runs and simulations are then created through the
running application UI during the P08.1 browser walkthrough.

Run from the repository root with backend/.venv python, env loaded from .env.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tests"))

# Load .env before importing the app.
for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    if line and not line.startswith("#") and "=" in line:
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())

import pytest  # noqa: E402

from test_p08_simulation import (  # noqa: E402
    ACADEMIC_DISPOSITIONS,
    CRM_DISPOSITIONS,
    P03_FIXTURES,
    P08_FIXTURES,
    ALPHA_PROJECT,
    _approve_mapping,
    _build_mapping,
    _combined_source,
    _edit_mapping,
    _enable,
    _insert_target,
)

database_url = os.environ["DATABASE_URL"]
monkeypatch = pytest.MonkeyPatch()
_enable(monkeypatch, database_url)


def seed(domain: str, suffix: str, *, fixture_dir: Path | None = None, overrides=None) -> dict:
    if domain == "crm":
        files = [
            (f"ui-{suffix}-accounts", fixture_dir or P08_FIXTURES, "crm_source_accounts.csv"),
            (f"ui-{suffix}-contacts", fixture_dir or P08_FIXTURES, "crm_source_contacts.csv"),
        ]
        dispositions = CRM_DISPOSITIONS
    else:
        files = [
            (f"ui-{suffix}-students", fixture_dir or P08_FIXTURES, "academic_source_students.csv"),
            (f"ui-{suffix}-enrolments", fixture_dir or P08_FIXTURES, "academic_source_enrolments.csv"),
        ]
        dispositions = ACADEMIC_DISPOSITIONS
    source = _combined_source(monkeypatch, database_url, files=files, overrides=overrides)
    target = _insert_target(database_url, domain, f"ui-{suffix}")
    version_v1 = _build_mapping(ALPHA_PROJECT, source["schema_snapshot_id"], target["id"])
    version, _ = _edit_mapping(ALPHA_PROJECT, version_v1, dispositions)
    _approve_mapping(ALPHA_PROJECT, version["id"], version["artifact_sha256"])
    return {
        "domain": domain,
        "suffix": suffix,
        "project_id": ALPHA_PROJECT,
        "mapping_version_id": version["id"],
        "mapping_artifact_sha256": version["artifact_sha256"],
        "source_snapshot_id": source["snapshot_id"],
        "source_schema_snapshot_id": source["schema_snapshot_id"],
        "target_schema_snapshot_id": target["id"],
        "source_objects": sorted(
            {str(row[0]) for row in source["rows"]}
        ),
    }


out = {}
out["crm_valid"] = seed("crm", "valid-1")
out["crm_invalid"] = seed(
    "crm",
    "invalid-1",
    overrides={
        "crm_source_contacts": [
            {
                "contact_id": "C01",
                "account_id": "A01",
                "email": "alpha@example.test",
                "created_on": "not-a-date",
            },
            {
                "contact_id": "C02",
                "account_id": "A02",
                "email": "beta@example.test",
                "created_on": "2025-03-02",
            },
        ]
    },
)
out["academic_blocked"] = seed(
    "academic", "blocked-1", fixture_dir=P03_FIXTURES
)

output = ROOT / "docs" / "phase-evidence" / "P08.1" / "seed_fixture_ids.json"
output.write_text(json.dumps(out, indent=2), encoding="utf-8")
print(json.dumps(out, indent=2))
