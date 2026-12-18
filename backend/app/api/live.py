"""A course page's whole state: once over HTTP, or live over a WebSocket."""

from collections.abc import Awaitable, Callable
from typing import Literal

import anyio
import anyio.to_thread
from fastapi import APIRouter, FastAPI, HTTPException, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.courses import CourseOut, course_out
from app.api.deps import MEMBERS, STAFF, CurrentUser, Db, require_role
from app.api.sessions import SessionOut
from app.auth import SESSION_COOKIE, user_for_session_token
from app.live import Watcher
from app.models import Course, EntryStatus, OfficeHoursSession, QueueEntry, Role, User
from app.queue import QueueOut, SpotOut, staff_view, student_view

router = APIRouter(tags=["live"])

# WebSocket close codes the page acts on. 4000-4999 are free for apps to use.
CLOSE_SIGNED_OUT = 4401  # go to the sign-in page
CLOSE_NOT_IN_COURSE = 4404  # stop reconnecting and say so
CLOSE_CODES = {
    status.HTTP_401_UNAUTHORIZED: CLOSE_SIGNED_OUT,
    status.HTTP_404_NOT_FOUND: CLOSE_NOT_IN_COURSE,
}

PING = '{"type":"ping"}'


class CourseState(BaseModel):
    """Everything a course page shows, as the signed-in person may see it."""

    course: CourseOut
    session: SessionOut | None = Field(
        description="The open session, or the last one if none is open. Empty before the first."
    )
    waiting_count: int = Field(description="How many students are waiting in that session.")
    queue: QueueOut | None = Field(description="The full queue. TAs and the instructor only.")
    spot: SpotOut | None = Field(description="Your own spot. Students only.")


class StateMessage(BaseModel):
    type: Literal["state"] = "state"
    state: CourseState


def course_state(db: Session, course_id: int, user: User) -> CourseState:
    member = require_role(db, course_id, user, *MEMBERS)
    session = db.scalar(
        select(OfficeHoursSession)
        .where(OfficeHoursSession.course_id == course_id)
        .order_by(OfficeHoursSession.opened_at.desc(), OfficeHoursSession.id.desc())
        .limit(1)
    )
    waiting_count = 0
    if session is not None:
        waiting_count = db.scalar(
            select(func.count()).where(
                QueueEntry.session_id == session.id, QueueEntry.status == EntryStatus.WAITING
            )
        )
    staff = member.role in STAFF
    return CourseState(
        course=course_out(db.get_one(Course, course_id), member.role),
        session=SessionOut.model_validate(session) if session else None,
        waiting_count=waiting_count,
        queue=staff_view(db, session) if staff and session else None,
        spot=student_view(db, session.id, user.id)
        if member.role == Role.STUDENT and session
        else None,
    )


@router.get("/courses/{course_id}/state")
def read_course_state(course_id: int, user: CurrentUser, db: Db) -> CourseState:
    """Everything the course page shows. The live WebSocket sends the same thing."""
    return course_state(db, course_id, user)


def state_for_token(open_db: Callable[[], Session], token: str | None, course_id: int) -> str:
    """The course state as JSON, checking the session cookie again each time.

    Each refresh uses its own short database session, so an open WebSocket never holds
    a database connection while it waits.
    """
    with open_db() as db:
        user = user_for_session_token(db, token) if token else None
        if user is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to continue.")
        return StateMessage(state=course_state(db, course_id, user)).model_dump_json()


def refresh_limiter(app: FastAPI) -> anyio.CapacityLimiter:
    """How many pages may read their state at once, in this process.

    After a change, every open page reads the course again in a thread, each holding a
    database connection. In the load test, 200 pages without a limit took every
    connection, and joining or calling next waited 30 seconds and failed. A page waiting
    its turn loses nothing: it reads the state once, with every change made meanwhile.
    """
    if app.state.live_refresh_limiter is None:
        # Made here, on the event loop, as anyio needs.
        app.state.live_refresh_limiter = anyio.CapacityLimiter(
            app.state.settings.live_refreshes_at_once
        )
    return app.state.live_refresh_limiter


@router.websocket("/courses/{course_id}/live")
async def live_course(websocket: WebSocket, course_id: int) -> None:
    """The course state, sent now and again after every change.

    Messages are `{"type": "state", "state": {...}}`, or `{"type": "ping"}` when nothing
    has changed for a while. The connection closes with code 4401 when the person isn't
    signed in, or 4404 when they aren't in the course.
    """
    app = websocket.app
    # Browsers send Origin with every WebSocket, and the SameSite cookie doesn't cover
    # WebSockets, so this check is what stops another website from opening one.
    origin = websocket.headers.get("origin")
    if origin is not None and origin != app.state.settings.app_origin:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    await websocket.accept()
    token = websocket.cookies.get(SESSION_COOKIE)

    async def send_updates(watcher: Watcher) -> None:
        try:
            while True:
                try:
                    message = await anyio.to_thread.run_sync(
                        state_for_token,
                        app.state.open_db,
                        token,
                        course_id,
                        limiter=refresh_limiter(app),
                    )
                except HTTPException as error:
                    code = CLOSE_CODES[error.status_code]
                    await websocket.close(code=code, reason=error.detail)
                    return
                await websocket.send_text(message)
                while not await watcher.wait(app.state.settings.live_ping_seconds):
                    await websocket.send_text(PING)
        except WebSocketDisconnect:
            return  # The browser went away mid-send. That's normal.

    async def wait_for_close() -> None:
        while (await websocket.receive())["type"] != "websocket.disconnect":
            pass  # The page doesn't need to send anything; ignore what it does.

    # Run both until either ends: the browser leaves, or the connection is closed here.
    with app.state.hub.watch(course_id) as watcher:
        async with anyio.create_task_group() as tasks:

            async def then_stop(job: Callable[[], Awaitable[None]]) -> None:
                await job()
                tasks.cancel_scope.cancel()

            tasks.start_soon(then_stop, lambda: send_updates(watcher))
            tasks.start_soon(then_stop, wait_for_close)
