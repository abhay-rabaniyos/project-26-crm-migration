from __future__ import annotations

import csv
import hashlib
import json
import re
import subprocess
from pathlib import Path

EVIDENCE = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[4]
TESTED_COMMIT = "14fb010a823dd160eba31536e927dc854f40346c"
REPOMIX_PATH = EVIDENCE / "repomix" / "repomix-output.xml"
MANIFEST_PATH = EVIDENCE / "repomix" / "P08.1_REPOMIX_MANIFEST.csv"
SUMMARY_PATH = EVIDENCE / "repomix" / "P08.1_REPOMIX_SUMMARY.json"

INCLUDE_PATTERNS = [
    "README.md",
    "backend/**",
    "frontend/src/**",
    "frontend/index.html",
    "frontend/package.json",
    "frontend/tsconfig.json",
    "frontend/vite.config.ts",
    "ui_test_samples/**",
]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def rationale(path: str, included: bool) -> str:
    if included:
        return "included: bounded application source, test, fixture or instruction context"
    if path == ".env.example":
        return (
            "excluded: local environment template with placeholders only; "
            "verified separately by SHA-256 and never committed with values"
        )
    if path.startswith("docs/"):
        return "excluded: phase documentation and evidence outside the code snapshot"
    if path.startswith(("P001/", "md_files/")):
        return "excluded: local instruction or historical input folder"
    if path.endswith(".xlsx"):
        return "excluded: binary XLSX fixture; reviewed separately by SHA-256"
    if path == "frontend/package-lock.json":
        return "excluded: default lockfile exclusion; verified separately"
    if path.endswith(".pdf"):
        return "excluded: binary guide PDF"
    if path.endswith(".env") or "/.env" in path:
        return "excluded: local environment file"
    if path == "repomix-output.xml":
        return "excluded: historical Repomix snapshot"
    return "excluded: outside the bounded sanitized snapshot or default ignore"


def main() -> None:
    repomix_text = REPOMIX_PATH.read_text(encoding="utf-8")
    repomix_paths = set(re.findall(r'<file path="([^"]+)"', repomix_text))
    repomix_hash = sha256_bytes(REPOMIX_PATH.read_bytes())
    tree = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-tree", "-r", TESTED_COMMIT],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    entries = []
    for line in tree:
        meta, path = line.split("\t", 1)
        mode, object_type, blob_sha = meta.split()
        if object_type != "blob":
            continue
        data = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "cat-file", "blob", blob_sha],
            check=True,
            capture_output=True,
        ).stdout
        included = path in repomix_paths
        entries.append(
            {
                "repo_path": path,
                "git_mode": mode,
                "git_blob_sha1": blob_sha,
                "bytes": len(data),
                "sha256": sha256_bytes(data),
                "repomix_included": str(included).lower(),
                "rationale": rationale(path, included),
                "tested_commit": TESTED_COMMIT,
            }
        )
    with MANIFEST_PATH.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(entries[0].keys()))
        writer.writeheader()
        writer.writerows(entries)
    tracked = {entry["repo_path"] for entry in entries}
    summary = {
        "tested_commit": TESTED_COMMIT,
        "repomix_file": REPOMIX_PATH.relative_to(REPO_ROOT).as_posix(),
        "repomix_sha256": repomix_hash,
        "repomix_bytes": REPOMIX_PATH.stat().st_size,
        "tracked_files_at_commit": len(entries),
        "repomix_included_files": len(repomix_paths),
        "repomix_paths_not_in_commit": sorted(repomix_paths - tracked),
        "path_missing_from_included_repo_entries": sorted(
            {
                entry["repo_path"]
                for entry in entries
                if entry["repomix_included"] == "true"
            }
            - repomix_paths
        ),
        "excluded_files": sorted(
            entry["repo_path"]
            for entry in entries
            if entry["repomix_included"] == "false"
        ),
        "security_excluded_files": [
            ".env.example",
            "backend/fixtures/p02/synthetic_accounts_p02.xlsx",
            "frontend/package-lock.json",
            "project_guide/CRM_Migration_Mapping_Intelligence_Guide.pdf",
        ],
        "include_patterns": INCLUDE_PATTERNS,
        "exclude_patterns": [
            "repomix-output.xml",
            "frontend/node_modules/**",
            "frontend/dist/**",
            "backend/.venv/**",
            "**/__pycache__/**",
            "**/.pytest_cache/**",
            "**/.env",
            "**/*.pyc",
            "docs/**",
            "P001/**",
            "md_files/**",
            "temporal/**",
        ],
    }
    SUMMARY_PATH.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
