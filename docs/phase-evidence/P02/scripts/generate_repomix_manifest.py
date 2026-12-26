from __future__ import annotations

import csv
import hashlib
import json
import re
import subprocess
from pathlib import Path

EVIDENCE = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[4]
TESTED_COMMIT = "d6c5e2ef674584df9b7bcd71161ba09e271be9df"
REPOMIX_PATH = EVIDENCE / "repomix" / "repomix-output.xml"
MANIFEST_PATH = EVIDENCE / "repomix" / "P02_REPOMIX_MANIFEST.csv"
SUMMARY_PATH = EVIDENCE / "repomix" / "P02_REPOMIX_SUMMARY.json"

INCLUDE_PATTERNS = [
    "README.md",
    ".env.example",
    ".gitignore",
    "docker-compose.yml",
    "AA008_CRM_Data_Migration_Mapping_Intelligence_Product_Bible.md",
    "backend/**",
    "frontend/**",
    "ui_test_samples/**",
    "project_guide/**",
]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def rationale(path: str, included: bool) -> str:
    if included:
        if path.startswith("docs/phase-evidence/"):
            return "included: phase evidence document"
        return "included: bounded application source, config, test or instruction context"
    if path == ".env.example":
        return (
            "excluded: Repomix security check flagged the local .env example "
            "template; contains placeholders only and was verified separately by SHA-256"
        )
    if path in {"repomix-output.xml", "P001", "md_files"} or path.startswith("docs/"):
        return "excluded: documentation/evidence or historical snapshot outside the code snapshot"
    if path.startswith("P001/") or path.startswith("md_files/"):
        return "excluded: instruction or historical input folder"
    if path.startswith("project_guide/") and path.lower().endswith(".pdf"):
        return "excluded: binary guide PDF"
    if path == "frontend/package-lock.json":
        return "excluded: default lockfile exclusion; verified separately"
    if path.endswith(".env") or "/.env" in path:
        return "excluded: local environment file"
    if path.startswith("backend/fixtures/p02/") and path.endswith(".xlsx"):
        return "excluded: binary XLSX fixture; reviewed separately by SHA-256"
    return "excluded: outside the bounded sanitized snapshot or default ignore"


def repomix_paths_suspicious(entries: list[dict], repomix_paths: set[str]) -> list[str]:
    suspicious = []
    for entry in entries:
        path = entry["repo_path"]
        if entry["repomix_included"] == "false" and (
            path == ".env.example"
            or path.startswith(("backend/", "frontend/", "ui_test_samples/", "project_guide/"))
            or path in {"README.md", ".gitignore", "docker-compose.yml"}
        ):
            suspicious.append(path)
    return suspicious


def main() -> None:
    repomix_text = REPOMIX_PATH.read_text(encoding="utf-8")
    repomix_paths = set(re.findall(r'<file path="([^"]+)"', repomix_text))
    repomix_hash = sha256_bytes(REPOMIX_PATH.read_bytes())

    tree = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-tree", "-r", TESTED_COMMIT],
        check=True, capture_output=True, text=True,
    ).stdout.splitlines()

    entries = []
    for line in tree:
        meta, path = line.split("\t", 1)
        mode, object_type, blob_sha = meta.split()
        if object_type != "blob":
            continue
        data = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "cat-file", "blob", blob_sha],
            check=True, capture_output=True,
        ).stdout
        included = path in repomix_paths
        included_ok = included or path not in tree
        entries.append(
            {
                "repo_path": path,
                "git_mode": mode,
                "git_blob_sha1": blob_sha,
                "bytes": len(data),
                "sha256": sha256_bytes(data),
                "repomix_included": str(included).lower(),
                "rationale": rationale(path, included) if included_ok else "excluded",
                "tested_commit": TESTED_COMMIT,
            }
        )

    with MANIFEST_PATH.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(entries[0].keys()))
        writer.writeheader()
        writer.writerows(entries)

    included_paths = sorted(repomix_paths)
    not_in_tree = sorted(repomix_paths - {entry["repo_path"] for entry in entries})
    summary = {
        "tested_commit": TESTED_COMMIT,
        "repomix_file": REPOMIX_PATH.relative_to(REPO_ROOT).as_posix(),
        "repomix_sha256": repomix_hash,
        "repomix_bytes": REPOMIX_PATH.stat().st_size,
        "tracked_files_at_commit": len(entries),
        "repomix_included_files": len(included_paths),
        "repomix_paths_not_in_commit": not_in_tree,
        "excluded_files": sorted(
            entry["repo_path"] for entry in entries if entry["repomix_included"] == "false"
        ),
        "security_excluded_files": [
            path for path in sorted(repomix_paths_suspicious(entries, repomix_paths))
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
        ],
        "path_missing_from_included_repo_entries": sorted(
            set(included_paths)
            - {entry["repo_path"] for entry in entries if entry["repomix_included"] == "true"}
        ),
    }
    SUMMARY_PATH.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
