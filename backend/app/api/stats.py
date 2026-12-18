"""Numbers for a course's instructor: students helped, how long they waited, busiest hours.

Every number is counted from the tables, so it's the same number a SQL query run by hand
would give for the resume. Visits count in the period they started (when the student
joined the line), and office hours in the period they were opened.
"""

from datetime import datetime, timedelta

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, Db, require_role
from app.models import EntryStatus, OfficeHoursSession, QueueEntry, Role

router = APIRouter(prefix="/courses", tags=["stats"])

LAST_WEEK = timedelta(days=7)


class HourCount(BaseModel):
    hour: int = Field(description="Hour of the day it started, 0 to 23, in the app's time zone.")
    students: int = Field(description="Students who joined the line in that hour.")


class Period(BaseModel):
    sessions: int = Field(description="Office hours opened.")
    joined: int = Field(description="Times a student joined the line.")
    students_helped: int = Field(description="Different students marked helped at least once.")
    visits_helped: int = Field(description="Visits marked helped.")
    no_shows: int = Field(description="Students called who didn't come.")
    average_wait_minutes: float | None = Field(
        description="From joining the line to being called, for everyone called. "
        "null when nobody was called."
    )
    busiest_hours: list[HourCount] = Field(
        description="When students joined, by hour of the day; hours with nobody are left out."
    )


class StatsOut(BaseModel):
    timezone: str = Field(description="The time zone of busiest_hours, such as America/Chicago.")
    last_week: Period = Field(description="The last 7 days, up to now.")
    all_time: Period


def period(db: Session, course_id: int, since: datetime | None, timezone: str) -> Period:
    in_course = OfficeHoursSession.course_id == course_id

    def in_period(column: ColumnElement[datetime]) -> list[ColumnElement[bool]]:
        return [] if since is None else [column >= since]

    sessions = db.scalar(
        select(func.count(OfficeHoursSession.id)).where(
            in_course, *in_period(OfficeHoursSession.opened_at)
        )
    )

    visits = (
        select(QueueEntry)
        .join(OfficeHoursSession, OfficeHoursSession.id == QueueEntry.session_id)
        .where(in_course, *in_period(QueueEntry.joined_at))
        .subquery()
    )
    helped = visits.c.status == EntryStatus.HELPED
    wait_seconds = func.extract("epoch", visits.c.called_at - visits.c.joined_at)
    joined, students_helped, visits_helped, no_shows, average_wait = db.execute(
        select(
            func.count(),
            func.count(visits.c.student_id.distinct()).filter(helped),
            func.count().filter(helped),
            func.count().filter(visits.c.status == EntryStatus.NO_SHOW),
            func.avg(wait_seconds).filter(visits.c.called_at.is_not(None)),
        )
    ).one()

    hour = func.extract("hour", func.timezone(timezone, visits.c.joined_at)).label("hour")
    by_hour = db.execute(select(hour, func.count()).group_by(hour).order_by(hour)).all()

    return Period(
        sessions=sessions or 0,
        joined=joined,
        students_helped=students_helped,
        visits_helped=visits_helped,
        no_shows=no_shows,
        average_wait_minutes=None if average_wait is None else round(float(average_wait) / 60, 1),
        busiest_hours=[HourCount(hour=int(h), students=n) for h, n in by_hour],
    )


@router.get("/{course_id}/stats")
def course_stats(course_id: int, user: CurrentUser, db: Db, request: Request) -> StatsOut:
    """The course's numbers for the last 7 days and since it began. The instructor only."""
    require_role(db, course_id, user, Role.INSTRUCTOR)
    timezone = request.app.state.settings.timezone
    now = db.scalar(select(func.now()))
    return StatsOut(
        timezone=timezone,
        last_week=period(db, course_id, now - LAST_WEEK, timezone),
        all_time=period(db, course_id, None, timezone),
    )
