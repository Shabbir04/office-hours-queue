"""Courses: create one, join one, and manage its TAs and members."""

import re
import secrets
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Response, status
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError

from app.api.deps import STAFF, CurrentUser, Db, require_role
from app.models import (
    Course,
    CourseMember,
    EntryStatus,
    OfficeHoursSession,
    QueueEntry,
    Role,
    User,
)

router = APIRouter(prefix="/courses", tags=["courses"])

# No 0/O or 1/I/L, so a code read aloud or copied from a projector comes out right.
JOIN_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
JOIN_CODE_LENGTH = 8
LUC_EMAIL = re.compile(r"[a-z0-9._%+-]+@luc\.edu")


def new_join_code() -> str:
    return "".join(secrets.choice(JOIN_CODE_ALPHABET) for _ in range(JOIN_CODE_LENGTH))


def required_text(max_length: int) -> StringConstraints:
    """Surrounding spaces are removed, and the field can't be left blank."""
    return StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length)


class CourseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Annotated[str, required_text(20), Field(examples=["COMP 330"])]
    title: Annotated[str, required_text(200), Field(examples=["Software Engineering"])]
    term: Annotated[str, required_text(40), Field(examples=["Spring 2027"])]


class CourseOut(BaseModel):
    id: int
    code: str
    title: str
    term: str
    role: Role = Field(description="Your role in this course.")
    join_code: str | None = Field(description="Shown to the course's TAs and instructor only.")


class TaCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Annotated[
        str,
        StringConstraints(strip_whitespace=True, to_lower=True, max_length=254),
        Field(examples=["ta@luc.edu"]),
    ]

    @field_validator("email")
    @classmethod
    def must_be_luc_edu(cls, email: str) -> str:
        if not LUC_EMAIL.fullmatch(email):
            raise ValueError("Use a luc.edu email address.")
        return email


class MemberOut(BaseModel):
    user_id: int
    email: str
    name: str | None
    role: Role


def course_out(course: Course, role: Role) -> CourseOut:
    return CourseOut(
        id=course.id,
        code=course.code,
        title=course.title,
        term=course.term,
        role=role,
        join_code=course.join_code if role in STAFF else None,
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create_course(body: CourseCreate, user: CurrentUser, db: Db) -> CourseOut:
    """Create a course. Anyone signed in can, and they become its instructor."""
    for _ in range(5):
        course = Course(**body.model_dump(), join_code=new_join_code(), created_by=user.id)
        try:
            with db.begin_nested():
                db.add(course)
                db.flush()
            break
        except IntegrityError as error:
            # Another course already has this join code (very unlikely): pick a new one.
            if not isinstance(error.orig, UniqueViolation) or (
                error.orig.diag.constraint_name != "uq_courses_join_code"
            ):
                raise
    else:
        raise RuntimeError("Couldn't find a free join code after 5 tries.")

    db.add(CourseMember(course_id=course.id, user_id=user.id, role=Role.INSTRUCTOR))
    db.commit()
    return course_out(course, Role.INSTRUCTOR)


@router.get("")
def list_my_courses(user: CurrentUser, db: Db) -> list[CourseOut]:
    """The courses you belong to, newest first, with your role in each."""
    rows = db.execute(
        select(Course, CourseMember.role)
        .join(CourseMember, CourseMember.course_id == Course.id)
        .where(CourseMember.user_id == user.id)
        .order_by(Course.created_at.desc(), Course.id.desc())
    ).all()
    return [course_out(course, role) for course, role in rows]


@router.post(
    "/join/{join_code}",
    responses={
        200: {"description": "You were already in this course. Your role is unchanged."},
        201: {"description": "You joined the course as a student."},
        404: {"description": "No course has that join code."},
    },
)
def join_course(
    join_code: Annotated[str, Path(max_length=16)],
    user: CurrentUser,
    db: Db,
    response: Response,
) -> CourseOut:
    """Join a course with its join code (from the join link or QR code) as a student."""
    course = db.scalar(select(Course).where(Course.join_code == join_code.strip().upper()))
    if course is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No course has that join code.")

    # ON CONFLICT DO NOTHING: joining twice, even at the same moment, is harmless,
    # and a TA or instructor who uses the code keeps their role.
    # RETURNING gives back a row only if one was inserted.
    joined = db.scalar(
        insert(CourseMember)
        .values(course_id=course.id, user_id=user.id, role=Role.STUDENT)
        .on_conflict_do_nothing()
        .returning(CourseMember.user_id)
    )
    db.commit()

    member = db.get_one(CourseMember, (course.id, user.id))
    response.status_code = status.HTTP_200_OK if joined is None else status.HTTP_201_CREATED
    return course_out(course, member.role)


@router.get("/{course_id}/tas")
def list_tas(course_id: int, user: CurrentUser, db: Db) -> list[MemberOut]:
    """The course's TAs, for the course setup screen. Instructor only."""
    require_role(db, course_id, user, Role.INSTRUCTOR)
    tas = db.scalars(
        select(User)
        .join(CourseMember, CourseMember.user_id == User.id)
        .where(CourseMember.course_id == course_id, CourseMember.role == Role.TA)
        .order_by(User.email)
    ).all()
    return [MemberOut(user_id=ta.id, email=ta.email, name=ta.name, role=Role.TA) for ta in tas]


@router.post(
    "/{course_id}/tas",
    responses={
        200: {"description": "They were already in the course and are now a TA."},
        201: {"description": "They were added to the course as a TA."},
        409: {"description": "That's the course's instructor."},
    },
)
def add_ta(
    course_id: int, body: TaCreate, user: CurrentUser, db: Db, response: Response
) -> MemberOut:
    """Make someone a TA by their luc.edu email. Instructor only.

    They don't need to have signed in before: the account is ready when they first do.
    A student in the course becomes a TA.
    """
    require_role(db, course_id, user, Role.INSTRUCTOR)

    db.execute(insert(User).values(email=body.email).on_conflict_do_nothing())
    ta = db.scalars(select(User).where(User.email == body.email)).one()

    member = db.get(CourseMember, (course_id, ta.id))
    if member is None:
        db.add(CourseMember(course_id=course_id, user_id=ta.id, role=Role.TA))
        response.status_code = status.HTTP_201_CREATED
    elif member.role == Role.INSTRUCTOR:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "That's the course's instructor, who can already do everything a TA can.",
        )
    else:
        member.role = Role.TA
    db.commit()
    return MemberOut(user_id=ta.id, email=ta.email, name=ta.name, role=Role.TA)


@router.delete(
    "/{course_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        404: {"description": "No such course, or that person isn't in it."},
        409: {"description": "The instructor can't be removed."},
    },
)
def remove_member(course_id: int, user_id: int, user: CurrentUser, db: Db) -> None:
    """Remove a TA or student from the course. Instructor only.

    If they're waiting in line, or have been called, they leave the queue.
    """
    require_role(db, course_id, user, Role.INSTRUCTOR)

    member = db.get(CourseMember, (course_id, user_id))
    if member is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That person isn't in this course.")
    if member.role == Role.INSTRUCTOR:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The instructor can't be removed from their own course."
        )

    db.execute(
        update(QueueEntry)
        .where(
            QueueEntry.student_id == user_id,
            QueueEntry.status.in_([EntryStatus.WAITING, EntryStatus.CALLED]),
            QueueEntry.session_id.in_(
                select(OfficeHoursSession.id).where(OfficeHoursSession.course_id == course_id)
            ),
        )
        .values(status=EntryStatus.LEFT, finished_at=func.now())
    )
    db.delete(member)
    db.commit()
