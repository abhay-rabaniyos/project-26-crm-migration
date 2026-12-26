from __future__ import annotations

import csv
import hashlib
from pathlib import Path

EVIDENCE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[4]
SKIP_NAMES = {"P02_EVIDENCE_MANIFEST.csv", "SHA256SUMS"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def classify(relative: Path) -> str:
    name = relative.name
    if relative.parts[0] == "logs":
        return "log"
    if relative.parts[0] == "source":
        return "source_pointer"
    if relative.parts[0] == "scripts":
        return "script"
    if relative.parts[0] == "validation":
        return "evidence"
    if relative.parts[0] == "repomix":
        return "repomix"
    if relative.parts[0] == "ui":
        return "ui_evidence"
    if name.endswith(".csv"):
        return "evidence"
    if name.endswith(".md"):
        return "evidence"
    return "evidence"


def main() -> None:
    entries = []
    for path in sorted(EVIDENCE_ROOT.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(EVIDENCE_ROOT)
        if path.name in SKIP_NAMES:
            continue
        repo_relative = path.relative_to(REPO_ROOT).as_posix()
        entries.append(
            {
                "evidence_path": repo_relative,
                "bytes": path.stat().st_size,
                "sha256": sha256(path),
                "classification": classify(relative),
            }
        )

    manifest_path = EVIDENCE_ROOT / "P02_EVIDENCE_MANIFEST.csv"
    with manifest_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["evidence_path", "bytes", "sha256", "classification"],
        )
        writer.writeheader()
        writer.writerows(entries)

    sums_path = EVIDENCE_ROOT / "SHA256SUMS"
    with sums_path.open("w", encoding="utf-8", newline="\n") as handle:
        for entry in entries:
            handle.write(f"{entry['sha256']}  {entry['evidence_path']}\n")
        handle.write(
            f"{sha256(manifest_path)}  "
            f"{manifest_path.relative_to(REPO_ROOT).as_posix()}\n"
        )
    print(f"manifest entries: {len(entries)}")


if __name__ == "__main__":
    main()
