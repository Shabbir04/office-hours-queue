"""Checks the migrations, and that the database itself enforces the rules in docs/spec.md."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, delete, func, inspect, text
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Base,
    Course,
    CourseMember,
    EntryStatus,
    OfficeHoursSession,
    Place,
    QueueEntry,
    Role,
    User,
)

TABLES = {"users", "courses", "course_members", "office_hours_sessions", "queue_entries"}


def add[T](db: Session, row: T) -> T:
    db.add(row)
    db.flush()
    return row


@contextmanager
def refused(db: Session, error: type[Exception] = IntegrityError) -> Iterator[None]:
    """Expect the database to refuse what happens inside the block, then carry on."""
    with pytest.raises(error), db.begin_nested():
        yield
        db.flush()


@pytest.fixture
def data(db: Session) -> SimpleNamespace:
    """A TA, a student, a course and an open session."""
    ta = add(db, User(email="ta@luc.edu"))
    student = add(db, User(email="student@luc.edu"))
    course = add(
        db,
        Course(
            code="COMP 101",
            title="Test course",
            term="Spring 2027",
            join_code="TEST2345",
            created_by=ta.id,
        ),
    )
    session = add(db, OfficeHoursSession(course_id=course.id, opened_by=ta.id))
    return SimpleNamespace(ta=ta, student=student, course=course, session=session)


def entry(data: SimpleNamespace, **changes: object) -> QueueEntry:
    fields = {
        "session_id": data.session.id,
        "student_id": data.student.id,
        "topic": "Lab 4, question 2",
        "place": Place.ZOOM,
    }
    return QueueEntry(**(fields | changes))


# ---------- Migrations ----------


def test_migrations_match_the_models(engine: Engine) -> None:
    with engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        differences = compare_metadata(context, Base.metadata)
    assert differences == [], "models.py changed without a migration: run alembic revision"


def test_migrations_can_be_undone_and_redone(
    engine: Engine, migrate: Callable[[str, str], None]
) -> None:
    migrate("downgrade", "base")
    assert set(inspect(engine).get_table_names()) == {"alembic_version"}

    migrate("upgrade", "head")
    assert TABLES <= set(inspect(engine).get_table_names())


# ---------- Rules from the spec ----------


def test_a_student_has_one_active_spot_per_session(db: Session, data: SimpleNamespace) -> None:
    first = add(db, entry(data))
    db.refresh(first)
    assert first.status == EntryStatus.WAITING
    assert first.joined_at is not None

    with refused(db):
        db.add(entry(data, topic="Another question"))

    # Once the first visit is finished, the student can line up again.
    first.status = EntryStatus.HELPED
    first.called_at = func.now()
    first.called_by = data.ta.id
    first.finished_at = func.now()
    db.flush()
    add(db, entry(data, topic="Another question"))


def test_a_course_has_one_open_session_at_a_time(db: Session, data: SimpleNamespace) -> None:
    with refused(db):
        db.add(OfficeHoursSession(course_id=data.course.id, opened_by=data.ta.id))

    data.session.closed_at = func.now()
    db.flush()
    add(db, OfficeHoursSession(course_id=data.course.id, opened_by=data.ta.id))


def test_place_status_and_role_take_only_known_values(db: Session, data: SimpleNamespace) -> None:
    ids = {"session": data.session.id, "student": data.student.id, "course": data.course.id}
    with refused(db):
        db.execute(
            text(
                "INSERT INTO queue_entries (session_id, student_id, topic, place) "
                "VALUES (:session, :student, 'Lab 4', 'moon')"
            ),
            ids,
        )
    with refused(db):
        db.execute(
            text(
                "INSERT INTO queue_entries (session_id, student_id, topic, place, status) "
                "VALUES (:session, :student, 'Lab 4', 'zoom', 'lost')"
            ),
            ids,
        )
    with refused(db):
        db.execute(
            text(
                "INSERT INTO course_members (course_id, user_id, role) "
                "VALUES (:course, :student, 'owner')"
            ),
            ids,
        )


def test_a_topic_needs_text_and_fits_200_characters(db: Session, data: SimpleNamespace) -> None:
    with refused(db):
        db.add(entry(data, topic="   "))
    with refused(db, DataError):
        db.add(entry(data, topic="x" * 201))
    add(db, entry(data, topic="x" * 200))


def test_status_and_timestamps_must_agree(db: Session, data: SimpleNamespace) -> None:
    with refused(db):  # called, but no record of when or by whom
        db.add(entry(data, status=EntryStatus.CALLED))
    with refused(db):  # a call time without the TA who called
        db.add(entry(data, status=EntryStatus.CALLED, called_at=func.now()))
    with refused(db):  # helped, but never marked finished
        db.add(entry(data, status=EntryStatus.HELPED, called_at=func.now(), called_by=data.ta.id))
    with refused(db):  # still waiting, yet marked finished
        db.add(entry(data, finished_at=func.now()))
    # A student who leaves while waiting is finished without being called.
    add(db, entry(data, status=EntryStatus.LEFT, finished_at=func.now()))


def test_emails_are_unique_and_lowercase(db: Session) -> None:
    add(db, User(email="a@luc.edu"))
    with refused(db):
        db.add(User(email="a@luc.edu"))
    with refused(db):
        db.add(User(email="B@luc.edu"))


def test_one_membership_per_person_per_course(db: Session, data: SimpleNamespace) -> None:
    add(db, CourseMember(course_id=data.course.id, user_id=data.student.id, role=Role.STUDENT))
    with refused(db):
        db.execute(
            text("INSERT INTO course_members (course_id, user_id, role) VALUES (:c, :u, 'ta')"),
            {"c": data.course.id, "u": data.student.id},
        )


def test_join_codes_are_unique(db: Session, data: SimpleNamespace) -> None:
    with refused(db):
        db.add(
            Course(
                code="COMP 102",
                title="Another course",
                term="Spring 2027",
                join_code=data.course.join_code,
                created_by=data.ta.id,
            )
        )


def test_deleting_a_course_deletes_its_members_sessions_and_entries(
    db: Session, data: SimpleNamespace
) -> None:
    add(db, CourseMember(course_id=data.course.id, user_id=data.student.id, role=Role.STUDENT))
    add(db, entry(data))

    db.execute(delete(Course).where(Course.id == data.course.id))

    counts = db.execute(
        text(
            "SELECT (SELECT count(*) FROM course_members), "
            "(SELECT count(*) FROM office_hours_sessions), "
            "(SELECT count(*) FROM queue_entries)"
        )
    ).one()
    assert tuple(counts) == (0, 0, 0)
