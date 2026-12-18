"""Database tables.

Alembic compares these classes with the database to write migrations, and a
test checks that the migrations and these classes still match.
The rules from docs/spec.md are database constraints, so the database refuses
bad data even if the Python code has a bug.
"""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Identity,
    Index,
    MetaData,
    String,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Fixed names for indexes and constraints, so later migrations can find them.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

TOPIC_MAX_LENGTH = 200


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Role(StrEnum):
    STUDENT = "student"
    TA = "ta"
    INSTRUCTOR = "instructor"


class Place(StrEnum):
    IN_PERSON = "in_person"
    ZOOM = "zoom"


class EntryStatus(StrEnum):
    WAITING = "waiting"
    CALLED = "called"
    HELPED = "helped"
    NO_SHOW = "no_show"
    LEFT = "left"


def text_enum(enum_class: type[StrEnum], name: str) -> Enum:
    """Store an enum as text plus a CHECK constraint, not as a Postgres ENUM type.

    Adding a value later is then a small migration instead of a hard one.
    """
    return Enum(
        enum_class,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=20,
        values_callable=lambda members: [member.value for member in members],
        validate_strings=True,
    )


def created_now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        # The app lowercases emails, so "A@luc.edu" and "a@luc.edu" can't become two users.
        CheckConstraint("email = lower(email)", name="email_lowercase"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = created_now()


class Course(Base):
    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    code: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    term: Mapped[str] = mapped_column(String(40))
    join_code: Mapped[str] = mapped_column(String(16), unique=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created_now()


class CourseMember(Base):
    """One row per person per course. The role belongs to the course, not the person."""

    __tablename__ = "course_members"

    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    role: Mapped[Role] = mapped_column(text_enum(Role, "role"))


class OfficeHoursSession(Base):
    __tablename__ = "office_hours_sessions"
    __table_args__ = (
        CheckConstraint("closed_at IS NULL OR closed_at >= opened_at", name="closed_after_opened"),
        # A course has at most one open session at a time.
        Index(
            "uq_office_hours_sessions_one_open_per_course",
            "course_id",
            unique=True,
            postgresql_where=text("closed_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    opened_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    opened_at: Mapped[datetime] = created_now()
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class QueueEntry(Base):
    __tablename__ = "queue_entries"
    __table_args__ = (
        CheckConstraint("btrim(topic) <> ''", name="topic_not_blank"),
        # These three keep each row's status and timestamps consistent with each other.
        CheckConstraint(
            "(called_at IS NULL) = (called_by IS NULL)", name="called_at_and_by_together"
        ),
        CheckConstraint(
            "status NOT IN ('called', 'helped', 'no_show') OR called_at IS NOT NULL",
            name="called_statuses_have_called_at",
        ),
        CheckConstraint(
            "(finished_at IS NOT NULL) = (status IN ('helped', 'no_show', 'left'))",
            name="finished_at_matches_status",
        ),
        # A student can have only one active spot per session.
        Index(
            "uq_queue_entries_one_active_spot",
            "session_id",
            "student_id",
            unique=True,
            postgresql_where=text("status IN ('waiting', 'called')"),
        ),
        # Speeds up "who is next" and "how many are ahead of me".
        Index(
            "ix_queue_entries_waiting_order",
            "session_id",
            "joined_at",
            "id",
            postgresql_where=text("status = 'waiting'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("office_hours_sessions.id", ondelete="CASCADE")
    )
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    topic: Mapped[str] = mapped_column(String(TOPIC_MAX_LENGTH))
    place: Mapped[Place] = mapped_column(text_enum(Place, "place"))
    status: Mapped[EntryStatus] = mapped_column(
        text_enum(EntryStatus, "status"), server_default=EntryStatus.WAITING.value
    )
    joined_at: Mapped[datetime] = created_now()
    called_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    called_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LoginToken(Base):
    """A magic sign-in link. Only a hash of the token is stored, and it works once."""

    __tablename__ = "login_tokens"
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        # For the "how many links did this address ask for lately" rate limit.
        Index("ix_login_tokens_email_created_at", "email", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    email: Mapped[str] = mapped_column(String(254))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = created_now()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuthSession(Base):
    """A signed-in browser. The cookie holds a random token; only its hash is stored."""

    __tablename__ = "auth_sessions"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = created_now()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
