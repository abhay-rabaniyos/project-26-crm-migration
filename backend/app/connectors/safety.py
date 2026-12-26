"""Connector error taxonomy, secret references, endpoint policy and limits.

P02 authorizes synthetic local/isolated development only. Secrets are never
stored in connection rows, API responses, logs or evidence; connections keep an
environment reference such as ``env:P02_SOURCE_DB_PASSWORD``. Endpoints are
deny-by-default and must match the explicit approved allowlist.
"""

from __future__ import annotations

import ipaddress
import os
import re
import socket
from dataclasses import dataclass

from app.repositories.audit import redact_text

SECRET_REF_PATTERN = re.compile(r"^env:[A-Z][A-Z0-9_]{0,80}$")
FIXTURE_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,120}$")

_SECRET_KEY_MARKERS = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "credential",
    "private_key",
)

_TRUE_VALUES = {"1", "true", "yes", "on"}

_METADATA_HOSTNAMES = {
    "metadata",
    "metadata.google.internal",
    "instance-data",
}
_METADATA_ADDRESSES = {
    ipaddress.ip_address("169.254.169.254"),
}


class ConnectorError(Exception):
    """Explicit connector error with a stable code and sanitized message."""

    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _read_int(name: str, default: int, minimum: int = 1, maximum: int = 10_000_000) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(minimum, min(maximum, value))


def _read_flag(name: str) -> bool:
    return (os.getenv(name) or "").strip().lower() in _TRUE_VALUES


@dataclass(frozen=True)
class ConnectorLimits:
    max_file_bytes: int
    max_rows: int
    max_columns: int
    max_cell_chars: int
    chunk_rows: int
    preview_rows: int
    max_page_size: int
    max_tables: int
    max_zip_entries: int
    max_uncompressed_bytes: int
    max_compression_ratio: int


def load_limits() -> ConnectorLimits:
    preview = _read_int("P02_PREVIEW_ROWS", 10, 1, 50)
    page = _read_int("P02_MAX_PAGE_SIZE", 50, 1, 50)
    return ConnectorLimits(
        max_file_bytes=_read_int("P02_MAX_FILE_BYTES", 50 * 1024 * 1024),
        max_rows=_read_int("P02_MAX_ROWS", 100_000),
        max_columns=_read_int("P02_MAX_COLUMNS", 200),
        max_cell_chars=_read_int("P02_MAX_CELL_CHARS", 4096),
        chunk_rows=_read_int("P02_CHUNK_ROWS", 500),
        preview_rows=min(preview, page),
        max_page_size=page,
        max_tables=_read_int("P02_MAX_TABLES", 10),
        max_zip_entries=_read_int("P02_MAX_ZIP_ENTRIES", 200),
        max_uncompressed_bytes=_read_int("P02_MAX_UNCOMPRESSED_BYTES", 200 * 1024 * 1024),
        max_compression_ratio=_read_int("P02_MAX_COMPRESSION_RATIO", 100),
    )


def limits_summary(limits: ConnectorLimits | None = None) -> dict:
    current = limits or load_limits()
    return {
        "max_file_bytes": current.max_file_bytes,
        "max_rows": current.max_rows,
        "max_columns": current.max_columns,
        "max_cell_chars": current.max_cell_chars,
        "chunk_rows": current.chunk_rows,
        "preview_rows": current.preview_rows,
        "max_page_size": current.max_page_size,
        "max_tables": current.max_tables,
        "max_zip_entries": current.max_zip_entries,
        "max_uncompressed_bytes": current.max_uncompressed_bytes,
        "max_compression_ratio": current.max_compression_ratio,
    }


def validate_secret_ref(secret_ref: str | None) -> str | None:
    if secret_ref is None:
        return None
    if not SECRET_REF_PATTERN.fullmatch(secret_ref):
        raise ConnectorError(
            "SECRET_REF_INVALID",
            "Credentials must be supplied as an environment reference like env:NAME.",
            422,
        )
    return secret_ref


def resolve_secret(secret_ref: str | None) -> str:
    validate_secret_ref(secret_ref)
    if not secret_ref:
        raise ConnectorError(
            "SECRET_REF_REQUIRED",
            "A credential environment reference is required for this connection.",
            422,
        )
    name = secret_ref.split(":", 1)[1]
    value = os.environ.get(name)
    if value is None or value == "":
        raise ConnectorError(
            "SECRET_REF_UNRESOLVED",
            "The configured credential reference is not available in the environment.",
            422,
        )
    return value


def is_secret_like_key(key: str) -> bool:
    normalized = key.strip().lower().replace("-", "_")
    return any(marker in normalized for marker in _SECRET_KEY_MARKERS)


def sanitize_error_message(message: str, secret_values: tuple[str, ...] = ()) -> str:
    cleaned = message
    for secret in secret_values:
        if secret:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = redact_text(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:300] or "Connector operation failed."


def _approved_endpoints() -> set[str]:
    raw = os.getenv("P02_APPROVED_ENDPOINTS", "")
    entries = set()
    for item in raw.split(","):
        entry = item.strip().lower()
        if entry:
            entries.add(entry)
    return entries


def _ip_is_blocked(ip: ipaddress._BaseAddress, *, allow_private: bool) -> str | None:
    if ip in _METADATA_ADDRESSES:
        return "metadata address is not allowed"
    if ip.is_link_local:
        return "link-local address is not allowed"
    if ip.is_unspecified or ip.is_multicast or ip.is_reserved:
        return "address range is not allowed"
    if ip.is_loopback or ip.is_private:
        if not allow_private:
            return "private or loopback address requires explicit local synthetic authorization"
    return None


def validate_endpoint(host: str, port: int, sslmode: str | None = None) -> list[str]:
    """Deny-by-default endpoint policy with DNS resolution and TLS checks."""
    normalized_host = (host or "").strip().lower()
    if not normalized_host or any(ch.isspace() for ch in normalized_host):
        raise ConnectorError("ENDPOINT_INVALID", "The endpoint host is not valid.", 422)
    if normalized_host in _METADATA_HOSTNAMES:
        raise ConnectorError(
            "ENDPOINT_BLOCKED",
            "Metadata endpoints are not allowed.",
            403,
        )
    endpoint = f"{normalized_host}:{port}"
    if endpoint not in _approved_endpoints():
        raise ConnectorError(
            "ENDPOINT_NOT_APPROVED",
            "The endpoint is not in the approved endpoint allowlist.",
            403,
        )

    if _read_flag("P02_REQUIRE_TLS") and (sslmode or "prefer") in {"disable", "prefer"}:
        raise ConnectorError(
            "TLS_REQUIRED",
            "TLS is required by policy for this endpoint.",
            403,
        )

    try:
        infos = socket.getaddrinfo(normalized_host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ConnectorError(
            "ENDPOINT_UNRESOLVED",
            "The approved endpoint host could not be resolved.",
            422,
        ) from exc
    allow_private = _read_flag("P02_ALLOW_PRIVATE_ENDPOINTS")
    addresses: list[str] = []
    for info in infos:
        raw_ip = info[4][0]
        try:
            ip = ipaddress.ip_address(raw_ip.split("%", 1)[0])
        except ValueError:
            continue
        reason = _ip_is_blocked(ip, allow_private=allow_private)
        if reason is not None:
            raise ConnectorError(
                "ENDPOINT_BLOCKED",
                f"The approved endpoint resolves to a blocked address: {reason}.",
                403,
            )
        if str(ip) not in addresses:
            addresses.append(str(ip))
    if not addresses:
        raise ConnectorError(
            "ENDPOINT_UNRESOLVED",
            "The approved endpoint host resolved to no usable address.",
            422,
        )
    return addresses


def fixture_directory() -> str:
    configured = (os.getenv("P02_FIXTURE_DIR") or "").strip()
    if configured:
        return configured
    return os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "fixtures", "p02")
    )


def resolve_fixture_path(fixture_name: str) -> str:
    if not isinstance(fixture_name, str) or not FIXTURE_NAME_PATTERN.fullmatch(fixture_name):
        raise ConnectorError(
            "FIXTURE_NAME_INVALID",
            "The fixture name must be a plain file name without path segments.",
            422,
        )
    directory = os.path.realpath(fixture_directory())
    candidate = os.path.realpath(os.path.join(directory, fixture_name))
    if os.path.dirname(candidate) != directory:
        raise ConnectorError(
            "FIXTURE_NAME_INVALID",
            "The fixture path escapes the approved fixture directory.",
            422,
        )
    if not os.path.isfile(candidate):
        raise ConnectorError(
            "FIXTURE_NOT_FOUND",
            "The selected synthetic fixture was not found in the approved directory.",
            422,
        )
    return candidate
