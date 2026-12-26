"""P02-W01/W04 XLSX read adapter using bounded standard-library OOXML parsing.

One worksheet is selected explicitly. Formulas, macros, encrypted workbooks and
archive bombs are rejected. Cell values are read as inert text; nothing is
evaluated.
"""

from __future__ import annotations

import hashlib
import os
import posixpath
import zipfile
from typing import Any, Iterator
from xml.etree import ElementTree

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
from app.connectors.csv_adapter import _validate_header
from app.connectors.safety import ConnectorError, load_limits, resolve_fixture_path

_CFB_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _file_sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _column_index(reference: str) -> int:
    letters = "".join(ch for ch in reference if ch.isalpha()).upper()
    if not letters:
        return 0
    index = 0
    for ch in letters:
        index = index * 26 + (ord(ch) - ord("A") + 1)
    return index - 1


class XlsxReadAdapter(ReadAdapter):
    connector_type = "XLSX"

    def __init__(self, config: dict[str, Any], secret_ref: str | None = None) -> None:
        self._fixture = config.get("fixture")
        self._path = resolve_fixture_path(self._fixture)
        self._limits = load_limits()

    def _open_archive(self) -> zipfile.ZipFile:
        size = os.path.getsize(self._path)
        if size == 0:
            raise ConnectorError("EMPTY_FILE", "The file is empty.", 422)
        if size > self._limits.max_file_bytes:
            raise ConnectorError(
                "FILE_TOO_LARGE",
                "The file exceeds the approved maximum size.",
                413,
            )
        with open(self._path, "rb") as handle:
            magic = handle.read(8)
        if magic == _CFB_MAGIC:
            raise ConnectorError(
                "ENCRYPTED_FILE",
                "Password-protected or legacy binary workbooks are not allowed.",
                422,
            )
        if str(self._fixture).lower().endswith(".xlsm"):
            raise ConnectorError(
                "MACRO_NOT_ALLOWED",
                "Macro-enabled workbooks are not allowed.",
                422,
            )
        try:
            archive = zipfile.ZipFile(self._path)
        except zipfile.BadZipFile as exc:
            raise ConnectorError(
                "CORRUPT_FILE",
                "The workbook is not a valid XLSX archive.",
                422,
            ) from exc

        try:
            infos = archive.infolist()
            if len(infos) > self._limits.max_zip_entries:
                raise ConnectorError(
                    "ARCHIVE_BOMB",
                    "The workbook archive has too many entries.",
                    422,
                )
            total_uncompressed = 0
            for info in infos:
                name = info.filename
                if name.startswith("/") or ".." in name.split("/") or "\\" in name:
                    raise ConnectorError(
                        "ARCHIVE_BOMB",
                        "The workbook archive contains an unsafe path.",
                        422,
                    )
                total_uncompressed += info.file_size
                if total_uncompressed > self._limits.max_uncompressed_bytes:
                    raise ConnectorError(
                        "ARCHIVE_BOMB",
                        "The workbook uncompressed size exceeds the approved limit.",
                        422,
                    )
                if info.file_size > 0 and size > 0:
                    ratio = total_uncompressed / max(size, 1)
                    if ratio > self._limits.max_compression_ratio and info.file_size > 1024 * 1024:
                        raise ConnectorError(
                            "ARCHIVE_BOMB",
                            "The workbook compression ratio exceeds the approved limit.",
                            422,
                        )
                lowered = name.lower()
                if lowered in {"encryptioninfo", "encryptedpackage"}:
                    raise ConnectorError(
                        "ENCRYPTED_FILE",
                        "Encrypted workbooks are not allowed.",
                        422,
                    )
                if lowered.endswith("vbaproject.bin") or "vbadata" in lowered:
                    raise ConnectorError(
                        "MACRO_NOT_ALLOWED",
                        "Macros are not allowed in workbooks.",
                        422,
                    )
            names = set(archive.namelist())
            if "xl/workbook.xml" not in names:
                raise ConnectorError(
                    "CORRUPT_FILE",
                    "The workbook is missing its workbook definition.",
                    422,
                )
        except ConnectorError:
            archive.close()
            raise
        return archive

    def _read_xml(self, archive: zipfile.ZipFile, name: str) -> ElementTree.Element:
        try:
            with archive.open(name) as handle:
                return ElementTree.parse(handle).getroot()
        except KeyError as exc:
            raise ConnectorError(
                "CORRUPT_FILE",
                "The workbook is missing a required part.",
                422,
            ) from exc
        except ElementTree.ParseError as exc:
            raise ConnectorError(
                "CORRUPT_FILE",
                "The workbook contains invalid XML.",
                422,
            ) from exc

    def _sheets(self, archive: zipfile.ZipFile) -> dict[str, dict[str, Any]]:
        workbook = self._read_xml(archive, "xl/workbook.xml")
        rels_name = "xl/_rels/workbook.xml.rels"
        targets: dict[str, str] = {}
        if rels_name in archive.namelist():
            rels = self._read_xml(archive, rels_name)
            for element in rels.iter():
                if _local(element.tag) == "Relationship":
                    rel_id = element.get("Id")
                    target = element.get("Target")
                    if rel_id and target:
                        targets[rel_id] = target
        sheets: dict[str, dict[str, Any]] = {}
        for element in workbook.iter():
            if _local(element.tag) != "sheet":
                continue
            name = element.get("name")
            state = (element.get("state") or "visible").lower()
            rel_id = None
            for key, value in element.attrib.items():
                if _local(key) == "id":
                    rel_id = value
            if not name or not rel_id or rel_id not in targets:
                continue
            target = targets[rel_id].lstrip("/")
            if target.startswith("xl/"):
                part = posixpath.normpath(target)
            else:
                part = posixpath.normpath(posixpath.join("xl", target))
            if not part.startswith("xl/"):
                raise ConnectorError(
                    "CORRUPT_FILE",
                    "The workbook defines a worksheet outside the approved package.",
                    422,
                )
            sheets[name] = {"part": part, "state": state}
        if not sheets:
            raise ConnectorError("CORRUPT_FILE", "The workbook has no worksheets.", 422)
        return sheets

    def _shared_strings(self, archive: zipfile.ZipFile) -> list[str]:
        if "xl/sharedStrings.xml" not in archive.namelist():
            return []
        root = self._read_xml(archive, "xl/sharedStrings.xml")
        strings: list[str] = []
        for element in root:
            if _local(element.tag) != "si":
                continue
            text_parts = [
                node.text or "" for node in element.iter() if _local(node.tag) == "t"
            ]
            strings.append("".join(text_parts))
            if len(strings) > 500_000:
                raise ConnectorError(
                    "ARCHIVE_BOMB",
                    "The workbook shared string table exceeds the approved limit.",
                    422,
                )
        return strings

    def _select_sheet(self, archive: zipfile.ZipFile, worksheet: Any) -> tuple[str, str]:
        if not isinstance(worksheet, str) or not worksheet.strip():
            raise ConnectorError(
                "WORKSHEET_REQUIRED",
                "Select exactly one worksheet by name.",
                422,
            )
        sheets = self._sheets(archive)
        selected = sheets.get(worksheet)
        if selected is None:
            raise ConnectorError(
                "WORKSHEET_NOT_FOUND",
                "The selected worksheet does not exist in the workbook.",
                422,
            )
        if selected["state"] != "visible":
            raise ConnectorError(
                "WORKSHEET_NOT_SELECTABLE",
                "Hidden worksheets cannot be selected.",
                422,
            )
        return worksheet, selected["part"]

    def _iter_rows(
        self, archive: zipfile.ZipFile, part: str
    ) -> Iterator[list[str]]:
        """Stream worksheet rows, rejecting any formula element."""
        shared = self._shared_strings(archive)
        try:
            with archive.open(part) as handle:
                context = ElementTree.iterparse(handle, events=("end",))
                current_cells: dict[int, str] = {}
                max_index = -1
                for _event, element in context:
                    tag = _local(element.tag)
                    if tag == "f":
                        raise ConnectorError(
                            "FORMULA_NOT_ALLOWED",
                            "The selected worksheet contains a formula.",
                            422,
                        )
                    if tag == "c":
                        cell_type = element.get("t") or "n"
                        reference = element.get("r") or ""
                        column_index = _column_index(reference)
                        if len(reference) and column_index < 0:
                            column_index = max_index + 1
                        p02_marker = element.get("cm")
                        if p02_marker is not None:
                            raise ConnectorError(
                                "FORMULA_NOT_ALLOWED",
                                "The selected worksheet references cell metadata that is not allowed.",
                                422,
                            )
                        text = ""
                        if cell_type == "inlineStr":
                            text = "".join(
                                node.text or ""
                                for node in element.iter()
                                if _local(node.tag) == "t"
                            )
                        else:
                            values = [
                                node.text or ""
                                for node in element
                                if _local(node.tag) == "v"
                            ]
                            raw = values[0] if values else ""
                            if cell_type == "s":
                                try:
                                    text = shared[int(raw)]
                                except (ValueError, IndexError) as exc:
                                    raise ConnectorError(
                                        "CORRUPT_FILE",
                                        "The workbook has an invalid shared string reference.",
                                        422,
                                    ) from exc
                            elif cell_type == "b":
                                text = "TRUE" if raw == "1" else "FALSE"
                            elif cell_type == "e":
                                raise ConnectorError(
                                    "FORMULA_NOT_ALLOWED",
                                    "The selected worksheet contains an error or formula result.",
                                    422,
                                )
                            else:
                                text = raw
                        if len(text) > self._limits.max_cell_chars:
                            raise ConnectorError(
                                "CELL_TOO_LARGE",
                                "A cell value exceeds the approved cell limit.",
                                422,
                            )
                        current_cells[column_index] = text
                        max_index = max(max_index, column_index)
                    elif tag == "row":
                        if not current_cells:
                            current_cells = {}
                            max_index = -1
                            continue
                        width = max_index + 1
                        if width > self._limits.max_columns:
                            raise ConnectorError(
                                "COLUMN_LIMIT_EXCEEDED",
                                "The worksheet has more columns than the approved limit.",
                                422,
                            )
                        yield [current_cells.get(i, "") for i in range(width)]
                        current_cells = {}
                        max_index = -1
                        element.clear()
        except ConnectorError:
            raise
        except ElementTree.ParseError as exc:
            raise ConnectorError(
                "CORRUPT_FILE",
                "The worksheet contains invalid XML.",
                422,
            ) from exc
        except (KeyError, zipfile.BadZipFile) as exc:
            raise ConnectorError(
                "CORRUPT_FILE",
                "The workbook worksheet could not be read.",
                422,
            ) from exc

    def _header_and_rows(self, worksheet: Any):
        archive = self._open_archive()
        try:
            sheet_name, part = self._select_sheet(archive, worksheet)
            rows = self._iter_rows(archive, part)
            try:
                header = next(rows)
            except StopIteration as exc:
                raise ConnectorError(
                    "EMPTY_FILE",
                    "The selected worksheet has no header row.",
                    422,
                ) from exc
            columns = _validate_header(header, self._limits)
            names = [column["name"] for column in columns]

            def data_rows() -> Iterator[dict[str, Any]]:
                count = 0
                for raw in rows:
                    if len(raw) < len(names):
                        raw = raw + [""] * (len(names) - len(raw))
                    if len(raw) > len(names):
                        if any(value.strip() for value in raw[len(names):]):
                            raise ConnectorError(
                                "CORRUPT_FILE",
                                "A worksheet row has unexpected extra values.",
                                422,
                            )
                        raw = raw[: len(names)]
                    count += 1
                    if count > self._limits.max_rows:
                        raise ConnectorError(
                            "ROW_LIMIT_EXCEEDED",
                            "The worksheet has more rows than the approved limit.",
                            413,
                        )
                    yield {
                        name: value
                        for name, value in zip(names, raw)
                    }

            return archive, sheet_name, columns, data_rows
        except ConnectorError:
            archive.close()
            raise

    def test_connection(self) -> dict[str, Any]:
        archive = self._open_archive()
        try:
            sheets = self._sheets(archive)
            self._shared_strings(archive)
        finally:
            archive.close()
        visible = sorted(name for name, info in sheets.items() if info["state"] == "visible")
        return {
            "connector_type": self.connector_type,
            "status": "ok",
            "read_only": True,
            "endpoint_label": f"fixture:{self._fixture}",
            "tls_mode": "not_applicable",
            "detail": "Synthetic XLSX fixture is readable; formulas, macros and encryption are rejected.",
            "worksheets": visible,
        }

    def discover(self, objects: list[str] | None = None) -> dict[str, Any]:
        worksheet = objects[0] if objects else None
        archive, sheet_name, columns, _ = self._header_and_rows(worksheet)
        archive.close()
        return {
            "connector_type": self.connector_type,
            "source_identity": {
                "connector_type": self.connector_type,
                "fixture": self._fixture,
                "worksheet": sheet_name,
                "file_sha256": _file_sha256(self._path),
            },
            "objects": [
                {
                    "name": sheet_name,
                    "schema": None,
                    "table": sheet_name,
                    "columns": columns,
                    "primary_key": [],
                }
            ],
            "schema_hash": schema_columns_hash(columns),
            "discovered_object_count": 1,
        }

    def snapshot(
        self,
        options: dict[str, Any],
        progress: ProgressCallback | None = None,
        row_sink: RowSink | None = None,
    ) -> SnapshotCapture:
        worksheet = options.get("worksheet")
        archive, sheet_name, columns, data_rows = self._header_and_rows(worksheet)
        try:
            capture: ObjectCapture = capture_rows(
                object_name=sheet_name,
                columns=columns,
                rows=data_rows(),
                preview_rows=self._limits.preview_rows,
                chunk_rows=self._limits.chunk_rows,
                progress=progress,
                row_sink=row_sink,
            )
        except ConnectorError:
            raise
        except Exception as exc:
            raise ConnectorError(
                "CORRUPT_FILE",
                "The worksheet could not be processed.",
                422,
            ) from exc
        finally:
            archive.close()
        objects = [capture]
        return SnapshotCapture(
            source_identity={
                "connector_type": self.connector_type,
                "fixture": self._fixture,
                "worksheet": sheet_name,
                "file_sha256": _file_sha256(self._path),
            },
            selected_objects=[sheet_name],
            objects=objects,
            consistency={"isolation": "file_read", "read_only": True},
            schema_hash=combine_hashes(objects, "schema_hash"),
            content_hash=combine_hashes(objects, "content_hash"),
            row_count=sum(item.row_count for item in objects),
        )
