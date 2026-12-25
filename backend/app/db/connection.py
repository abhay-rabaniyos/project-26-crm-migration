from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

import psycopg
from psycopg.rows import dict_row

from app.config import load_settings


class DatabaseConfigurationError(RuntimeError):
    """DATABASE_URL is not configured."""


def get_database_url() -> str:
    settings = load_settings()
    if not settings.database_url:
        raise DatabaseConfigurationError("DATABASE_URL is not configured")
    return settings.database_url


@contextmanager
def open_connection(database_url: str | None = None) -> Iterator[psycopg.Connection]:
    url = database_url or get_database_url()
    connection = psycopg.connect(
        url,
        connect_timeout=5,
        row_factory=dict_row,
        application_name="p26-backend",
        autocommit=True,
    )
    try:
        yield connection
    finally:
        connection.close()
