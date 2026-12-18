"""The API's connection to PostgreSQL."""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings


@lru_cache
def get_engine() -> Engine:
    # Made on first use, so /health works even before DATABASE_URL is set.
    # pool_pre_ping replaces connections the database closed, for example after a restart.
    url = get_settings().database_url
    if not url:
        raise RuntimeError("Set DATABASE_URL to connect to PostgreSQL (see the README).")
    return create_engine(url, pool_pre_ping=True)


def get_db() -> Iterator[Session]:
    """One database session per request. Endpoints call commit() to save their changes."""
    with Session(get_engine()) as session:
        yield session


def broken_rule(error: IntegrityError) -> str | None:
    """The name of the constraint or unique index that made PostgreSQL refuse a write."""
    diag = getattr(error.orig, "diag", None)
    return diag.constraint_name if diag is not None else None
