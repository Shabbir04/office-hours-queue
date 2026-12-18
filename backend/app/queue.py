"""What each person sees of a queue.

TAs see everyone waiting and everyone called, in order, with names and topics.
A student sees only their own spot and how many people are ahead of them.
The REST endpoints and the live WebSocket updates both build their answers here.
"""

from datetime import datetime

from pydantic import BaseModel, Field
from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session

from app.models import EntryStatus, OfficeHoursSession, Place, QueueEntry, User

ACTIVE = (EntryStatus.WAITING, EntryStatus.CALLED)

# First come, first served. The id breaks ties between students who joined in the same instant.
QUEUE_ORDER = (QueueEntry.joined_at, QueueEntry.id)


class EntryOut(BaseModel):
    """One person in line, as TAs see them."""

    id: int
    student_id: int
    student_name: str | None
    student_email: str
    topic: str
    place: Place
    status: EntryStatus
    position: int | None = Field(description="1 for the next student; empty once called.")
    joined_at: datetime
    called_at: datetime | None
    called_by: int | None


class QueueOut(BaseModel):
    """The whole queue, for TAs and the instructor."""

    session_id: int
    open: bool
    called: list[EntryOut] = Field(description="Called and not yet marked, oldest call first.")
    waiting: list[EntryOut] = Field(description="Still waiting, next student first.")


class SpotOut(BaseModel):
    """A student's own place in line. Never includes anyone else's name or topic."""

    entry_id: int
    session_id: int
    status: EntryStatus
    position: int | None = Field(description="Your place in line; empty once you're called.")
    ahead: int = Field(description="How many people will be called before you.")
    topic: str
    place: Place
    joined_at: datetime
    called_at: datetime | None


def entry_out(entry: QueueEntry, student: User, position: int | None) -> EntryOut:
    return EntryOut(
        id=entry.id,
        student_id=student.id,
        student_name=student.name,
        student_email=student.email,
        topic=entry.topic,
        place=entry.place,
        status=entry.status,
        position=position,
        joined_at=entry.joined_at,
        called_at=entry.called_at,
        called_by=entry.called_by,
    )


def staff_view(db: Session, session: OfficeHoursSession) -> QueueOut:
    rows = db.execute(
        select(QueueEntry, User)
        .join(User, User.id == QueueEntry.student_id)
        .where(QueueEntry.session_id == session.id, QueueEntry.status.in_(ACTIVE))
        .order_by(*QUEUE_ORDER)
    ).all()
    waiting = [row for row in rows if row[0].status == EntryStatus.WAITING]
    called = sorted(
        (row for row in rows if row[0].status == EntryStatus.CALLED),
        key=lambda row: (row[0].called_at, row[0].id),
    )
    return QueueOut(
        session_id=session.id,
        open=session.closed_at is None,
        called=[entry_out(entry, student, None) for entry, student in called],
        waiting=[entry_out(entry, student, n) for n, (entry, student) in enumerate(waiting, 1)],
    )


def active_entry(db: Session, session_id: int, student_id: int) -> QueueEntry | None:
    return db.scalar(
        select(QueueEntry).where(
            QueueEntry.session_id == session_id,
            QueueEntry.student_id == student_id,
            QueueEntry.status.in_(ACTIVE),
        )
    )


def student_view(db: Session, session_id: int, student_id: int) -> SpotOut | None:
    """The student's spot, or None if they're not in line."""
    entry = active_entry(db, session_id, student_id)
    if entry is None:
        return None
    ahead = 0
    if entry.status == EntryStatus.WAITING:
        ahead = db.scalar(
            select(func.count()).where(
                QueueEntry.session_id == session_id,
                QueueEntry.status == EntryStatus.WAITING,
                tuple_(*QUEUE_ORDER) < tuple_(entry.joined_at, entry.id),
            )
        )
    return SpotOut(
        entry_id=entry.id,
        session_id=session_id,
        status=entry.status,
        position=ahead + 1 if entry.status == EntryStatus.WAITING else None,
        ahead=ahead,
        topic=entry.topic,
        place=entry.place,
        joined_at=entry.joined_at,
        called_at=entry.called_at,
    )
