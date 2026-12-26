"""Build the committed synthetic P02 CSV/XLSX fixtures."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from tests.p02_helpers import write_xlsx  # noqa: E402

FIXTURE_DIR = REPO_ROOT / "backend" / "fixtures" / "p02"

CSV_CONTENT = (
    "account_id,name,created_on\n"
    "A01,Northwind Demo,2025-01-02\n"
    "A02,Bluewater Demo,2025-02-03\n"
    "A03,Contoso Demo,2025-03-04\n"
)


def main() -> int:
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    (FIXTURE_DIR / "synthetic_accounts_p02.csv").write_text(CSV_CONTENT, encoding="utf-8")
    write_xlsx(
        FIXTURE_DIR / "synthetic_accounts_p02.xlsx",
        [
            {
                "name": "Accounts",
                "rows": [
                    ["account_id", "name", "created_on"],
                    ["A01", "Northwind Demo", "2025-01-02"],
                    ["A02", "Bluewater Demo", "2025-02-03"],
                    ["A03", "Contoso Demo", "2025-03-04"],
                ],
            },
            {
                "name": "Notes",
                "rows": [["note_id", "text"], ["N01", "Synthetic note only"]],
            },
        ],
        use_shared=False,
    )
    print(f"Wrote fixtures to {FIXTURE_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
