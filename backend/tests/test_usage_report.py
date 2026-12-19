"""scripts/usage-report.sql, the numbers for the build plan's metrics table: each one counts
the right visits."""

import re
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import EntryStatus, OfficeHoursSession, Place, QueueEntry, User

REPORT = Path(__file__).resolve().parents[2] / "scripts" / "usage-report.sql"


def run_report(db: Session) -> tuple[dict[str, str | None], list[dict]]:
    lines = REPORT.read_text().splitlines()
    sql = "\n".join(line for line in lines if not line.lstrip().startswith("--"))
    statements = [s for s in sql.split(";") if s.strip()]
    assert len(statements) == 2
    connection = db.connection()
    totals = {row.metric: row.value for row in connection.exec_driver_sql(statements[0])}
    courses = [dict(row._mapping) for row in connection.exec_driver_sql(statements[1])]
    return totals, courses


def office_hours(db: Session, course: SimpleNamespace, opened: datetime) -> OfficeHoursSession:
    session = OfficeHoursSession(
        course_id=course.id,
        opened_by=course.users.ta.id,
        opened_at=opened,
        closed_at=opened + timedelta(hours=2),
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
    wait_minutes: float | None = None,
) -> None:
    """A finished queue entry, called after wait_minutes unless that's None."""
    called = None if wait_minutes is None else joined + timedelta(minutes=wait_minutes)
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
            finished_at=(called or joined) + timedelta(minutes=5),
        )
    )
    db.flush()


def test_an_empty_database_reports_zeros_and_no_waits(db: Session) -> None:
    totals, courses = run_report(db)

    assert totals["Students served (helped at least once)"] == "0"
    assert totals["Sessions run"] == "0"
    assert totals["Average wait, all time (minutes)"] is None
    assert totals["First visit (Chicago date)"] is None
    assert courses == []


def test_each_number_counts_the_right_visits(
    db: Session, course: SimpleNamespace, make_user: Callable[[str], User]
) -> None:
    start = db.scalar(select(func.now())) - timedelta(days=30)
    student, other, third = course.users.student, make_user("b@luc.edu"), make_user("c@luc.edu")

    # Week 1: waits of 10 and 6 minutes.
    first = office_hours(db, course, start)
    visit(db, first, student, start, EntryStatus.HELPED, wait_minutes=10)
    visit(db, first, other, start, EntryStatus.NO_SHOW, wait_minutes=6)
    # Three weeks later: waits of 2 and 4 minutes, and someone who left before being called.
    later = office_hours(db, course, start + timedelta(days=20))
    visit(db, later, student, start + timedelta(days=20), EntryStatus.HELPED, wait_minutes=2)
    visit(db, later, third, start + timedelta(days=20), EntryStatus.HELPED, wait_minutes=4)
    visit(db, later, make_user("d@luc.edu"), start + timedelta(days=20), EntryStatus.LEFT)

    totals, courses = run_report(db)

    assert totals["Students served (helped at least once)"] == "2"
    assert totals["Visits helped"] == "3"
    assert totals["No-shows"] == "1"
    assert totals["Sessions run"] == "2"
    assert totals["TAs who called a student"] == "1"
    assert totals["Courses with a session"] == "1"
    assert totals["Average wait, all time (minutes)"] == "5.5"
    assert totals["Average wait, first 2 weeks (minutes)"] == "8.0"
    assert totals["Average wait, last 2 weeks (minutes)"] == "3.0"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", totals["Last visit (Chicago date)"] or "")
    assert courses == [
        {
            "code": "COMP 330",
            "term": "Spring 2027",
            "sessions": 2,
            "weeks_with_a_session": 2,
            "students_helped": 2,
            "average_wait_minutes": courses[0]["average_wait_minutes"],
        }
    ]
    assert float(courses[0]["average_wait_minutes"]) == 5.5
