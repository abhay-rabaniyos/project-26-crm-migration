from __future__ import annotations

import os
from dataclasses import dataclass

DEVELOPMENT_ENV = "development"
ENTERPRISE_MODE = "enterprise"
SYNTHETIC_DEMO_MODE = "synthetic_demo"

_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off", ""}


def _read_bool(name: str) -> bool:
    raw = os.getenv(name, "false").strip().lower()
    if raw in _TRUE_VALUES:
        return True
    if raw in _FALSE_VALUES:
        return False
    return False


def _read_choice(name: str, allowed: set[str], default: str) -> str:
    raw = (os.getenv(name) or default).strip().lower()
    return raw if raw in allowed else default


@dataclass(frozen=True)
class Settings:
    app_env: str
    app_mode: str
    dev_synthetic_identity_flag: bool
    database_url: str | None

    @property
    def is_development(self) -> bool:
        return self.app_env == DEVELOPMENT_ENV

    @property
    def legacy_synthetic_demo_enabled(self) -> bool:
        """Legacy anonymous AA008 endpoints need explicit development-only demo mode."""
        return self.is_development and self.app_mode == SYNTHETIC_DEMO_MODE

    @property
    def synthetic_identity_enabled(self) -> bool:
        """The development-only identity header is accepted only in explicit development."""
        return self.is_development and self.dev_synthetic_identity_flag


def load_settings() -> Settings:
    """Read configuration from the environment.

    Defaults fail closed: an unset environment is treated as production and
    enterprise mode. Unknown modes fall back to the safe values.
    """
    app_env = _read_choice(
        "APP_ENV",
        {DEVELOPMENT_ENV, "test", "staging", "production"},
        "production",
    )
    app_mode = _read_choice(
        "APP_MODE",
        {ENTERPRISE_MODE, SYNTHETIC_DEMO_MODE},
        ENTERPRISE_MODE,
    )
    database_url = (os.getenv("DATABASE_URL") or "").strip() or None
    return Settings(
        app_env=app_env,
        app_mode=app_mode,
        dev_synthetic_identity_flag=_read_bool("DEV_SYNTHETIC_IDENTITY_ENABLED"),
        database_url=database_url,
    )
