from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class DevelopmentIdentity:
    user_id: UUID
    subject: str
    tenant_id: UUID
    membership_id: UUID
    role: str


@dataclass(frozen=True)
class ScopeContext:
    """Resolved tenant and project authorization context for backend services."""

    tenant_id: UUID
    membership_id: UUID
    user_id: UUID
    role: str
    project_id: UUID | None = None

    def __post_init__(self) -> None:
        for field_name in ("tenant_id", "membership_id", "user_id"):
            value = getattr(self, field_name)
            if not isinstance(value, UUID):
                raise TypeError(f"{field_name} must be a UUID")
        if self.project_id is not None and not isinstance(self.project_id, UUID):
            raise TypeError("project_id must be a UUID or None")

    def for_project(self, project_id: UUID) -> "ScopeContext":
        return ScopeContext(
            tenant_id=self.tenant_id,
            membership_id=self.membership_id,
            user_id=self.user_id,
            role=self.role,
            project_id=project_id,
        )

    @classmethod
    def from_identity(cls, identity: DevelopmentIdentity) -> "ScopeContext":
        return cls(
            tenant_id=identity.tenant_id,
            membership_id=identity.membership_id,
            user_id=identity.user_id,
            role=identity.role,
        )
