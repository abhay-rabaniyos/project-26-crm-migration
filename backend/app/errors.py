from __future__ import annotations


class ApiError(Exception):
    """Stable API error with HTTP status and machine-readable code."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class ProjectExternalIdConflict(Exception):
    """A tenant already has a project with the requested external ID."""


class MigrationError(RuntimeError):
    """Versioned database migration state is invalid."""
