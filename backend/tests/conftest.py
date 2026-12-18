import os
import re
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI, Header
from fastapi.testclient import TestClient
from sqlalchemy import URL, Engine, create_engine, func, make_url, text
from sqlalchemy.orm import Session, sessionmaker

from app.auth import SESSION_COOKIE, get_current_user, hash_token, new_token
from app.config import Settings
from app.db import get_db
from app.mail import Mailer
from app.main import API_PREFIX, create_app
from app.models import AuthSession, Base, User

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


# ---------- Calling the API as someone ----------

BASE_URL = f"http://testserver{API_PREFIX}"


@pytest.fixture
def make_user(db: Session) -> Callable[[str], User]:
    """Add a user to the test database, e.g. make_user("ta@luc.edu")."""

    def make(email: str) -> User:
        user = User(email=email)
        db.add(user)
        db.flush()
        return user

    return make


@pytest.fixture
def test_clients() -> Iterator[list[TestClient]]:
    """Closes every test client a test made."""
    clients: list[TestClient] = []
    yield clients
    for client in clients:
        client.close()


def app_on_test_database(db: Session) -> FastAPI:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    return app


@pytest.fixture
def client_as(db: Session, test_clients: list[TestClient]) -> Callable[[User], TestClient]:
    """A test client that calls the API as the given user: client_as(student).get("/courses").

    Only tests can pick the user this way. The real app has no such header.
    """
    app = app_on_test_database(db)

    def test_user(x_test_user: Annotated[int, Header()]) -> User:
        return db.get_one(User, x_test_user)

    app.dependency_overrides[get_current_user] = test_user

    def make(user: User) -> TestClient:
        client = TestClient(app, base_url=BASE_URL, headers={"X-Test-User": str(user.id)})
        test_clients.append(client)
        return client

    return make


@pytest.fixture
def anonymous(db: Session, test_clients: list[TestClient]) -> TestClient:
    """A test client with nobody signed in, going through the app's real sign-in check."""
    client = TestClient(app_on_test_database(db), base_url=BASE_URL)
    test_clients.append(client)
    return client


# ---------- A course with people in it ----------


@pytest.fixture
def course(
    make_user: Callable[[str], User], client_as: Callable[[User], TestClient]
) -> SimpleNamespace:
    """A course set up through the API: its instructor, a TA, a student, and an outsider.

    course.student is a test client signed in as the student; course.users.student is the user.
    """
    users = SimpleNamespace(
        **{
            name: make_user(f"{name}@luc.edu")
            for name in ("instructor", "ta", "student", "outsider")
        }
    )
    clients = {name: client_as(user) for name, user in vars(users).items()}

    created = clients["instructor"].post(
        "/courses",
        json={"code": "COMP 330", "title": "Software Engineering", "term": "Spring 2027"},
    )
    assert created.status_code == 201
    course_id, join_code = created.json()["id"], created.json()["join_code"]
    added = clients["instructor"].post(f"/courses/{course_id}/tas", json={"email": "ta@luc.edu"})
    assert added.status_code == 201
    assert clients["student"].post(f"/courses/join/{join_code}").status_code == 201

    return SimpleNamespace(id=course_id, join_code=join_code, users=users, **clients)


# ---------- Real sign-in, as a browser does it ----------


class FakeMailer:
    """Keeps sent emails in a list instead of sending them."""

    def __init__(self) -> None:
        self.sent: list[SimpleNamespace] = []

    def send(self, to: str, subject: str, body: str) -> None:
        self.sent.append(SimpleNamespace(to=to, subject=subject, body=body))


@pytest.fixture
def mailbox() -> FakeMailer:
    return FakeMailer()


@pytest.fixture
def browser(
    db: Session, mailbox: FakeMailer, test_clients: list[TestClient]
) -> Callable[..., TestClient]:
    """A new browser: no test header, the app's real sign-in check, and its own cookies.

    browser(app_url="https://...") makes one for an app with other settings, and
    browser(mailer=...) one with another way of sending email.
    """

    def make(mailer: Mailer | None = None, **settings: object) -> TestClient:
        settings = {"app_url": "http://testserver"} | settings
        app = create_app(Settings(**settings), mailer or mailbox)
        app.dependency_overrides[get_db] = lambda: db
        client = TestClient(app, base_url=BASE_URL)
        test_clients.append(client)
        return client

    return make


# ---------- Real commits, for live updates ----------


@pytest.fixture
def committed(engine: Engine) -> Iterator[sessionmaker[Session]]:
    """Database sessions that really commit.

    Live updates need this: PostgreSQL sends a NOTIFY only when a transaction commits,
    and the `db` fixture never commits. Every table is emptied when the test ends.
    """
    yield sessionmaker(engine)
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture
def live_app(
    engine: Engine, committed: sessionmaker[Session], mailbox: FakeMailer
) -> Iterator[TestClient]:
    """The whole app, listening for queue changes on the test database, as it runs live.

    Pings come every 0.2 seconds, so a test that waits for an update that never
    comes fails quickly instead of hanging.
    """
    settings = Settings(
        app_url="http://testserver",
        database_url=engine.url.render_as_string(hide_password=False),
        live_ping_seconds=0.2,
    )
    app = create_app(settings, mailbox)

    def real_db() -> Iterator[Session]:
        with committed() as session:
            yield session

    app.dependency_overrides[get_db] = real_db
    app.state.open_db = committed
    # Entering the client runs the app's startup, which starts the listener.
    with TestClient(app, base_url=BASE_URL) as client:
        yield client


# ---------- Signed-in people and a course, for tests with real commits ----------


def sign_in(committed: sessionmaker[Session], email: str) -> dict[str, str]:
    """A signed-in browser's Cookie header, made without the email round trip."""
    token = new_token()
    with committed() as db:
        user = User(email=email, name=email.split("@")[0].title())
        db.add(user)
        db.flush()
        db.add(
            AuthSession(
                user_id=user.id,
                token_hash=hash_token(token),
                expires_at=func.now() + timedelta(days=1),
            )
        )
        db.commit()
    return {"Cookie": f"{SESSION_COOKIE}={token}"}


@pytest.fixture
def people(live_app: TestClient, committed: sessionmaker[Session]) -> SimpleNamespace:
    """An instructor, a TA, a student and an outsider, and a course with office hours open."""
    p = SimpleNamespace(
        instructor=sign_in(committed, "prof@luc.edu"),
        ta=sign_in(committed, "ta@luc.edu"),
        student=sign_in(committed, "ana@luc.edu"),
        other_student=sign_in(committed, "ben@luc.edu"),
        outsider=sign_in(committed, "out@luc.edu"),
    )
    course = live_app.post(
        "/courses",
        json={"code": "COMP 330", "title": "Software Eng", "term": "Spring 2027"},
        headers=p.instructor,
    ).json()
    assert live_app.post(
        f"/courses/{course['id']}/tas", json={"email": "ta@luc.edu"}, headers=p.instructor
    ).is_success
    for student in (p.student, p.other_student):
        assert live_app.post(f"/courses/join/{course['join_code']}", headers=student).is_success
    session = live_app.post(f"/courses/{course['id']}/sessions", headers=p.ta).json()
    p.course_id, p.session_id = course["id"], session["id"]
    return p
