"""The course state, over HTTP and live over a WebSocket.

The live tests use real commits (the `live_app` fixture) because PostgreSQL sends a
NOTIFY only when a transaction commits.
"""

import time
from collections.abc import Callable
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, text
from sqlalchemy.orm import Session, sessionmaker
from starlette.websockets import WebSocketDisconnect

from app.auth import SESSION_COOKIE, hash_token, new_token
from app.live import Hub
from app.models import AuthSession, User

LIVE = "/api/v1/courses/{}/live"


def sign_in(committed: sessionmaker[Session], email: str) -> dict[str, str]:
    """A signed-in browser's Cookie header, made without the email round trip."""
    token = new_token()
    with committed() as db:
        user = User(email=email, name=email.split("@")[0].title())
        db.add(user)
        db.flush()
        db.add(
            AuthSession(
                user_id=user.id,
                token_hash=hash_token(token),
                expires_at=func.now() + timedelta(days=1),
            )
        )
        db.commit()
    return {"Cookie": f"{SESSION_COOKIE}={token}"}


def next_state(ws) -> dict:  # noqa: ANN001
    """The next state message, skipping pings. Fails if none comes within 5 seconds."""
    for _ in range(25):
        message = ws.receive_json()
        if message["type"] == "state":
            return message["state"]
        assert message == {"type": "ping"}
    pytest.fail("No update came within 5 seconds.")


def until(ws, check: Callable[[dict], bool]) -> dict:  # noqa: ANN001
    """The first state from now on that passes `check`. Fails after 5 seconds.

    A page may get the same state twice (two changes, one refresh, then another), so
    tests wait for what they expect instead of counting messages.
    """
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        message = ws.receive_json()  # a ping comes every 0.2 s, so this never blocks long
        if message["type"] == "state" and check(message["state"]):
            return message["state"]
    pytest.fail("The expected update didn't come within 5 seconds.")


def emails(entries: list[dict]) -> list[str]:
    return [entry["student_email"] for entry in entries]


def only_pings(ws, count: int = 3) -> None:  # noqa: ANN001
    """Nothing but pings for a while: no update was sent."""
    for _ in range(count):
        assert ws.receive_json() == {"type": "ping"}


def closed_with(ws) -> int:  # noqa: ANN001
    with pytest.raises(WebSocketDisconnect) as closed:
        next_state(ws)
    return closed.value.code


@pytest.fixture
def people(live_app: TestClient, committed: sessionmaker[Session]) -> SimpleNamespace:
    """An instructor, a TA, a student and an outsider, and a course with office hours open."""
    p = SimpleNamespace(
        instructor=sign_in(committed, "prof@luc.edu"),
        ta=sign_in(committed, "ta@luc.edu"),
        student=sign_in(committed, "ana@luc.edu"),
        other_student=sign_in(committed, "ben@luc.edu"),
        outsider=sign_in(committed, "out@luc.edu"),
    )
    course = live_app.post(
        "/courses",
        json={"code": "COMP 330", "title": "Software Eng", "term": "Spring 2027"},
        headers=p.instructor,
    ).json()
    assert live_app.post(
        f"/courses/{course['id']}/tas", json={"email": "ta@luc.edu"}, headers=p.instructor
    ).is_success
    for student in (p.student, p.other_student):
        assert live_app.post(f"/courses/join/{course['join_code']}", headers=student).is_success
    session = live_app.post(f"/courses/{course['id']}/sessions", headers=p.ta).json()
    p.course_id, p.session_id = course["id"], session["id"]
    return p


# ---------- Live updates ----------


def test_both_screens_follow_the_queue_as_it_moves(
    live_app: TestClient, people: SimpleNamespace
) -> None:
    with (
        live_app.websocket_connect(LIVE.format(people.course_id), headers=people.ta) as ta,
        live_app.websocket_connect(LIVE.format(people.course_id), headers=people.student) as me,
    ):
        assert next_state(ta)["queue"]["waiting"] == []
        first = next_state(me)
        assert (first["spot"], first["waiting_count"], first["session"]["closed_at"]) == (
            None,
            0,
            None,
        )

        for student, topic in ((people.other_student, "Lab 4"), (people.student, "Recursion")):
            live_app.post(
                f"/sessions/{people.session_id}/entries",
                json={"topic": topic, "place": "zoom"},
                headers=student,
            )
        until(ta, lambda s: emails(s["queue"]["waiting"]) == ["ben@luc.edu", "ana@luc.edu"])
        spot = until(me, lambda s: s["spot"] is not None)["spot"]
        assert (spot["position"], spot["ahead"]) == (2, 1)

        # The TA calls Ben: Ana moves up to first.
        live_app.post(f"/sessions/{people.session_id}/call-next", headers=people.ta)
        until(me, lambda s: s["spot"]["position"] == 1 and s["spot"]["ahead"] == 0)
        until(ta, lambda s: emails(s["queue"]["called"]) == ["ben@luc.edu"])

        # Then calls Ana.
        live_app.post(f"/sessions/{people.session_id}/call-next", headers=people.ta)
        spot = until(me, lambda s: s["spot"]["status"] == "called")["spot"]
        assert spot["position"] is None
        until(ta, lambda s: emails(s["queue"]["called"]) == ["ben@luc.edu", "ana@luc.edu"])

        # Marked helped: Ana's spot is gone.
        live_app.patch(f"/entries/{spot['entry_id']}", json={"status": "helped"}, headers=people.ta)
        until(me, lambda s: s["spot"] is None)
        until(ta, lambda s: emails(s["queue"]["called"]) == ["ben@luc.edu"])


def test_students_see_only_their_own_spot(live_app: TestClient, people: SimpleNamespace) -> None:
    live_app.post(
        f"/sessions/{people.session_id}/entries",
        json={"topic": "Private topic", "place": "zoom"},
        headers=people.other_student,
    )
    with live_app.websocket_connect(LIVE.format(people.course_id), headers=people.student) as me:
        state = next_state(me)

    assert state["queue"] is None
    assert state["spot"] is None
    assert state["waiting_count"] == 1
    assert state["course"]["role"] == "student"
    assert state["course"]["join_code"] is None
    assert "Private topic" not in str(state)
    assert "ben@luc.edu" not in str(state)


def test_opening_and_closing_office_hours_reach_students(
    live_app: TestClient, people: SimpleNamespace
) -> None:
    with live_app.websocket_connect(LIVE.format(people.course_id), headers=people.student) as me:
        next_state(me)
        live_app.post(
            f"/sessions/{people.session_id}/entries",
            json={"topic": "Lab 4", "place": "zoom"},
            headers=people.student,
        )
        until(me, lambda s: s["spot"] is not None and s["spot"]["status"] == "waiting")

        live_app.post(f"/sessions/{people.session_id}/close", headers=people.ta)
        closed = until(me, lambda s: s["session"]["closed_at"] is not None)
        assert closed["spot"] is None  # waiting students leave when the session closes

        reopened = live_app.post(f"/courses/{people.course_id}/sessions", headers=people.ta)
        until(me, lambda s: s["session"]["id"] == reopened.json()["id"])


def test_leaving_reaches_the_ta(live_app: TestClient, people: SimpleNamespace) -> None:
    live_app.post(
        f"/sessions/{people.session_id}/entries",
        json={"topic": "Lab 4", "place": "zoom"},
        headers=people.student,
    )
    with live_app.websocket_connect(LIVE.format(people.course_id), headers=people.ta) as ta:
        assert len(next_state(ta)["queue"]["waiting"]) == 1

        live_app.delete(f"/sessions/{people.session_id}/entries/me", headers=people.student)

        until(ta, lambda s: s["queue"]["waiting"] == [])


def test_a_student_made_ta_gets_the_ta_view(live_app: TestClient, people: SimpleNamespace) -> None:
    with live_app.websocket_connect(LIVE.format(people.course_id), headers=people.student) as me:
        assert next_state(me)["queue"] is None

        live_app.post(
            f"/courses/{people.course_id}/tas",
            json={"email": "ana@luc.edu"},
            headers=people.instructor,
        )

        state = until(me, lambda s: s["course"]["role"] == "ta")
        assert state["queue"] is not None


def test_changes_in_other_courses_wake_no_one(
    live_app: TestClient, people: SimpleNamespace
) -> None:
    other = live_app.post(
        "/courses",
        json={"code": "COMP 271", "title": "Data Structures", "term": "Spring 2027"},
        headers=people.instructor,
    ).json()
    with live_app.websocket_connect(LIVE.format(people.course_id), headers=people.ta) as ta:
        next_state(ta)

        live_app.post(f"/courses/{other['id']}/sessions", headers=people.instructor)

        only_pings(ta)


# ---------- Who may watch ----------


def test_people_outside_the_course_are_turned_away(
    live_app: TestClient, people: SimpleNamespace
) -> None:
    with live_app.websocket_connect(LIVE.format(people.course_id), headers=people.outsider) as ws:
        assert closed_with(ws) == 4404
    with live_app.websocket_connect(LIVE.format(999_999), headers=people.student) as ws:
        assert closed_with(ws) == 4404


@pytest.mark.parametrize("headers", [{}, {"Cookie": f"{SESSION_COOKIE}=made-up"}])
def test_people_not_signed_in_are_turned_away(
    live_app: TestClient, people: SimpleNamespace, headers: dict[str, str]
) -> None:
    with live_app.websocket_connect(LIVE.format(people.course_id), headers=headers) as ws:
        assert closed_with(ws) == 4401


def test_other_websites_cannot_open_the_live_queue(
    live_app: TestClient, people: SimpleNamespace
) -> None:
    headers = people.student | {"Origin": "https://evil.example"}
    with pytest.raises(WebSocketDisconnect) as refused:
        with live_app.websocket_connect(LIVE.format(people.course_id), headers=headers) as ws:
            ws.receive_json()
    assert refused.value.code == 1008

    ours = people.student | {"Origin": "http://testserver"}
    with live_app.websocket_connect(LIVE.format(people.course_id), headers=ours) as ws:
        assert next_state(ws)["course"]["id"] == people.course_id


def test_signing_out_closes_the_live_queue_at_the_next_change(
    live_app: TestClient, people: SimpleNamespace
) -> None:
    with live_app.websocket_connect(LIVE.format(people.course_id), headers=people.student) as me:
        next_state(me)
        live_app.post("/auth/logout", headers=people.student)

        live_app.post(f"/sessions/{people.session_id}/close", headers=people.ta)

        assert closed_with(me) == 4401


def test_a_removed_student_is_disconnected(
    live_app: TestClient, people: SimpleNamespace, committed: sessionmaker[Session]
) -> None:
    with committed() as db:
        ana = db.scalar(text("SELECT id FROM users WHERE email = 'ana@luc.edu'"))
    with live_app.websocket_connect(LIVE.format(people.course_id), headers=people.student) as me:
        next_state(me)

        live_app.delete(f"/courses/{people.course_id}/members/{ana}", headers=people.instructor)

        assert closed_with(me) == 4404


# ---------- When the listener's connection drops ----------


def test_updates_resume_after_the_database_connection_drops(
    live_app: TestClient, people: SimpleNamespace, committed: sessionmaker[Session]
) -> None:
    with live_app.websocket_connect(LIVE.format(people.course_id), headers=people.ta) as ta:
        next_state(ta)
        with committed() as db:
            killed = db.scalar(
                text(
                    # Only this database's listener: a dev server may share PostgreSQL.
                    "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity"
                    " WHERE query LIKE 'LISTEN queue_changes%'"
                    " AND datname = current_database()"
                )
            )
        assert killed == 1

        # Made while nothing is listening, so its NOTIFY is lost. The listener
        # reconnects within about a second and refreshes every page anyway.
        live_app.post(
            f"/sessions/{people.session_id}/entries",
            json={"topic": "Lab 4", "place": "zoom"},
            headers=people.student,
        )

        until(ta, lambda s: len(s["queue"]["waiting"]) == 1)


# ---------- The same state over HTTP ----------


def test_the_state_over_http_matches_each_role(course: SimpleNamespace) -> None:
    session = course.ta.post(f"/courses/{course.id}/sessions").json()
    course.student.post(
        f"/sessions/{session['id']}/entries", json={"topic": "Lab 4", "place": "zoom"}
    )

    staff = course.ta.get(f"/courses/{course.id}/state").json()
    student = course.student.get(f"/courses/{course.id}/state").json()

    assert staff["session"]["id"] == session["id"]
    assert [e["topic"] for e in staff["queue"]["waiting"]] == ["Lab 4"]
    assert staff["spot"] is None
    assert staff["course"]["join_code"] == course.join_code
    assert student["queue"] is None
    assert (student["spot"]["position"], student["waiting_count"]) == (1, 1)
    assert course.outsider.get(f"/courses/{course.id}/state").status_code == 404


def test_before_the_first_session_there_is_none(course: SimpleNamespace) -> None:
    state = course.student.get(f"/courses/{course.id}/state").json()

    assert (state["session"], state["queue"], state["spot"], state["waiting_count"]) == (
        None,
        None,
        None,
        0,
    )


def test_after_closing_the_last_session_still_shows_called_students(
    course: SimpleNamespace,
) -> None:
    session = course.ta.post(f"/courses/{course.id}/sessions").json()
    course.student.post(
        f"/sessions/{session['id']}/entries", json={"topic": "Lab 4", "place": "zoom"}
    )
    course.ta.post(f"/sessions/{session['id']}/call-next")
    course.ta.post(f"/sessions/{session['id']}/close")

    state = course.ta.get(f"/courses/{course.id}/state").json()

    assert state["session"]["closed_at"] is not None
    assert [e["topic"] for e in state["queue"]["called"]] == ["Lab 4"]


def test_one_course_by_id(course: SimpleNamespace) -> None:
    assert course.ta.get(f"/courses/{course.id}").json()["join_code"] == course.join_code
    assert course.student.get(f"/courses/{course.id}").json()["role"] == "student"
    assert course.outsider.get(f"/courses/{course.id}").status_code == 404


# ---------- The hub ----------


def test_the_hub_wakes_only_the_course_that_changed() -> None:
    hub = Hub()
    with hub.watch(1) as one, hub.watch(2) as two:
        assert hub.connections == 2
        hub.wake(1)
        assert one._changed.is_set() and not two._changed.is_set()
        hub.wake_all()
        assert two._changed.is_set()
    assert hub.connections == 0
