"""Synthetic P02 fixture builders for tests and local walkthroughs."""

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

CFB_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def column_letter(index: int) -> str:
    letters = ""
    value = index + 1
    while value:
        value, remainder = divmod(value - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _cell_xml(
    row_index: int,
    col_index: int,
    value: object,
    *,
    use_shared: bool,
    shared_index: dict[str, int],
    formula: bool = False,
) -> str:
    ref = f"{column_letter(col_index)}{row_index + 1}"
    text = "" if value is None else str(value)
    formula_xml = "<f>1+1</f>" if formula else ""
    if use_shared and not isinstance(value, (int, float)) or use_shared and formula:
        if text not in shared_index:
            shared_index[text] = len(shared_index)
        return (
            f'<c r="{ref}" t="s">{formula_xml}'
            f'<v>{shared_index[text]}</v></c>'
        )
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f'<c r="{ref}" t="n">{formula_xml}<v>{value}</v></c>'
    return (
        f'<c r="{ref}" t="inlineStr">{formula_xml}'
        f"<is><t>{escape(text)}</t></is></c>"
    )


def write_xlsx(
    path: Path,
    sheets: list[dict],
    *,
    use_shared: bool = False,
    macro_entry: bool = False,
    encrypted_marker: bool = False,
    corrupt_sheet: bool = False,
    extra_entries: dict[str, bytes] | None = None,
) -> Path:
    """Write a minimal OOXML workbook with test-controlled features.

    Each sheet dict: {"name": str, "rows": list[list[object]], "hidden": bool,
    "formula_cell": (row_index, col_index) optional}.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    shared_index: dict[str, int] = {}
    sheet_xml: dict[str, str] = {}
    for sheet in sheets:
        rows_xml = []
        formula_cell = sheet.get("formula_cell")
        for row_index, row in enumerate(sheet.get("rows", [])):
            cells = []
            for col_index, value in enumerate(row):
                is_formula = formula_cell == (row_index, col_index)
                cells.append(
                    _cell_xml(
                        row_index,
                        col_index,
                        value,
                        use_shared=use_shared,
                        shared_index=shared_index,
                        formula=is_formula,
                    )
                )
            rows_xml.append(f'<row r="{row_index + 1}">{"".join(cells)}</row>')
        sheet_xml[sheet["name"]] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f'<sheetData>{"".join(rows_xml)}</sheetData></worksheet>'
        )

    workbook_sheets = []
    rels = []
    overrides = []
    for index, sheet in enumerate(sheets, start=1):
        state = ' state="hidden"' if sheet.get("hidden") else ""
        workbook_sheets.append(
            f'<sheet name="{escape(sheet["name"])}" sheetId="{index}"'
            f' r:id="rId{index}"{state}/>'
        )
        rels.append(
            f'<Relationship Id="rId{index}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{index}.xml"/>'
        )
        overrides.append(
            f'<Override PartName="/xl/worksheets/sheet{index}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        + "".join(overrides)
        + (
            '<Override PartName="/xl/sharedStrings.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
            if use_shared
            else ""
        )
        + "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>'
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets>{"".join(workbook_sheets)}</sheets></workbook>'
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(rels)
        + (
            '<Relationship Id="rIdShared" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" '
            'Target="sharedStrings.xml"/>'
            if use_shared
            else ""
        )
        + "</Relationships>"
    )

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        for index, sheet in enumerate(sheets, start=1):
            payload = sheet_xml[sheet["name"]]
            if corrupt_sheet and index == 1:
                payload = payload[:-25]
            archive.writestr(f"xl/worksheets/sheet{index}.xml", payload)
        if use_shared:
            items = "".join(
                f"<si><t>{escape(text)}</t></si>"
                for text, _index in sorted(shared_index.items(), key=lambda item: item[1])
            )
            archive.writestr(
                "xl/sharedStrings.xml",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f"{items}</sst>",
            )
        if macro_entry:
            archive.writestr("xl/vbaProject.bin", b"not-a-real-macro")
        if encrypted_marker:
            archive.writestr("EncryptionInfo", b"\x04\x00\x04\x00")
            archive.writestr("EncryptedPackage", b"encrypted")
        for name, data in (extra_entries or {}).items():
            archive.writestr(name, data)
    return path


def write_cfb_encrypted(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(CFB_MAGIC + b"\x00" * 512)
    return path
