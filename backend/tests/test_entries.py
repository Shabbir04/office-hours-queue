"""The queue endpoints: join, see your spot, leave, call next, mark helped or no-show."""

from collections.abc import Callable
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import EntryStatus, QueueEntry, User

LAB_4 = {"topic": "Lab 4, question 2", "place": "zoom"}


@pytest.fixture
def queue(
    course: SimpleNamespace,
    make_user: Callable[[str], User],
    client_as: Callable[[User], TestClient],
) -> SimpleNamespace:
    """The course from conftest.py with an open session and three more students."""
    session = course.ta.post(f"/courses/{course.id}/sessions").json()
    students = {}
    for name in ("ana", "ben", "cai"):
        user = make_user(f"{name}@luc.edu")
        client = client_as(user)
        assert client.post(f"/courses/join/{course.join_code}").status_code == 201
        students[name] = SimpleNamespace(user=user, client=client)
    return SimpleNamespace(course=course, session_id=session["id"], **students)


def join(client: TestClient, session_id: int, **changes: str) -> dict:
    response = client.post(f"/sessions/{session_id}/entries", json=LAB_4 | changes)
    assert response.status_code == 201, response.text
    return response.json()


def spot(client: TestClient, session_id: int) -> dict | None:
    response = client.get(f"/sessions/{session_id}/entries/me")
    assert response.status_code == 200
    return response.json()


def staff_queue(q: SimpleNamespace) -> dict:
    response = q.course.ta.get(f"/sessions/{q.session_id}/entries")
    assert response.status_code == 200
    return response.json()


# ---------- POST /sessions/{session_id}/entries ----------


def test_students_join_in_order(queue: SimpleNamespace) -> None:
    first = join(queue.ana.client, queue.session_id, topic="  Recursion  ", place="in_person")
    second = join(queue.ben.client, queue.session_id)

    assert {k: first[k] for k in ("status", "position", "ahead", "topic", "place")} == {
        "status": "waiting",
        "position": 1,
        "ahead": 0,
        "topic": "Recursion",
        "place": "in_person",
    }
    assert (second["position"], second["ahead"]) == (2, 1)


def test_a_student_has_one_spot_at_a_time(queue: SimpleNamespace) -> None:
    join(queue.ana.client, queue.session_id)

    again = queue.ana.client.post(f"/sessions/{queue.session_id}/entries", json=LAB_4)

    assert again.status_code == 409
    assert again.json() == {"detail": "You're already in this queue."}
    # After leaving, they can line up again, at the back.
    join(queue.ben.client, queue.session_id)
    assert queue.ana.client.delete(f"/sessions/{queue.session_id}/entries/me").status_code == 204
    assert join(queue.ana.client, queue.session_id)["position"] == 2


def test_nobody_joins_a_closed_session(queue: SimpleNamespace) -> None:
    assert queue.course.ta.post(f"/sessions/{queue.session_id}/close").status_code == 200

    response = queue.ana.client.post(f"/sessions/{queue.session_id}/entries", json=LAB_4)

    assert response.status_code == 409
    assert response.json() == {"detail": "This session has closed."}


@pytest.mark.parametrize(
    "body",
    [
        {"topic": "", "place": "zoom"},
        {"topic": "   ", "place": "zoom"},
        {"topic": "x" * 201, "place": "zoom"},
        {"topic": "Lab 4", "place": "hallway"},
        {"topic": "Lab 4"},
        {"topic": "Lab 4", "place": "zoom", "status": "called"},
    ],
    ids=["empty", "spaces", "too-long", "unknown-place", "no-place", "extra-field"],
)
def test_the_topic_and_place_are_checked(queue: SimpleNamespace, body: dict) -> None:
    response = queue.ana.client.post(f"/sessions/{queue.session_id}/entries", json=body)

    assert response.status_code == 422
    assert spot(queue.ana.client, queue.session_id) is None


def test_a_200_character_topic_fits(queue: SimpleNamespace) -> None:
    assert len(join(queue.ana.client, queue.session_id, topic="x" * 200)["topic"]) == 200


# ---------- GET and DELETE /sessions/{session_id}/entries/me ----------


def test_my_spot_moves_up_as_people_ahead_leave_or_are_called(queue: SimpleNamespace) -> None:
    assert spot(queue.cai.client, queue.session_id) is None
    for student in (queue.ana, queue.ben, queue.cai):
        join(student.client, queue.session_id)
    assert spot(queue.cai.client, queue.session_id)["position"] == 3

    queue.ben.client.delete(f"/sessions/{queue.session_id}/entries/me")
    assert spot(queue.cai.client, queue.session_id)["ahead"] == 1

    queue.course.ta.post(f"/sessions/{queue.session_id}/call-next")  # calls Ana
    assert spot(queue.cai.client, queue.session_id)["ahead"] == 0

    queue.course.ta.post(f"/sessions/{queue.session_id}/call-next")  # calls Cai
    called = spot(queue.cai.client, queue.session_id)
    assert (called["status"], called["position"], called["ahead"]) == ("called", None, 0)
    assert called["called_at"] is not None


def test_my_spot_never_shows_other_students(queue: SimpleNamespace) -> None:
    join(queue.ana.client, queue.session_id, topic="Ana's secret question")
    mine = join(queue.ben.client, queue.session_id)

    text = queue.ben.client.get(f"/sessions/{queue.session_id}/entries/me").text

    assert "ana" not in text.lower()
    assert set(mine) == {
        "entry_id",
        "session_id",
        "status",
        "position",
        "ahead",
        "topic",
        "place",
        "joined_at",
        "called_at",
    }


def test_leaving_marks_the_spot_left(db: Session, queue: SimpleNamespace) -> None:
    entry_id = join(queue.ana.client, queue.session_id)["entry_id"]

    response = queue.ana.client.delete(f"/sessions/{queue.session_id}/entries/me")

    assert response.status_code == 204
    entry = db.get_one(QueueEntry, entry_id)
    db.refresh(entry)
    assert (entry.status, entry.finished_at is not None) == (EntryStatus.LEFT, True)
    assert spot(queue.ana.client, queue.session_id) is None


def test_leaving_when_not_in_line_is_not_found(queue: SimpleNamespace) -> None:
    response = queue.ana.client.delete(f"/sessions/{queue.session_id}/entries/me")

    assert response.status_code == 404
    assert response.json() == {"detail": "You're not in this queue."}


def test_closing_the_session_takes_waiting_students_out(queue: SimpleNamespace) -> None:
    join(queue.ana.client, queue.session_id)

    queue.course.ta.post(f"/sessions/{queue.session_id}/close")

    assert spot(queue.ana.client, queue.session_id) is None


# ---------- GET /sessions/{session_id}/entries ----------


def test_tas_see_the_whole_queue_in_order(queue: SimpleNamespace) -> None:
    for student, topic in ((queue.ana, "Recursion"), (queue.ben, "Pointers"), (queue.cai, "Git")):
        join(student.client, queue.session_id, topic=topic)
    queue.course.ta.post(f"/sessions/{queue.session_id}/call-next")

    body = staff_queue(queue)

    assert (body["session_id"], body["open"]) == (queue.session_id, True)
    assert [(e["student_email"], e["topic"], e["status"]) for e in body["called"]] == [
        ("ana@luc.edu", "Recursion", "called")
    ]
    assert body["called"][0]["called_by"] == queue.course.users.ta.id
    assert [(e["student_email"], e["position"]) for e in body["waiting"]] == [
        ("ben@luc.edu", 1),
        ("cai@luc.edu", 2),
    ]


def test_finished_and_departed_students_leave_the_ta_view(queue: SimpleNamespace) -> None:
    join(queue.ana.client, queue.session_id)
    join(queue.ben.client, queue.session_id)
    called = queue.course.ta.post(f"/sessions/{queue.session_id}/call-next").json()
    queue.course.ta.patch(f"/entries/{called['id']}", json={"status": "helped"})
    queue.ben.client.delete(f"/sessions/{queue.session_id}/entries/me")

    body = staff_queue(queue)

    assert (body["called"], body["waiting"]) == ([], [])


# ---------- POST /sessions/{session_id}/call-next ----------


def test_call_next_calls_whoever_waited_longest(db: Session, queue: SimpleNamespace) -> None:
    join(queue.ben.client, queue.session_id)
    join(queue.ana.client, queue.session_id)

    first = queue.course.ta.post(f"/sessions/{queue.session_id}/call-next")
    second = queue.course.instructor.post(f"/sessions/{queue.session_id}/call-next")
    third = queue.course.ta.post(f"/sessions/{queue.session_id}/call-next")

    assert first.status_code == 200
    assert (first.json()["student_email"], first.json()["status"]) == ("ben@luc.edu", "called")
    assert second.json()["student_email"] == "ana@luc.edu"
    assert second.json()["called_by"] == queue.course.users.instructor.id
    assert third.status_code == 409
    assert third.json() == {"detail": "No one is waiting."}


# ---------- PATCH /entries/{entry_id} ----------


@pytest.mark.parametrize("outcome", ["helped", "no_show"])
def test_a_called_student_is_marked_helped_or_no_show(
    db: Session, queue: SimpleNamespace, outcome: str
) -> None:
    join(queue.ana.client, queue.session_id)
    called = queue.course.ta.post(f"/sessions/{queue.session_id}/call-next").json()

    response = queue.course.ta.patch(f"/entries/{called['id']}", json={"status": outcome})
    again = queue.course.ta.patch(f"/entries/{called['id']}", json={"status": outcome})

    assert (response.status_code, response.json()["status"]) == (200, outcome)
    entry = db.get_one(QueueEntry, called["id"])
    db.refresh(entry)
    assert entry.finished_at is not None
    assert again.status_code == 409
    # Finished, so they can join again for a new question.
    assert join(queue.ana.client, queue.session_id)["position"] == 1


def test_a_waiting_student_cannot_be_marked(queue: SimpleNamespace) -> None:
    entry_id = join(queue.ana.client, queue.session_id)["entry_id"]

    response = queue.course.ta.patch(f"/entries/{entry_id}", json={"status": "helped"})

    assert response.status_code == 409
    assert spot(queue.ana.client, queue.session_id)["status"] == "waiting"


@pytest.mark.parametrize("outcome", ["waiting", "called", "left", "lost"])
def test_only_helped_or_no_show_can_be_set(queue: SimpleNamespace, outcome: str) -> None:
    join(queue.ana.client, queue.session_id)
    called = queue.course.ta.post(f"/sessions/{queue.session_id}/call-next").json()

    response = queue.course.ta.patch(f"/entries/{called['id']}", json={"status": outcome})

    assert response.status_code == 422


def test_a_called_student_can_still_be_marked_after_the_session_closes(
    queue: SimpleNamespace,
) -> None:
    join(queue.ana.client, queue.session_id)
    called = queue.course.ta.post(f"/sessions/{queue.session_id}/call-next").json()
    queue.course.ta.post(f"/sessions/{queue.session_id}/close")

    response = queue.course.ta.patch(f"/entries/{called['id']}", json={"status": "helped"})

    assert response.status_code == 200


def test_marking_an_entry_that_does_not_exist_is_not_found(queue: SimpleNamespace) -> None:
    response = queue.course.ta.patch("/entries/999999", json={"status": "helped"})

    assert response.status_code == 404
    assert response.json() == {"detail": "Entry not found."}


# ---------- Who may call what ----------


def test_students_cannot_use_the_ta_endpoints(queue: SimpleNamespace) -> None:
    join(queue.ana.client, queue.session_id)
    join(queue.ben.client, queue.session_id)
    called = queue.course.ta.post(f"/sessions/{queue.session_id}/call-next").json()
    student = queue.ben.client

    assert student.get(f"/sessions/{queue.session_id}/entries").status_code == 403
    assert student.post(f"/sessions/{queue.session_id}/call-next").status_code == 403
    marked = student.patch(f"/entries/{called['id']}", json={"status": "helped"})
    assert marked.status_code == 403
    # Nothing changed: Ana is still called, and Ben is still waiting.
    body = staff_queue(queue)
    assert [e["student_email"] for e in body["called"]] == ["ana@luc.edu"]
    assert [e["student_email"] for e in body["waiting"]] == ["ben@luc.edu"]


@pytest.mark.parametrize("who", ["ta", "instructor"])
def test_staff_cannot_use_the_student_endpoints(queue: SimpleNamespace, who: str) -> None:
    staff = getattr(queue.course, who)

    assert staff.post(f"/sessions/{queue.session_id}/entries", json=LAB_4).status_code == 403
    assert staff.get(f"/sessions/{queue.session_id}/entries/me").status_code == 403
    assert staff.delete(f"/sessions/{queue.session_id}/entries/me").status_code == 403


def test_outsiders_cannot_see_or_touch_the_queue(queue: SimpleNamespace) -> None:
    join(queue.ana.client, queue.session_id)
    called_id = queue.course.ta.post(f"/sessions/{queue.session_id}/call-next").json()["id"]
    outsider = queue.course.outsider
    session_url = f"/sessions/{queue.session_id}"

    responses = [
        outsider.post(f"{session_url}/entries", json=LAB_4),
        outsider.get(f"{session_url}/entries"),
        outsider.get(f"{session_url}/entries/me"),
        outsider.delete(f"{session_url}/entries/me"),
        outsider.post(f"{session_url}/call-next"),
        outsider.patch(f"/entries/{called_id}", json={"status": "helped"}),
    ]

    assert [r.status_code for r in responses] == [404] * 6
    assert staff_queue(queue)["called"][0]["status"] == "called"


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/sessions/1/entries", LAB_4),
        ("GET", "/sessions/1/entries", None),
        ("GET", "/sessions/1/entries/me", None),
        ("DELETE", "/sessions/1/entries/me", None),
        ("POST", "/sessions/1/call-next", None),
        ("PATCH", "/entries/1", {"status": "helped"}),
    ],
)
def test_every_queue_endpoint_needs_sign_in(
    anonymous: TestClient, method: str, path: str, body: dict | None
) -> None:
    response = anonymous.request(method, path, json=body)

    assert response.status_code == 401
    assert response.json() == {"detail": "Sign in to continue."}
