"""P03-W04 role-controlled masking for previews and artifacts.

Sensitive columns are detected from synthetic-safe column-name rules and value
patterns. Masked values are replaced with a deterministic token; raw sensitive
values are never written to audit metadata, logs or stored profile artifacts.
"""

from __future__ import annotations

import re
from typing import Any

_SENSITIVE_TOKENS = {
    "name",
    "first",
    "last",
    "full",
    "display",
    "email",
    "mail",
    "phone",
    "mobile",
    "tel",
    "contact",
    "address",
    "street",
    "city",
    "state",
    "zip",
    "postal",
    "postcode",
    "dob",
    "birth",
    "birthdate",
    "ssn",
    "aadhaar",
    "pan",
    "passport",
    "tax",
    "tin",
    "iban",
    "salary",
    "compensation",
    "gender",
}

_SENSITIVE_SUBSTRINGS = (
    "email",
    "e_mail",
    "phone",
    "mobile",
    "contact",
    "address",
    "aadhaar",
    "passport",
    "ssn",
    "social_security",
    "national_id",
    "account_number",
    "card_number",
    "iban",
    "salary",
    "compensation",
    "birth",
    "postal",
    "postcode",
)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_RE = re.compile(r"^[+]?[\d][\d\s().-]{7,}$")
_SSN_RE = re.compile(r"^\d{3}-\d{2}-\d{4}$")


def column_rule(column_name: str) -> str | None:
    """Return a deterministic classification rule id for a column name."""
    normalized = re.sub(r"[^a-z0-9]+", "_", column_name.strip().lower()).strip("_")
    if not normalized:
        return None
    tokens = set(normalized.split("_"))
    is_identifier = (
        normalized == "id"
        or normalized.endswith("_id")
        or normalized.endswith("_code")
    )
    if is_identifier:
        return None
    for token in sorted(_SENSITIVE_TOKENS):
        if token in tokens:
            return f"COLUMN_NAME:{token.upper()}"
    for marker in _SENSITIVE_SUBSTRINGS:
        if marker in normalized:
            return f"COLUMN_NAME:{marker.upper()}"
    return None


def value_pattern_rule(values: list[Any]) -> str | None:
    """Infer sensitivity from a bounded sample of values (no values stored)."""
    for value in values[:50]:
        if value is None:
            continue
        text = str(value).strip()
        if not text:
            continue
        if _EMAIL_RE.match(text):
            return "VALUE_PATTERN:EMAIL"
        if _SSN_RE.match(text):
            return "VALUE_PATTERN:SSN"
        if _PHONE_RE.match(text) and sum(ch.isdigit() for ch in text) >= 9:
            return "VALUE_PATTERN:PHONE"
    return None


def classify_columns(
    columns: list[str],
    rows: list[dict[str, Any]] | None = None,
) -> dict[str, str]:
    """Return column_name -> rule id for sensitive columns."""
    rules: dict[str, str] = {}
    for column in columns:
        rule = column_rule(column)
        if rule is not None:
            rules[column] = rule
            continue
        if rows:
            rule = value_pattern_rule([row.get(column) for row in rows])
            if rule is not None:
                rules[column] = rule
    return rules


def mask_value(value: Any, rule: str) -> Any:
    if value is None:
        return None
    if isinstance(value, str) and value == "":
        return ""
    if rule.startswith("VALUE_PATTERN:EMAIL") or rule.endswith("EMAIL"):
        return "[MASKED:EMAIL]"
    if rule.startswith("VALUE_PATTERN:PHONE") or rule.endswith("PHONE"):
        return "[MASKED:PHONE]"
    return "[MASKED]"


def mask_rows(
    columns: list[str],
    rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Mask sensitive columns in a bounded preview page."""
    rules = classify_columns(columns, rows)
    masked: list[dict[str, Any]] = []
    for row in rows:
        masked_row: dict[str, Any] = {}
        for column in columns:
            value = row.get(column)
            rule = rules.get(column)
            masked_row[column] = mask_value(value, rule) if rule else value
        masked.append(masked_row)
    return masked, rules


def can_unmask(role: str, project_active: bool) -> bool:
    """Only an ANALYST on an active project may explicitly request unmasked data."""
    return role == "ANALYST" and project_active
