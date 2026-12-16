"""The API's connection to PostgreSQL."""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from app.config import get_settings


@lru_cache
def get_engine() -> Engine:
    # Made on first use, so /health works even before DATABASE_URL is set.
    # pool_pre_ping replaces connections the database closed, for example after a restart.
    return create_engine(get_settings().database_url, pool_pre_ping=True)


def get_db() -> Iterator[Session]:
    """One database session per request. Endpoints call commit() to save their changes."""
    with Session(get_engine()) as session:
        yield session
