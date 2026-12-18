"""Queue entries: students join and leave; TAs call the next student and finish with them."""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.api.deps import STAFF, CurrentUser, Db, require_role, require_session_role
from app.api.fields import required_text
from app.db import broken_rule
from app.live import queue_changed
from app.models import (
    TOPIC_MAX_LENGTH,
    EntryStatus,
    OfficeHoursSession,
    Place,
    QueueEntry,
    Role,
    User,
)
from app.queue import (
    QUEUE_ORDER,
    EntryOut,
    QueueOut,
    SpotOut,
    active_entry,
    entry_out,
    staff_view,
    student_view,
)

router = APIRouter(tags=["queue"])


class EntryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: Annotated[str, required_text(TOPIC_MAX_LENGTH), Field(examples=["Lab 4, question 2"])]
    place: Place


class EntryFinish(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal[EntryStatus.HELPED, EntryStatus.NO_SHOW]


def lock_session(db: Db, session_id: int) -> OfficeHoursSession:
    """Read the session and hold it until this request commits.

    Closing a session updates the same row, so a student can't slip into a session
    in the moment it closes and be left waiting in a closed queue.
    """
    return db.scalars(
        select(OfficeHoursSession)
        .where(OfficeHoursSession.id == session_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    ).one()


def course_id_of(db: Db, session_id: int) -> int:
    return db.get_one(OfficeHoursSession, session_id).course_id


def finished_entry_out(db: Db, entry_id: int) -> EntryOut:
    entry = db.get_one(QueueEntry, entry_id)
    return entry_out(entry, db.get_one(User, entry.student_id), None)


@router.post(
    "/sessions/{session_id}/entries",
    status_code=status.HTTP_201_CREATED,
    responses={409: {"description": "The session is closed, or you're already in line."}},
)
def join_queue(session_id: int, body: EntryCreate, user: CurrentUser, db: Db) -> SpotOut:
    """Join the queue with a topic and a place. Students only."""
    require_session_role(db, session_id, user, Role.STUDENT)
    if lock_session(db, session_id).closed_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This session has closed.")

    entry = QueueEntry(
        session_id=session_id, student_id=user.id, topic=body.topic, place=body.place
    )
    try:
        # The database allows one active spot per student per session.
        with db.begin_nested():
            db.add(entry)
            db.flush()
    except IntegrityError as error:
        if broken_rule(error) != "uq_queue_entries_one_active_spot":
            raise
        raise HTTPException(status.HTTP_409_CONFLICT, "You're already in this queue.") from None
    queue_changed(db, course_id_of(db, session_id))
    db.commit()
    return student_view(db, session_id, user.id)


@router.get("/sessions/{session_id}/entries")
def list_queue(session_id: int, user: CurrentUser, db: Db) -> QueueOut:
    """The full queue in order, with names and topics. TAs and the instructor."""
    session = require_session_role(db, session_id, user, *STAFF)
    return staff_view(db, session)


@router.get("/sessions/{session_id}/entries/me")
def my_spot(session_id: int, user: CurrentUser, db: Db) -> SpotOut | None:
    """Your spot and how many people are ahead of you, or null if you're not in line."""
    require_session_role(db, session_id, user, Role.STUDENT)
    return student_view(db, session_id, user.id)


@router.delete(
    "/sessions/{session_id}/entries/me",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "You're not in this queue."}},
)
def leave_queue(session_id: int, user: CurrentUser, db: Db) -> None:
    """Leave the queue. Students only."""
    session = require_session_role(db, session_id, user, Role.STUDENT)
    entry = active_entry(db, session_id, user.id)
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "You're not in this queue.")
    entry.status = EntryStatus.LEFT
    entry.finished_at = func.now()
    queue_changed(db, session.course_id)
    db.commit()


@router.post(
    "/sessions/{session_id}/call-next",
    responses={409: {"description": "No one is waiting."}},
)
def call_next(session_id: int, user: CurrentUser, db: Db, request: Request) -> EntryOut:
    """Call the student who has waited longest. TAs and the instructor."""
    session = require_session_role(db, session_id, user, *STAFF)

    # SKIP LOCKED: if two TAs press Call next at once, they get two different students.
    entry = db.scalar(
        select(QueueEntry)
        .where(QueueEntry.session_id == session_id, QueueEntry.status == EntryStatus.WAITING)
        .order_by(*QUEUE_ORDER)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if entry is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "No one is waiting.")
    entry.status = EntryStatus.CALLED
    entry.called_at = func.now()
    entry.called_by = user.id
    queue_changed(db, session.course_id)
    db.commit()
    called = finished_entry_out(db, entry.id)
    if called.called_at is not None:
        wait = (called.called_at - called.joined_at).total_seconds()
        request.app.state.metrics.queue_wait.observe(max(wait, 0))
    return called


@router.patch(
    "/entries/{entry_id}",
    responses={409: {"description": "The student hasn't been called, or is already marked."}},
)
def finish_entry(entry_id: int, body: EntryFinish, user: CurrentUser, db: Db) -> EntryOut:
    """Mark a called student `helped` or `no_show`. TAs and the instructor."""
    entry = db.get(QueueEntry, entry_id)
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Entry not found.")
    session = db.get_one(OfficeHoursSession, entry.session_id)
    require_role(db, session.course_id, user, *STAFF, not_found="Entry not found.")

    # Only a called student can be marked, and only once, even if two TAs press at once.
    marked = db.scalar(
        update(QueueEntry)
        .where(QueueEntry.id == entry_id, QueueEntry.status == EntryStatus.CALLED)
        .values(status=body.status, finished_at=func.now())
        .returning(QueueEntry.id)
    )
    if marked is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Only a student who has been called can be marked."
        )
    queue_changed(db, session.course_id)
    db.commit()
    return finished_entry_out(db, entry_id)
