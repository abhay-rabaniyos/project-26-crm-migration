"""Shared read-adapter contract helpers for bounded snapshots."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Callable, Iterable

from app.connectors.safety import ConnectorError
from app.repositories.audit import sanitize_metadata


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


@dataclass(frozen=True)
class ObjectCapture:
    name: str
    columns: list[dict[str, Any]]
    schema_hash: str
    content_hash: str
    row_count: int
    preview: list[dict[str, Any]]
    formula_like_cells: int = 0


@dataclass(frozen=True)
class SnapshotCapture:
    source_identity: dict[str, Any]
    selected_objects: list[str]
    objects: list[ObjectCapture]
    consistency: dict[str, Any]
    schema_hash: str
    content_hash: str
    row_count: int


ProgressCallback = Callable[[int], None]
RowSink = Callable[[str, int, dict[str, Any]], None]


def schema_columns_hash(columns: list[dict[str, Any]]) -> str:
    return sha256_hex(columns)


def capture_rows(
    *,
    object_name: str,
    columns: list[dict[str, Any]],
    rows: Iterable[dict[str, Any]],
    preview_rows: int,
    chunk_rows: int,
    progress: ProgressCallback | None,
    row_sink: RowSink | None = None,
) -> ObjectCapture:
    """Stream rows into a content hash with bounded preview, progress and an
    optional complete-row sink (used to retain the full acquired dataset)."""
    digest = hashlib.sha256()
    digest.update(canonical_json([column["name"] for column in columns]).encode("utf-8"))
    digest.update(b"\n")
    preview: list[dict[str, Any]] = []
    count = 0
    formula_like = 0
    for row in rows:
        count += 1
        normalized: dict[str, Any] = {}
        for column in columns:
            name = column["name"]
            value = row.get(name)
            if isinstance(value, str):
                stripped = value.lstrip()
                if stripped[:1] in {"=", "+", "-", "@"} and len(stripped) > 1:
                    formula_like += 1
            normalized[name] = value
        digest.update(canonical_json(normalized).encode("utf-8"))
        digest.update(b"\n")
        if row_sink is not None:
            row_sink(object_name, count, normalized)
        if len(preview) < preview_rows:
            preview.append(normalized)
        if progress is not None and count % chunk_rows == 0:
            progress(count)
    if progress is not None:
        progress(count)
    return ObjectCapture(
        name=object_name,
        columns=columns,
        schema_hash=schema_columns_hash(columns),
        content_hash=digest.hexdigest(),
        row_count=count,
        preview=sanitize_metadata(preview),
        formula_like_cells=formula_like,
    )


def combine_hashes(objects: list[ObjectCapture], attr: str) -> str:
    digest = hashlib.sha256()
    for item in objects:
        digest.update(f"{item.name}:{getattr(item, attr)}\n".encode("utf-8"))
    return digest.hexdigest()


def object_to_manifest(item: ObjectCapture) -> dict[str, Any]:
    return {
        "name": item.name,
        "columns": item.columns,
        "schema_hash": item.schema_hash,
        "content_hash": item.content_hash,
        "row_count": item.row_count,
        "preview": item.preview,
        "formula_like_cells": item.formula_like_cells,
    }


def read_page_from_manifest(
    manifest: dict[str, Any],
    *,
    object_name: str | None,
    cursor: int,
    limit: int,
    max_page_size: int,
) -> dict[str, Any]:
    """Return one bounded sanitized preview page from an immutable snapshot."""
    objects = manifest.get("objects") or []
    if not objects:
        raise ConnectorError("SNAPSHOT_HAS_NO_OBJECTS", "The snapshot has no objects.", 404)
    target = None
    if object_name is None:
        target = objects[0]
    else:
        for item in objects:
            if item.get("name") == object_name:
                target = item
                break
    if target is None:
        raise ConnectorError("SNAPSHOT_OBJECT_NOT_FOUND", "Snapshot object was not found.", 404)
    bounded_limit = max(1, min(int(limit), max_page_size))
    bounded_cursor = max(0, int(cursor))
    preview = target.get("preview") or []
    rows = preview[bounded_cursor : bounded_cursor + bounded_limit]
    return {
        "object": target.get("name"),
        "columns": [column["name"] for column in target.get("columns") or []],
        "rows": rows,
        "cursor": bounded_cursor,
        "limit": bounded_limit,
        "next_cursor": (
            bounded_cursor + len(rows)
            if bounded_cursor + len(rows) < len(preview)
            else None
        ),
        "preview_row_count": len(preview),
    }


class ReadAdapter:
    """Read-only adapter contract: test_connection, discover, snapshot, read_page, close."""

    connector_type: str = ""

    def test_connection(self) -> dict[str, Any]:  # pragma: no cover - interface
        raise NotImplementedError

    def discover(self, objects: list[str] | None = None) -> dict[str, Any]:  # pragma: no cover
        raise NotImplementedError

    def snapshot(
        self,
        options: dict[str, Any],
        progress: ProgressCallback | None = None,
        row_sink: RowSink | None = None,
    ) -> SnapshotCapture:  # pragma: no cover
        raise NotImplementedError

    def read_page(
        self,
        manifest: dict[str, Any],
        *,
        object_name: str | None = None,
        cursor: int = 0,
        limit: int = 10,
        max_page_size: int = 50,
    ) -> dict[str, Any]:
        return read_page_from_manifest(
            manifest,
            object_name=object_name,
            cursor=cursor,
            limit=limit,
            max_page_size=max_page_size,
        )

    def close(self) -> None:
        return None
