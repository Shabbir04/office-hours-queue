import os
import re
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import URL, Engine, create_engine, make_url, text
from sqlalchemy.orm import Session

from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture
def client() -> TestClient:
    """A test client for a fresh app, so tests don't share state."""
    return TestClient(create_app())


# ---------- Database ----------


def database_url_for_tests() -> URL:
    """Where the database tests run.

    CI sets TEST_DATABASE_URL. On your laptop it falls back to the Docker Compose
    database (start it with `docker compose up -d db`), using the password in .env.
    """
    if url := os.environ.get("TEST_DATABASE_URL"):
        return make_url(url)
    env_file = BACKEND_DIR.parent / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            if line.startswith("POSTGRES_PASSWORD="):
                return URL.create(
                    "postgresql+psycopg",
                    username="office_hours",
                    password=line.split("=", 1)[1],
                    host="localhost",
                    port=5432,
                    database="office_hours_test",
                )
    pytest.fail(
        "Database tests need PostgreSQL: run `docker compose up -d db`, or set TEST_DATABASE_URL."
    )


def run_alembic(engine: Engine, action: str, revision: str) -> None:
    """Run `alembic upgrade head` (or downgrade) against the test database."""
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        getattr(command, action)(config, revision)


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    """An empty test database, built with the real migrations once per test run."""
    url = database_url_for_tests()
    # The tests wipe this database, so refuse anything that isn't clearly a test database.
    if not re.fullmatch(r"[a-z0-9_]+_test", url.database or ""):
        pytest.fail(f"Refusing to use database {url.database!r}: its name must end in _test.")

    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        exists = connection.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": url.database}
        )
        if not exists:
            connection.execute(text(f'CREATE DATABASE "{url.database}"'))
    admin.dispose()

    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(text("DROP SCHEMA public CASCADE"))
            connection.execute(text("CREATE SCHEMA public"))
        run_alembic(engine, "upgrade", "head")
        yield engine
    finally:
        # Close every connection, even if setting up the database failed.
        engine.dispose()


@pytest.fixture
def migrate(engine: Engine) -> Callable[[str, str], None]:
    """Run a migration on the test database, e.g. migrate("downgrade", "base")."""
    return lambda action, revision: run_alembic(engine, action, revision)


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    """A database session whose changes are all undone when the test ends."""
    with engine.connect() as connection:
        transaction = connection.begin()
        session = Session(bind=connection, join_transaction_mode="create_savepoint")
        try:
            yield session
        finally:
            session.close()
            transaction.rollback()
