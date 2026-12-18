"""The instructor's stats: who may see them, and that each number counts the right visits."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import EntryStatus, OfficeHoursSession, Place, QueueEntry, User

CALLED_STATUSES = {EntryStatus.CALLED, EntryStatus.HELPED, EntryStatus.NO_SHOW}
FINISHED_STATUSES = {EntryStatus.HELPED, EntryStatus.NO_SHOW, EntryStatus.LEFT}


def stats_of(course: SimpleNamespace) -> dict:
    response = course.instructor.get(f"/courses/{course.id}/stats")
    assert response.status_code == 200, response.text
    return response.json()


def now(db: Session) -> datetime:
    """The database's time for this test, which the stats count back from."""
    return db.scalar(select(func.now()))


def office_hours(
    db: Session, course: SimpleNamespace, opened: datetime, open_now: bool = False
) -> OfficeHoursSession:
    session = OfficeHoursSession(
        course_id=course.id,
        opened_by=course.users.ta.id,
        opened_at=opened,
        closed_at=None if open_now else opened + timedelta(hours=2),
    )
    db.add(session)
    db.flush()
    return session


def visit(
    db: Session,
    session: OfficeHoursSession,
    student: User,
    joined: datetime,
    status: EntryStatus,
    wait_minutes: float = 0,
) -> None:
    """A queue entry as it ends up: called after wait_minutes if its status says it was."""
    called = joined + timedelta(minutes=wait_minutes) if status in CALLED_STATUSES else None
    db.add(
        QueueEntry(
            session_id=session.id,
            student_id=student.id,
            topic="Recursion",
            place=Place.IN_PERSON,
            status=status,
            joined_at=joined,
            called_at=called,
            called_by=session.opened_by if called else None,
            finished_at=(called or joined) + timedelta(minutes=5)
            if status in FINISHED_STATUSES
            else None,
        )
    )
    db.flush()


# ---------- Who can see them ----------


def test_only_the_instructor_sees_the_stats(course: SimpleNamespace, anonymous: TestClient) -> None:
    path = f"/courses/{course.id}/stats"
    assert course.instructor.get(path).status_code == 200
    for who in ("ta", "student"):
        refused = getattr(course, who).get(path)
        assert refused.status_code == 403
        assert refused.json()["detail"] == "Only the instructor of this course can do this."
    assert course.outsider.get(path).status_code == 404
    assert course.outsider.get("/courses/999999/stats").status_code == 404
    assert anonymous.get(path).status_code == 401


# ---------- The numbers ----------


def test_a_new_course_has_nothing_to_count(course: SimpleNamespace) -> None:
    empty = {
        "sessions": 0,
        "joined": 0,
        "students_helped": 0,
        "visits_helped": 0,
        "no_shows": 0,
        "average_wait_minutes": None,
        "busiest_hours": [],
    }
    assert stats_of(course) == {
        "timezone": "America/Chicago",
        "last_week": empty,
        "all_time": empty,
    }


def test_each_number_counts_the_right_visits(
    db: Session,
    course: SimpleNamespace,
    make_user: Callable[[str], User],
    client_as: Callable[[User], TestClient],
) -> None:
    alex, sam, kim = (make_user(f"{name}@luc.edu") for name in ("alex", "sam", "kim"))
    today = now(db)

    # A month ago: Alex helped after 20 minutes, Sam called after 10 but didn't come.
    month_ago = today - timedelta(days=30)
    old = office_hours(db, course, month_ago)
    visit(db, old, alex, month_ago, EntryStatus.HELPED, wait_minutes=20)
    visit(db, old, sam, month_ago, EntryStatus.NO_SHOW, wait_minutes=10)

    # Two days ago: Alex helped twice (4 and 6 minutes), Sam left, Kim helped after 8.
    two_days_ago = today - timedelta(days=2)
    recent = office_hours(db, course, two_days_ago)
    visit(db, recent, alex, two_days_ago, EntryStatus.HELPED, wait_minutes=4)
    visit(db, recent, alex, two_days_ago, EntryStatus.HELPED, wait_minutes=6)
    visit(db, recent, sam, two_days_ago, EntryStatus.LEFT)
    visit(db, recent, kim, two_days_ago, EntryStatus.HELPED, wait_minutes=8)

    # Office hours open right now: Kim waiting, so not yet called.
    current = office_hours(db, course, today, open_now=True)
    visit(db, current, kim, today, EntryStatus.WAITING)

    # Another course's visits never count here.
    other = client_as(course.users.outsider).post(
        "/courses", json={"code": "COMP 363", "title": "Algorithms", "term": "Spring 2027"}
    )
    elsewhere = office_hours(db, SimpleNamespace(id=other.json()["id"], users=course.users), today)
    visit(db, elsewhere, alex, today, EntryStatus.HELPED, wait_minutes=60)

    stats = stats_of(course)
    last_week, all_time = stats["last_week"], stats["all_time"]

    assert last_week["sessions"] == 2
    assert last_week["joined"] == 5
    assert last_week["students_helped"] == 2  # Alex and Kim; Alex's two visits count once
    assert last_week["visits_helped"] == 3
    assert last_week["no_shows"] == 0
    assert last_week["average_wait_minutes"] == 6.0  # (4 + 6 + 8) / 3

    assert all_time["sessions"] == 3
    assert all_time["joined"] == 7
    assert all_time["students_helped"] == 2
    assert all_time["visits_helped"] == 4
    assert all_time["no_shows"] == 1
    assert all_time["average_wait_minutes"] == 9.6  # (20 + 10 + 4 + 6 + 8) / 5


def test_a_visit_just_over_a_week_old_counts_only_in_all_time(
    db: Session, course: SimpleNamespace
) -> None:
    eight_days_ago = now(db) - timedelta(days=8)
    session = office_hours(db, course, eight_days_ago)
    visit(db, session, course.users.student, eight_days_ago, EntryStatus.HELPED, wait_minutes=3)

    stats = stats_of(course)
    assert stats["last_week"]["joined"] == 0
    assert stats["last_week"]["sessions"] == 0
    assert stats["all_time"]["joined"] == 1
    assert stats["all_time"]["average_wait_minutes"] == 3.0


def test_busiest_hours_are_in_chicago_time_through_daylight_saving(
    db: Session, course: SimpleNamespace, make_user: Callable[[str], User]
) -> None:
    students = [make_user(f"student{n}@luc.edu") for n in range(4)]
    winter = office_hours(db, course, datetime(2026, 2, 10, 15, 0, tzinfo=UTC))
    summer = office_hours(db, course, datetime(2026, 7, 1, 15, 0, tzinfo=UTC))
    # 15:30 UTC is 9:30 AM in Chicago in February (UTC-6) and 10:30 AM in July (UTC-5).
    visit(db, winter, students[0], datetime(2026, 2, 10, 15, 30, tzinfo=UTC), EntryStatus.LEFT)
    visit(db, winter, students[1], datetime(2026, 2, 10, 15, 45, tzinfo=UTC), EntryStatus.LEFT)
    visit(db, winter, students[2], datetime(2026, 2, 10, 20, 10, tzinfo=UTC), EntryStatus.LEFT)
    visit(db, summer, students[3], datetime(2026, 7, 1, 15, 30, tzinfo=UTC), EntryStatus.LEFT)

    assert stats_of(course)["all_time"]["busiest_hours"] == [
        {"hour": 9, "students": 2},
        {"hour": 10, "students": 1},
        {"hour": 14, "students": 1},
    ]


def test_the_time_zone_must_be_a_real_one() -> None:
    assert Settings(timezone="America/New_York").timezone == "America/New_York"
    with pytest.raises(ValidationError, match="isn't a time zone"):
        Settings(timezone="Chicago")
