"""P02-W01/W04 CSV read adapter with bounded streaming ingestion."""

from __future__ import annotations

import csv
import hashlib
import os
from typing import Any, Iterator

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
    resolve_fixture_path,
    sanitize_error_message,
)


def _file_sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_header(header: list[str], limits) -> list[dict[str, Any]]:
    if not header:
        raise ConnectorError("INVALID_HEADER", "The file has no header row.", 422)
    if len(header) > limits.max_columns:
        raise ConnectorError(
            "COLUMN_LIMIT_EXCEEDED",
            "The file has more columns than the approved limit.",
            422,
        )
    names: list[str] = []
    seen: set[str] = set()
    for raw in header:
        name = raw.strip()
        if not name:
            raise ConnectorError("INVALID_HEADER", "The file has a blank column header.", 422)
        if len(name) > limits.max_cell_chars:
            raise ConnectorError("CELL_TOO_LARGE", "A header value exceeds the cell limit.", 422)
        folded = name.casefold()
        if folded in seen:
            raise ConnectorError(
                "DUPLICATE_HEADER",
                "The file has duplicate column headers.",
                422,
            )
        seen.add(folded)
        names.append(name)
    return [
        {"name": name, "type": "text", "nullable": True, "primary_key": False}
        for name in names
    ]


class CsvReadAdapter(ReadAdapter):
    connector_type = "CSV"

    def __init__(self, config: dict[str, Any], secret_ref: str | None = None) -> None:
        self._fixture = config.get("fixture")
        self._path = resolve_fixture_path(self._fixture)
        self._limits = load_limits()

    def _check_file(self) -> None:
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
            sample = handle.read(4096)
        if b"\x00" in sample:
            raise ConnectorError(
                "CORRUPT_FILE",
                "The file contains binary content that is not valid CSV.",
                422,
            )

    def _rows(self) -> Iterator[list[str]]:
        try:
            with open(self._path, "r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.reader(handle)
                for raw in reader:
                    if not raw:
                        continue
                    yield raw
        except UnicodeDecodeError as exc:
            raise ConnectorError(
                "CORRUPT_FILE",
                "The file is not valid UTF-8 text.",
                422,
            ) from exc
        except csv.Error as exc:
            raise ConnectorError(
                "CORRUPT_FILE",
                "The CSV file could not be parsed.",
                422,
            ) from exc
        except OSError as exc:
            raise ConnectorError(
                "FIXTURE_UNREADABLE",
                "The approved fixture file could not be read.",
                422,
            ) from exc

    def _columns_and_rows(self):
        iterator = self._rows()
        try:
            header = next(iterator)
        except StopIteration as exc:
            raise ConnectorError("EMPTY_FILE", "The file has no header row.", 422) from exc
        columns = _validate_header(header, self._limits)
        names = [column["name"] for column in columns]

        def data_rows() -> Iterator[dict[str, Any]]:
            count = 0
            for raw in iterator:
                if len(raw) != len(names):
                    raise ConnectorError(
                        "CORRUPT_FILE",
                        "A CSV row does not match the header column count.",
                        422,
                    )
                count += 1
                if count > self._limits.max_rows:
                    raise ConnectorError(
                        "ROW_LIMIT_EXCEEDED",
                        "The file has more rows than the approved limit.",
                        413,
                    )
                row: dict[str, Any] = {}
                for name, value in zip(names, raw):
                    if "\x00" in value:
                        raise ConnectorError(
                            "CORRUPT_FILE",
                            "A cell contains a NUL character.",
                            422,
                        )
                    if len(value) > self._limits.max_cell_chars:
                        raise ConnectorError(
                            "CELL_TOO_LARGE",
                            "A cell value exceeds the approved cell limit.",
                            422,
                        )
                    row[name] = value
                yield row

        return columns, data_rows

    def test_connection(self) -> dict[str, Any]:
        self._check_file()
        columns, _ = self._columns_and_rows()
        return {
            "connector_type": self.connector_type,
            "status": "ok",
            "read_only": True,
            "endpoint_label": f"fixture:{self._fixture}",
            "tls_mode": "not_applicable",
            "detail": "Synthetic CSV fixture is readable and passes header checks.",
            "column_count": len(columns),
        }

    def discover(self, objects: list[str] | None = None) -> dict[str, Any]:
        self._check_file()
        columns, _ = self._columns_and_rows()
        name = os.path.splitext(self._fixture)[0]
        schema = [{"name": name, "columns": columns}]
        return {
            "connector_type": self.connector_type,
            "source_identity": {
                "connector_type": self.connector_type,
                "fixture": self._fixture,
                "file_sha256": _file_sha256(self._path),
            },
            "objects": [
                {
                    "name": name,
                    "schema": None,
                    "table": name,
                    "columns": columns,
                    "primary_key": [],
                }
            ],
            "schema_hash": schema_columns_hash(columns),
            "discovered_object_count": len(schema),
        }

    def snapshot(
        self,
        options: dict[str, Any],
        progress: ProgressCallback | None = None,
        row_sink: RowSink | None = None,
    ) -> SnapshotCapture:
        self._check_file()
        try:
            columns, data_rows = self._columns_and_rows()
            object_name = os.path.splitext(self._fixture)[0]
            capture: ObjectCapture = capture_rows(
                object_name=object_name,
                columns=columns,
                rows=data_rows(),
                preview_rows=self._limits.preview_rows,
                chunk_rows=self._limits.chunk_rows,
                progress=progress,
                row_sink=row_sink,
            )
        except ConnectorError:
            raise
        except Exception as exc:  # defensive: never leak raw file content or paths
            raise ConnectorError(
                "CORRUPT_FILE",
                sanitize_error_message(str(exc)),
                422,
            ) from exc
        objects = [capture]
        return SnapshotCapture(
            source_identity={
                "connector_type": self.connector_type,
                "fixture": self._fixture,
                "file_sha256": _file_sha256(self._path),
            },
            selected_objects=[object_name],
            objects=objects,
            consistency={"isolation": "file_read", "read_only": True},
            schema_hash=combine_hashes(objects, "schema_hash"),
            content_hash=combine_hashes(objects, "content_hash"),
            row_count=sum(item.row_count for item in objects),
        )
