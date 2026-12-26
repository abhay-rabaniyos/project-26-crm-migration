"""P02 capability registry and adapter factory.

Capabilities are explicit per connector and direction. Anything not listed as
supported fails closed with CAPABILITY_NOT_SUPPORTED. Write, SQL execution,
network scanning and continuous synchronization are never supported in P02.
"""

from __future__ import annotations

from typing import Any

from app.connectors.base import ReadAdapter
from app.connectors.csv_adapter import CsvReadAdapter
from app.connectors.postgres_adapter import PostgresReadAdapter
from app.connectors.safety import (
    ConnectorError,
    is_secret_like_key,
    limits_summary,
    load_limits,
    validate_endpoint,
    validate_secret_ref,
    _METADATA_ADDRESSES,
)
from app.connectors.xlsx_adapter import XlsxReadAdapter

SUPPORTED_TYPES = ("CSV", "XLSX", "POSTGRESQL")
SUPPORTED_DIRECTIONS = ("SOURCE", "DESTINATION")

_DENIED_CAPABILITIES = {
    "write": "Source and destination mutation is prohibited in P02.",
    "execute_sql": "Arbitrary SQL execution is not authorized.",
    "network_scan": "Network scanning is not authorized.",
    "continuous_sync": "Continuous synchronization is not authorized.",
    "destination_write": "Destination writes start only in an approved P09 phase.",
}

_CONNECTOR_CAPABILITIES: dict[str, dict[str, Any]] = {
    "CSV": {
        "label": "Synthetic CSV file fixture",
        "directions": ["SOURCE"],
        "capabilities": ["test_connection", "discover", "snapshot", "read_page"],
        "required_options": {"snapshot": []},
        "notes": "Streamed bounded read; duplicate headers, oversize and invalid files fail closed.",
    },
    "XLSX": {
        "label": "Synthetic XLSX workbook fixture",
        "directions": ["SOURCE"],
        "capabilities": ["test_connection", "discover", "snapshot", "read_page"],
        "required_options": {"snapshot": ["worksheet"], "discover": ["worksheet"]},
        "notes": "One visible worksheet must be selected; formulas, macros, encryption and archive bombs fail closed.",
    },
    "POSTGRESQL": {
        "label": "Read-only PostgreSQL catalog and snapshot adapter",
        "directions": ["SOURCE", "DESTINATION"],
        "capabilities": {
            "SOURCE": ["test_connection", "discover", "snapshot", "read_page"],
            "DESTINATION": ["test_connection", "discover"],
        },
        "required_options": {"snapshot": []},
        "notes": "Dedicated read-only account; destination inspection is metadata-only.",
    },
}

_ALLOWED_CONFIG_KEYS = {
    "CSV": {"fixture"},
    "XLSX": {"fixture"},
    "POSTGRESQL": {"host", "port", "database", "username", "sslmode"},
}

_ALLOWED_OPTION_KEYS = {
    "CSV": {"snapshot": set()},
    "XLSX": {"snapshot": {"worksheet"}, "discover": {"worksheet"}},
    "POSTGRESQL": {"snapshot": {"objects"}, "discover": {"objects"}},
}

_SSLMODES = {"disable", "prefer", "require", "verify-ca", "verify-full"}


def capability_registry() -> dict[str, Any]:
    limits = limits_summary()
    connectors: dict[str, Any] = {}
    for connector_type, spec in _CONNECTOR_CAPABILITIES.items():
        capabilities = spec["capabilities"]
        if isinstance(capabilities, dict):
            capabilities_payload = capabilities
        else:
            capabilities_payload = {
                direction: capabilities for direction in spec["directions"]
            }
        connectors[connector_type] = {
            "label": spec["label"],
            "directions": spec["directions"],
            "supported_capabilities": capabilities_payload,
            "denied_capabilities": _DENIED_CAPABILITIES,
            "required_options": spec["required_options"],
            "notes": spec["notes"],
        }
    return {
        "registry_version": "1.0",
        "connector_types": connectors,
        "denied_capabilities": _DENIED_CAPABILITIES,
        "limits": limits,
        "approved_endpoint_policy": "deny_by_default_explicit_allowlist",
        "secret_policy": "environment_reference_only",
    }


def is_capability_supported(
    connector_type: str,
    direction: str,
    capability: str,
) -> bool:
    spec = _CONNECTOR_CAPABILITIES.get(connector_type)
    if spec is None or direction not in spec["directions"]:
        return False
    capabilities = spec["capabilities"]
    if isinstance(capabilities, dict):
        return capability in capabilities.get(direction, [])
    return capability in capabilities


def require_capability(connector_type: str, direction: str, capability: str) -> None:
    if not is_capability_supported(connector_type, direction, capability):
        raise ConnectorError(
            "CAPABILITY_NOT_SUPPORTED",
            f"The {connector_type} {direction} connector does not support this capability.",
            409,
        )


def validate_options(
    connector_type: str,
    direction: str,
    capability: str,
    options: dict[str, Any] | None,
) -> dict[str, Any]:
    require_capability(connector_type, direction, capability)
    payload = options or {}
    if not isinstance(payload, dict):
        raise ConnectorError("OPTIONS_INVALID", "Connector options must be an object.", 422)
    allowed = _ALLOWED_OPTION_KEYS.get(connector_type, {}).get(capability, set())
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise ConnectorError(
            "OPTIONS_INVALID",
            "Unsupported connector options were supplied.",
            422,
        )
    required = _CONNECTOR_CAPABILITIES.get(connector_type, {}).get(
        "required_options", {}
    ).get(capability, [])
    for key in required:
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ConnectorError(
                "WORKSHEET_REQUIRED" if key == "worksheet" else "OPTIONS_INVALID",
                "A required connector option is missing.",
                422,
            )
    return payload


def validate_connection_config(
    connector_type: str,
    direction: str,
    config: dict[str, Any],
    secret_ref: str | None,
) -> dict[str, Any]:
    if connector_type not in SUPPORTED_TYPES:
        raise ConnectorError(
            "CONNECTOR_TYPE_NOT_SUPPORTED",
            "The requested connector type is not authorized.",
            422,
        )
    if direction not in SUPPORTED_DIRECTIONS:
        raise ConnectorError(
            "CONNECTOR_DIRECTION_INVALID",
            "The requested connector direction is not valid.",
            422,
        )
    spec = _CONNECTOR_CAPABILITIES[connector_type]
    if direction not in spec["directions"]:
        raise ConnectorError(
            "CAPABILITY_NOT_SUPPORTED",
            f"The {connector_type} connector is not authorized for {direction} use in P02.",
            409,
        )
    if not isinstance(config, dict):
        raise ConnectorError("CONNECTION_CONFIG_INVALID", "Connection config must be an object.", 422)
    for key in config:
        if is_secret_like_key(str(key)):
            raise ConnectorError(
                "PLAINTEXT_SECRET_NOT_ALLOWED",
                "Connection config cannot contain credentials; use a secret reference.",
                422,
            )
        if key not in _ALLOWED_CONFIG_KEYS[connector_type]:
            raise ConnectorError(
                "CONNECTION_CONFIG_INVALID",
                "The connection config contains unsupported keys.",
                422,
            )
    validate_secret_ref(secret_ref)

    if connector_type in {"CSV", "XLSX"}:
        fixture = config.get("fixture")
        if not isinstance(fixture, str) or not fixture.strip():
            raise ConnectorError(
                "CONNECTION_CONFIG_INVALID",
                "A synthetic fixture name is required for file connectors.",
                422,
            )
        if connector_type == "CSV" and not fixture.lower().endswith(".csv"):
            raise ConnectorError(
                "CONNECTION_CONFIG_INVALID",
                "The CSV connector requires a .csv fixture.",
                422,
            )
        if connector_type == "XLSX" and not fixture.lower().endswith((".xlsx", ".xlsm")):
            raise ConnectorError(
                "CONNECTION_CONFIG_INVALID",
                "The XLSX connector requires an .xlsx fixture.",
                422,
            )
        if secret_ref is not None:
            raise ConnectorError(
                "CONNECTION_CONFIG_INVALID",
                "File connectors do not accept credential references.",
                422,
            )
        return {"fixture": fixture.strip()}

    host = config.get("host")
    database = config.get("database")
    username = config.get("username")
    port_raw = config.get("port", 5432)
    sslmode = config.get("sslmode", "prefer")
    if not isinstance(host, str) or not host.strip():
        raise ConnectorError("CONNECTION_CONFIG_INVALID", "A database host is required.", 422)
    if not isinstance(database, str) or not database.strip():
        raise ConnectorError("CONNECTION_CONFIG_INVALID", "A database name is required.", 422)
    if not isinstance(username, str) or not username.strip():
        raise ConnectorError("CONNECTION_CONFIG_INVALID", "A database username is required.", 422)
    try:
        port = int(port_raw)
    except (TypeError, ValueError) as exc:
        raise ConnectorError("CONNECTION_CONFIG_INVALID", "The database port is not valid.", 422) from exc
    if not (1 <= port <= 65535):
        raise ConnectorError("CONNECTION_CONFIG_INVALID", "The database port is not valid.", 422)
    if not isinstance(sslmode, str) or sslmode not in _SSLMODES:
        raise ConnectorError("CONNECTION_CONFIG_INVALID", "The sslmode value is not valid.", 422)
    if not secret_ref:
        raise ConnectorError(
            "SECRET_REF_REQUIRED",
            "A credential environment reference is required for PostgreSQL connections.",
            422,
        )
    normalized = {
        "host": host.strip(),
        "port": port,
        "database": database.strip(),
        "username": username.strip(),
        "sslmode": sslmode,
    }
    validate_endpoint(normalized["host"], normalized["port"], sslmode=normalized["sslmode"])
    return normalized


def build_adapter(
    connector_type: str,
    config: dict[str, Any],
    secret_ref: str | None,
) -> ReadAdapter:
    if connector_type == "CSV":
        return CsvReadAdapter(config, secret_ref)
    if connector_type == "XLSX":
        return XlsxReadAdapter(config, secret_ref)
    if connector_type == "POSTGRESQL":
        return PostgresReadAdapter(config, secret_ref)
    raise ConnectorError(
        "CONNECTOR_TYPE_NOT_SUPPORTED",
        "The requested connector type is not authorized.",
        422,
    )


__all__ = [
    "SUPPORTED_TYPES",
    "SUPPORTED_DIRECTIONS",
    "capability_registry",
    "is_capability_supported",
    "require_capability",
    "validate_options",
    "validate_connection_config",
    "build_adapter",
    "load_limits",
    "_METADATA_ADDRESSES",
]
