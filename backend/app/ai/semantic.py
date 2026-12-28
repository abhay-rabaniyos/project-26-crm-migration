"""P05 bounded semantic suggestion adapter.

Scope: optional schema-semantic suggestions for unresolved mapping fields only.
Deterministic rules, validation and approval remain authoritative. The provider
is disabled by default, receives minimized metadata only, and every response is
treated as untrusted data. No row values, credentials or free text are sent.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable

from app.mapping.engine import TRANSFORM_OPERATIONS

SEMANTIC_POLICY_VERSION = "p05-semantic-policy-v1"
SEMANTIC_PROVIDER_VERSION = "p05-semantic-provider-v1"

MAX_UNRESOLVED_FIELDS = 40
MAX_CANDIDATES_PER_FIELD = 8
MAX_SUGGESTIONS = 40
MAX_REASON_LENGTH = 400
MAX_LABEL_LENGTH = 120
MAX_RESPONSE_BYTES = 20_000
DEFAULT_TIMEOUT_SECONDS = 8.0
MAX_TIMEOUT_SECONDS = 30.0

ALLOWED_TRANSFORMS = tuple(TRANSFORM_OPERATIONS)
_IDENTIFIER = re.compile(r"^[A-Za-z0-9_.-]{1,300}$")
_LABEL = re.compile(r"^[A-Za-z0-9_.@ /#&()+-]{1,%d}$" % MAX_LABEL_LENGTH)
_INJECTION_MARKERS = (
    "ignore previous",
    "ignore all previous",
    "disregard prior",
    "disregard the",
    "system:",
    "assistant:",
    "developer:",
    "you must",
    "override the",
    "jailbreak",
    "<|",
    "```",
)
_ALLOWED_SUGGESTION_KEYS = {"source_id", "target_id", "reason", "transform"}
_ALLOWED_ENVELOPE_KEYS = {"suggestions"}


class SemanticInputRejected(ValueError):
    """The metadata meant for the provider is unsafe or out of bounds."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class SemanticResponseRejected(ValueError):
    """The provider output is malformed, out of bounds or invents identifiers."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _clean_label(value: Any) -> str:
    text = str(value or "").strip()
    if any(ord(character) < 32 for character in text):
        raise SemanticInputRejected(
            "SEMANTIC_METADATA_REJECTED",
            "Metadata contains control characters and was not sent to the provider.",
        )
    if len(text) > MAX_LABEL_LENGTH:
        raise SemanticInputRejected(
            "SEMANTIC_METADATA_REJECTED",
            "Metadata label exceeds the approved length bound.",
        )
    lowered = text.casefold()
    if any(marker in lowered for marker in _INJECTION_MARKERS):
        raise SemanticInputRejected(
            "SEMANTIC_METADATA_REJECTED",
            "Metadata contains instruction-like text and was not sent to the provider.",
        )
    if not _LABEL.match(text):
        raise SemanticInputRejected(
            "SEMANTIC_METADATA_REJECTED",
            "Metadata contains characters outside the approved allowlist.",
        )
    return text


def _clean_identifier(value: Any, code: str) -> str:
    text = str(value or "").strip()
    if not _IDENTIFIER.match(text):
        raise SemanticInputRejected(
            code, "Metadata identifier is outside the approved allowlist format."
        )
    return text


def minimize_metadata(artifact: dict[str, Any]) -> dict[str, Any]:
    """Build the bounded, metadata-only payload for unresolved target fields."""
    fields: list[dict[str, Any]] = []
    for item in artifact.get("fields") or []:
        disposition = item.get("disposition")
        if disposition not in {"REVIEW_REQUIRED", "UNMAPPED"}:
            continue
        candidates = []
        seen: set[str] = set()
        for candidate in (item.get("candidates") or [])[:MAX_CANDIDATES_PER_FIELD]:
            source_id = _clean_identifier(
                candidate.get("source_field"), "SEMANTIC_METADATA_REJECTED"
            )
            if source_id in seen:
                continue
            seen.add(source_id)
            candidates.append(
                {
                    "source_id": source_id,
                    "source_label": _clean_label(candidate.get("source_column")),
                    "source_type": _clean_label(candidate.get("source_type")),
                    "blocking_reasons": [
                        str(reason)[:40]
                        for reason in (candidate.get("blocking_reasons") or [])[:6]
                    ],
                }
            )
        fields.append(
            {
                "target_id": _clean_identifier(
                    item.get("target_field"), "SEMANTIC_METADATA_REJECTED"
                ),
                "target_label": _clean_label(item.get("target_column")),
                "target_type": _clean_label(item.get("target_type")),
                "target_required": bool(item.get("target_required")),
                "candidates": candidates,
            }
        )
        if len(fields) >= MAX_UNRESOLVED_FIELDS:
            break
    payload = {
        "policy_version": SEMANTIC_POLICY_VERSION,
        "allowed_transforms": list(ALLOWED_TRANSFORMS),
        "unresolved_fields": fields,
    }
    # Bound the serialized payload and keep it metadata-only.
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=True)
    if len(encoded.encode("utf-8")) > 20_000:
        raise SemanticInputRejected(
            "SEMANTIC_METADATA_REJECTED",
            "Minimized metadata exceeds the approved payload bound.",
        )
    return payload


def payload_sha256(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=True).encode("utf-8")
    ).hexdigest()


def _allowlist(payload: dict[str, Any]) -> dict[str, set[str]]:
    return {
        field["target_id"]: {candidate["source_id"] for candidate in field["candidates"]}
        for field in payload.get("unresolved_fields") or []
    }


def validate_provider_output(raw_text: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Validate untrusted provider output against the exact bounded allowlist."""
    if not isinstance(raw_text, str) or len(raw_text.encode("utf-8")) > MAX_RESPONSE_BYTES:
        raise SemanticResponseRejected(
            "SEMANTIC_RESPONSE_MALFORMED", "Provider response is empty or too large."
        )
    try:
        parsed = json.loads(raw_text)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise SemanticResponseRejected(
            "SEMANTIC_RESPONSE_MALFORMED", "Provider response is not valid JSON."
        ) from error
    if not isinstance(parsed, dict) or set(parsed) - _ALLOWED_ENVELOPE_KEYS:
        raise SemanticResponseRejected(
            "SEMANTIC_RESPONSE_UNKNOWN_FIELD",
            "Provider response contains unsupported fields or actions.",
        )
    suggestions = parsed.get("suggestions")
    if not isinstance(suggestions, list) or len(suggestions) > MAX_SUGGESTIONS:
        raise SemanticResponseRejected(
            "SEMANTIC_RESPONSE_MALFORMED", "Provider response suggestion list is invalid."
        )
    allowlist = _allowlist(payload)
    normalized: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in suggestions:
        if not isinstance(item, dict):
            raise SemanticResponseRejected(
                "SEMANTIC_RESPONSE_MALFORMED", "Each suggestion must be an object."
            )
        unknown = set(item) - _ALLOWED_SUGGESTION_KEYS
        if unknown:
            raise SemanticResponseRejected(
                "SEMANTIC_RESPONSE_UNKNOWN_FIELD",
                "A suggestion contains unsupported fields or actions.",
            )
        target_id = str(item.get("target_id") or "").strip()
        source_id = str(item.get("source_id") or "").strip()
        if target_id not in allowlist:
            raise SemanticResponseRejected(
                "SEMANTIC_TARGET_UNKNOWN",
                "Provider suggested an unresolved target field that is not allowlisted.",
            )
        if source_id not in allowlist[target_id]:
            raise SemanticResponseRejected(
                "SEMANTIC_SOURCE_UNKNOWN",
                "Provider suggested a source field that is not an allowlisted candidate.",
            )
        reason = item.get("reason")
        if not isinstance(reason, str):
            raise SemanticResponseRejected(
                "SEMANTIC_RESPONSE_MALFORMED", "A suggestion reason must be text."
            )
        reason = reason.strip()
        if not reason or len(reason) > MAX_REASON_LENGTH:
            raise SemanticResponseRejected(
                "SEMANTIC_RESPONSE_MALFORMED",
                "A suggestion reason is empty or exceeds the approved length bound.",
            )
        if any(ord(character) < 32 for character in reason) or any(
            marker in reason.casefold() for marker in _INJECTION_MARKERS
        ):
            raise SemanticResponseRejected(
                "SEMANTIC_RESPONSE_MALFORMED",
                "A suggestion reason contains control or instruction-like text.",
            )
        transform = item.get("transform")
        if transform is not None:
            transform = str(transform).strip()
            if transform not in ALLOWED_TRANSFORMS:
                raise SemanticResponseRejected(
                    "SEMANTIC_TRANSFORM_UNSUPPORTED",
                    "Provider proposed a transform that is not in the approved catalog.",
                )
        key = (target_id, source_id)
        if key in seen:
            raise SemanticResponseRejected(
                "SEMANTIC_RESPONSE_DUPLICATE",
                "Provider proposed the same source for a target more than once.",
            )
        seen.add(key)
        normalized.append(
            {
                "target_id": target_id,
                "source_id": source_id,
                "transform": transform,
                "reason": reason,
            }
        )
    return normalized


@dataclass
class SemanticTrace:
    provider: str
    model: str
    status: str
    validation_status: str
    fallback_used: bool
    duration_ms: int
    prompt_sha256: str
    policy_version: str = SEMANTIC_POLICY_VERSION
    provider_version: str = SEMANTIC_PROVIDER_VERSION
    suggestion_count: int = 0
    rejected_count: int = 0
    response_sha256: str | None = None
    detail_code: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "status": self.status,
            "validation_status": self.validation_status,
            "fallback_used": self.fallback_used,
            "duration_ms": self.duration_ms,
            "prompt_sha256": self.prompt_sha256,
            "policy_version": self.policy_version,
            "provider_version": self.provider_version,
            "suggestion_count": self.suggestion_count,
            "rejected_count": self.rejected_count,
            "response_sha256": self.response_sha256,
            "detail_code": self.detail_code,
            "metadata": self.metadata,
        }


Transport = Callable[[dict[str, Any], float], str]


class ProviderUnavailable(RuntimeError):
    def __init__(self, status: str) -> None:
        super().__init__(status)
        self.status = status


class SemanticAdapter:
    """Opt-in, bounded provider contract with a deterministic unresolved fallback."""

    def __init__(self, env: dict[str, str] | None = None) -> None:
        self._env = dict(os.environ if env is None else env)
        self.provider = (self._env.get("P05_SEMANTIC_PROVIDER") or "synthetic").strip()
        self.model = (self._env.get("P05_SEMANTIC_MODEL") or "synthetic-metadata-v1").strip()
        self.enabled = (
            (self._env.get("P05_SEMANTIC_PROVIDER_ENABLED") or "false").strip().lower()
            in {"1", "true", "yes", "on"}
        )
        self.app_env = (self._env.get("APP_ENV") or "production").strip().lower()
        try:
            timeout = float(self._env.get("P05_SEMANTIC_TIMEOUT") or DEFAULT_TIMEOUT_SECONDS)
        except ValueError:
            timeout = DEFAULT_TIMEOUT_SECONDS
        self.timeout = min(max(1.0, timeout), MAX_TIMEOUT_SECONDS)
        self.api_base = (self._env.get("P05_SEMANTIC_API_BASE") or "").strip()
        self.api_key = (self._env.get("P05_SEMANTIC_API_KEY") or "").strip()
        # Only the controlled synthetic provider is authorized in P05.
        self.authorized = self.provider == "synthetic" and self.app_env in {
            "development",
            "test",
        }

    def _unavailable(self, payload: dict[str, Any], status: str, started: float) -> tuple[list, SemanticTrace]:
        return [], SemanticTrace(
            provider=self.provider,
            model=self.model,
            status=status,
            validation_status="not_attempted",
            fallback_used=True,
            duration_ms=int((time.perf_counter() - started) * 1000),
            prompt_sha256=payload_sha256(payload),
            detail_code="DETERMINISTIC_UNRESOLVED_FALLBACK",
        )

    def _default_transport(self, payload: dict[str, Any], timeout: float) -> str:
        # The controlled synthetic provider returns no suggestion unless a test
        # double is supplied. It makes no network call.
        raise ProviderUnavailable("no_suggestion")

    def request(
        self,
        payload: dict[str, Any],
        *,
        transport: Transport | None = None,
    ) -> tuple[list[dict[str, Any]], SemanticTrace]:
        started = time.perf_counter()
        if not self.enabled:
            return self._unavailable(payload, "disabled", started)
        if not self.authorized:
            return self._unavailable(payload, "provider_not_authorized", started)
        if self.provider == "synthetic" and transport is None:
            return self._unavailable(payload, "no_suggestion", started)
        try:
            raw = (transport or self._default_transport)(payload, self.timeout)
        except ProviderUnavailable:
            return self._unavailable(payload, "no_suggestion", started)
        except (TimeoutError, socket.timeout):
            return self._unavailable(payload, "timeout", started)
        except urllib.error.HTTPError as error:
            status = "quota" if error.code == 429 else "provider_error"
            return self._unavailable(payload, status, started)
        except (urllib.error.URLError, OSError):
            return self._unavailable(payload, "provider_error", started)
        try:
            suggestions = validate_provider_output(raw, payload)
        except SemanticResponseRejected as error:
            return [], SemanticTrace(
                provider=self.provider,
                model=self.model,
                status="invalid_output",
                validation_status="failed",
                fallback_used=True,
                duration_ms=int((time.perf_counter() - started) * 1000),
                prompt_sha256=payload_sha256(payload),
                rejected_count=1,
                detail_code=error.code,
                metadata={"detail": error.message},
            )
        return suggestions, SemanticTrace(
            provider=self.provider,
            model=self.model,
            status="success" if suggestions else "no_suggestion",
            validation_status="passed",
            fallback_used=not bool(suggestions),
            duration_ms=int((time.perf_counter() - started) * 1000),
            prompt_sha256=payload_sha256(payload),
            suggestion_count=len(suggestions),
            response_sha256=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
            detail_code="ADVISORY_PROPOSAL_ONLY",
        )
