"""The office-hours session endpoints: open, see the open one, close."""

from collections.abc import Callable
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import EntryStatus, OfficeHoursSession, Place, QueueEntry, User


def open_session(course: SimpleNamespace) -> dict[str, object]:
    response = course.ta.post(f"/courses/{course.id}/sessions")
    assert response.status_code == 201
    return response.json()


def current(client: TestClient, course: SimpleNamespace) -> object:
    response = client.get(f"/courses/{course.id}/sessions/current")
    assert response.status_code == 200
    return response.json()


# ---------- POST /courses/{course_id}/sessions ----------


def test_a_ta_opens_a_session(db: Session, course: SimpleNamespace) -> None:
    response = course.ta.post(f"/courses/{course.id}/sessions")

    assert response.status_code == 201
    body = response.json()
    assert body["course_id"] == course.id
    assert body["opened_at"] is not None
    assert body["closed_at"] is None
    assert db.get_one(OfficeHoursSession, body["id"]).opened_by == course.users.ta.id


def test_the_instructor_can_open_a_session_too(course: SimpleNamespace) -> None:
    assert course.instructor.post(f"/courses/{course.id}/sessions").status_code == 201


def test_a_course_has_one_open_session_at_a_time(db: Session, course: SimpleNamespace) -> None:
    first = open_session(course)

    second = course.instructor.post(f"/courses/{course.id}/sessions")

    assert second.status_code == 409
    assert second.json() == {"detail": "This course already has an open session."}
    assert db.scalar(select(func.count()).select_from(OfficeHoursSession)) == 1

    # Once it's closed, the next one can open.
    assert course.ta.post(f"/sessions/{first['id']}/close").status_code == 200
    assert course.ta.post(f"/courses/{course.id}/sessions").status_code == 201


# ---------- GET /courses/{course_id}/sessions/current ----------


def test_every_member_sees_the_open_session(course: SimpleNamespace) -> None:
    for client in (course.student, course.ta, course.instructor):
        assert current(client, course) is None

    opened = open_session(course)

    for client in (course.student, course.ta, course.instructor):
        assert current(client, course) == opened


# ---------- POST /sessions/{session_id}/close ----------


def test_closing_marks_everyone_still_waiting_as_left(
    db: Session, course: SimpleNamespace, make_user: Callable[[str], User]
) -> None:
    session = open_session(course)
    waiting, called, helped = (make_user(f"s{n}@luc.edu") for n in (1, 2, 3))
    entries = {
        "waiting": QueueEntry(student_id=waiting.id),
        "called": QueueEntry(
            student_id=called.id,
            status=EntryStatus.CALLED,
            called_at=func.now(),
            called_by=course.users.ta.id,
        ),
        "helped": QueueEntry(
            student_id=helped.id,
            status=EntryStatus.HELPED,
            called_at=func.now(),
            called_by=course.users.ta.id,
            finished_at=func.now(),
        ),
    }
    for entry in entries.values():
        entry.session_id, entry.topic, entry.place = session["id"], "Lab 4", Place.ZOOM
        db.add(entry)
    db.flush()

    response = course.ta.post(f"/sessions/{session['id']}/close")

    assert response.status_code == 200
    assert response.json()["closed_at"] is not None
    for entry in entries.values():
        db.refresh(entry)
    assert entries["waiting"].status == EntryStatus.LEFT
    assert entries["waiting"].finished_at is not None
    # A student who was already called stays called, so the TA can still finish with them.
    assert entries["called"].status == EntryStatus.CALLED
    assert entries["helped"].status == EntryStatus.HELPED
    assert current(course.student, course) is None


def test_a_closed_session_cannot_be_closed_again(course: SimpleNamespace) -> None:
    session = open_session(course)
    assert course.ta.post(f"/sessions/{session['id']}/close").status_code == 200

    again = course.instructor.post(f"/sessions/{session['id']}/close")

    assert again.status_code == 409
    assert again.json() == {"detail": "This session is already closed."}


def test_closing_a_session_that_does_not_exist_is_not_found(course: SimpleNamespace) -> None:
    response = course.ta.post("/sessions/999999/close")

    assert response.status_code == 404
    assert response.json() == {"detail": "Session not found."}


# ---------- Who may call what ----------


@pytest.mark.parametrize("action", ["open", "close"])
@pytest.mark.parametrize(
    ("who", "expected"),
    [("student", 403), ("outsider", 404)],
    ids=["student-is-refused", "outsider-cant-see-course"],
)
def test_only_tas_and_the_instructor_open_and_close_sessions(
    db: Session, course: SimpleNamespace, action: str, who: str, expected: int
) -> None:
    session = open_session(course) if action == "close" else None
    url = (
        f"/courses/{course.id}/sessions" if action == "open" else f"/sessions/{session['id']}/close"
    )

    response = getattr(course, who).post(url)

    assert response.status_code == expected
    # Nothing changed: no extra session was opened, and the open one is still open.
    open_sessions = db.scalars(
        select(OfficeHoursSession).where(OfficeHoursSession.closed_at.is_(None))
    ).all()
    assert [s.id for s in open_sessions] == ([session["id"]] if session else [])


def test_outsiders_cannot_see_a_course_s_session(course: SimpleNamespace) -> None:
    open_session(course)

    response = course.outsider.get(f"/courses/{course.id}/sessions/current")

    assert response.status_code == 404


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/courses/1/sessions"),
        ("GET", "/courses/1/sessions/current"),
        ("POST", "/sessions/1/close"),
    ],
)
def test_every_session_endpoint_needs_sign_in(
    anonymous: TestClient, method: str, path: str
) -> None:
    response = anonymous.request(method, path)

    assert response.status_code == 401
    assert response.json() == {"detail": "Sign in to continue."}
