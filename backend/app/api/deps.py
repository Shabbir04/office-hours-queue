"""Things most endpoints need: the database, the signed-in user and their role."""

from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.db import get_db
from app.models import CourseMember, OfficeHoursSession, Role, User

# List CurrentUser before Db in an endpoint's arguments, so a request from someone
# who isn't signed in is turned away before it touches the database.
CurrentUser = Annotated[User, Depends(get_current_user)]
Db = Annotated[Session, Depends(get_db)]

STAFF = (Role.TA, Role.INSTRUCTOR)
MEMBERS = tuple(Role)

ROLE_NAMES = {Role.STUDENT: "students", Role.TA: "TAs", Role.INSTRUCTOR: "the instructor"}


def require_role(
    db: Session,
    course_id: int,
    user: User,
    *allowed: Role,
    not_found: str = "Course not found.",
) -> CourseMember:
    """The user's membership in the course, if their role is one of `allowed`.

    Someone outside the course gets 404, so they can't tell which courses exist.
    A member without the right role gets 403.
    """
    member = db.get(CourseMember, (course_id, user.id))
    if member is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, not_found)
    if member.role not in allowed:
        who = " and ".join(ROLE_NAMES[role] for role in allowed)
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Only {who} of this course can do this.")
    return member


def require_session_role(
    db: Session, session_id: int, user: User, *allowed: Role
) -> OfficeHoursSession:
    """An office-hours session, if the user's role in its course is one of `allowed`.

    Like require_role: 404 for people outside the course, 403 for the wrong role.
    """
    session = db.get(OfficeHoursSession, session_id)
    if session is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found.")
    require_role(db, session.course_id, user, *allowed, not_found="Session not found.")
    return session
