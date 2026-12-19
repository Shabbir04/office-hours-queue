"""Sign-in with a magic link, sign-out, and the signed-in user's profile."""

import logging
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Cookie, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.api.deps import CurrentUser, Db
from app.api.fields import LucEmail, required_text
from app.auth import SESSION_COOKIE, hash_token, new_token
from app.config import Settings
from app.mail import Mailer
from app.metrics import Metrics
from app.models import AuthSession, CourseMember, LoginToken, Role, User

router = APIRouter(tags=["sign-in"])
log = logging.getLogger("app.auth")

LINK_SENT = "Check your luc.edu inbox for a sign-in link."


class MagicLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: LucEmail


class VerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: Annotated[str, Field(min_length=1, max_length=200)]


class NameChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, required_text(100), Field(examples=["Ana Reyes"])]


class Membership(BaseModel):
    course_id: int
    role: Role


class MeOut(BaseModel):
    id: int
    email: str
    name: str | None
    courses: list[Membership]


class Message(BaseModel):
    detail: str


def settings_of(request: Request) -> Settings:
    return request.app.state.settings


def mailer_of(request: Request) -> Mailer:
    return request.app.state.mailer


def me_out(db: Db, user: User) -> MeOut:
    memberships = db.execute(
        select(CourseMember.course_id, CourseMember.role)
        .where(CourseMember.user_id == user.id)
        .order_by(CourseMember.course_id)
    ).all()
    return MeOut(
        id=user.id,
        email=user.email,
        name=user.name,
        courses=[Membership(course_id=c, role=r) for c, r in memberships],
    )


def send_sign_in_email(mailer: Mailer, metrics: Metrics, to: str, link: str, minutes: int) -> None:
    """Runs after the 202 answer. A failure is logged and counted; the person can ask again."""
    body = (
        "Hi,\n\n"
        "Open this link to sign in to Office Hours Queue. It works once, "
        f"for the next {minutes} minutes:\n\n{link}\n\n"
        "It signs you in only in the browser where you open it. If it opens somewhere "
        "other than where you use the queue, copy the link into that browser instead.\n\n"
        "If you didn't ask to sign in, you can ignore this email.\n"
    )
    try:
        mailer.send(to, "Your Office Hours Queue sign-in link", body)
    except Exception:
        metrics.sign_in_emails.labels(result="failed").inc()
        log.exception("Couldn't send the sign-in email to %s", to)
    else:
        metrics.sign_in_emails.labels(result="sent").inc()


@router.post(
    "/auth/magic-link",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        422: {"description": "Not a luc.edu email address."},
        429: {"description": "Too many links asked for this address lately."},
    },
)
def request_magic_link(
    body: MagicLinkRequest, request: Request, db: Db, background: BackgroundTasks
) -> Message:
    """Email a one-time sign-in link to a luc.edu address.

    Every luc.edu address gets the same answer, so it doesn't reveal who has used the app.
    """
    settings = settings_of(request)
    db.execute(delete(LoginToken).where(LoginToken.created_at < func.now() - timedelta(days=1)))
    recent = db.scalar(
        select(func.count()).where(
            LoginToken.email == body.email,
            LoginToken.created_at > func.now() - timedelta(minutes=15),
        )
    )
    if recent >= settings.login_links_per_15_minutes:
        db.commit()
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many sign-in links for this address. Wait a few minutes and try again.",
        )

    token = new_token()
    db.add(
        LoginToken(
            email=body.email,
            token_hash=hash_token(token),
            expires_at=func.now() + timedelta(minutes=settings.login_link_minutes),
        )
    )
    db.commit()

    # The token goes after "#", so it never reaches server logs or Referer headers.
    # The web page then sends it to POST /auth/verify when the person presses Sign in.
    link = f"{settings.app_url}/signin#token={token}"
    background.add_task(
        send_sign_in_email,
        mailer_of(request),
        request.app.state.metrics,
        body.email,
        link,
        settings.login_link_minutes,
    )
    return Message(detail=LINK_SENT)


@router.post(
    "/auth/verify",
    responses={400: {"description": "The link expired or was already used."}},
)
def verify(body: VerifyRequest, request: Request, response: Response, db: Db) -> MeOut:
    """Trade a sign-in link's token for a session cookie.

    This is a POST, pressed by a person, not the GET of opening the link. Mail scanners
    that open every link in an email can't use up the token before the student does.
    """
    settings = settings_of(request)
    # One UPDATE checks and uses the token, so it works exactly once.
    email = db.scalar(
        update(LoginToken)
        .where(
            LoginToken.token_hash == hash_token(body.token),
            LoginToken.used_at.is_(None),
            LoginToken.expires_at > func.now(),
        )
        .values(used_at=func.now())
        .returning(LoginToken.email)
    )
    if email is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "This sign-in link has expired or was already used. Ask for a new one.",
        )
    # Other links sent to this address stop working too.
    db.execute(
        update(LoginToken)
        .where(LoginToken.email == email, LoginToken.used_at.is_(None))
        .values(used_at=func.now())
    )

    db.execute(insert(User).values(email=email).on_conflict_do_nothing())
    user = db.scalars(select(User).where(User.email == email)).one()
    session_token = new_token()
    db.add(
        AuthSession(
            user_id=user.id,
            token_hash=hash_token(session_token),
            expires_at=func.now() + timedelta(days=settings.session_days),
        )
    )
    db.commit()

    response.set_cookie(
        SESSION_COOKIE,
        session_token,
        max_age=settings.session_days * 24 * 3600,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        path="/",
    )
    return me_out(db, user)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    db: Db,
    ohq_session: Annotated[str | None, Cookie(include_in_schema=False)] = None,
) -> None:
    """Sign out this browser. Safe to call when already signed out."""
    if ohq_session:
        db.execute(
            update(AuthSession)
            .where(
                AuthSession.token_hash == hash_token(ohq_session),
                AuthSession.revoked_at.is_(None),
            )
            .values(revoked_at=func.now())
        )
        db.commit()
    response.delete_cookie(
        SESSION_COOKIE,
        httponly=True,
        secure=settings_of(request).secure_cookies,
        samesite="lax",
        path="/",
    )


@router.get("/me")
def read_me(user: CurrentUser, db: Db) -> MeOut:
    """The signed-in user and their role in each course."""
    return me_out(db, user)


@router.patch("/me")
def change_my_name(body: NameChange, user: CurrentUser, db: Db) -> MeOut:
    """Set the name TAs see when they call you."""
    user.name = body.name
    db.commit()
    return me_out(db, user)
