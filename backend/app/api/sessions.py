"""Office-hours sessions: open one, see the open one, close it."""

from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.api.deps import MEMBERS, STAFF, CurrentUser, Db, require_role, require_session_role
from app.db import broken_rule
from app.live import queue_changed
from app.models import EntryStatus, OfficeHoursSession, QueueEntry

router = APIRouter(tags=["sessions"])


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    course_id: int
    opened_at: datetime
    closed_at: datetime | None


@router.post(
    "/courses/{course_id}/sessions",
    status_code=status.HTTP_201_CREATED,
    responses={409: {"description": "The course already has an open session."}},
)
def open_session(course_id: int, user: CurrentUser, db: Db) -> SessionOut:
    """Open office hours for the course. TAs and the instructor."""
    require_role(db, course_id, user, *STAFF)

    session = OfficeHoursSession(course_id=course_id, opened_by=user.id)
    try:
        # The database allows one open session per course, even if two TAs press Open at once.
        with db.begin_nested():
            db.add(session)
            db.flush()
    except IntegrityError as error:
        if broken_rule(error) != "uq_office_hours_sessions_one_open_per_course":
            raise
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This course already has an open session."
        ) from None
    queue_changed(db, course_id)
    db.commit()
    return SessionOut.model_validate(session)


@router.get("/courses/{course_id}/sessions/current")
def current_session(course_id: int, user: CurrentUser, db: Db) -> SessionOut | None:
    """The course's open session, or null when office hours aren't open. Any member."""
    require_role(db, course_id, user, *MEMBERS)

    session = db.scalar(
        select(OfficeHoursSession).where(
            OfficeHoursSession.course_id == course_id, OfficeHoursSession.closed_at.is_(None)
        )
    )
    return SessionOut.model_validate(session) if session else None


@router.post(
    "/sessions/{session_id}/close",
    responses={409: {"description": "The session is already closed."}},
)
def close_session(session_id: int, user: CurrentUser, db: Db) -> SessionOut:
    """Close office hours. TAs and the instructor.

    Students still waiting are marked `left`. A student who was already called keeps
    that status, so the TA can still mark them helped or no-show.
    """
    session = require_session_role(db, session_id, user, *STAFF)

    # "WHERE closed_at IS NULL" makes closing happen once, even if two TAs press Close at once.
    closed = db.scalar(
        update(OfficeHoursSession)
        .where(OfficeHoursSession.id == session_id, OfficeHoursSession.closed_at.is_(None))
        .values(closed_at=func.now())
        .returning(OfficeHoursSession.id)
    )
    if closed is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This session is already closed.")

    db.execute(
        update(QueueEntry)
        .where(QueueEntry.session_id == session_id, QueueEntry.status == EntryStatus.WAITING)
        .values(status=EntryStatus.LEFT, finished_at=func.now())
    )
    queue_changed(db, session.course_id)
    db.commit()
    return SessionOut.model_validate(session)
