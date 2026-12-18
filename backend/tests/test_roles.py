"""Every endpoint, tried by each kind of person, against the "Who" column of the API table
in docs/spec.md.

Each case gets a new course, so one person's request can't change what the next one sees.
test_every_endpoint_is_in_the_table fails when an endpoint is added without a row here.
"""

from dataclasses import dataclass, field
from types import SimpleNamespace

import pytest
from fastapi.routing import APIWebSocketRoute
from fastapi.testclient import TestClient

from app.api import live
from app.main import API_PREFIX

PEOPLE = ("signed out", "outsider", "student", "ta", "instructor")

# Who may use an endpoint, as the spec says, and what everyone else gets.
ALLOWED = {
    "anyone": set(PEOPLE),
    "signed in": {"outsider", "student", "ta", "instructor"},
    "member": {"student", "ta", "instructor"},
    "staff": {"ta", "instructor"},
    "instructor": {"instructor"},
    "student": {"student"},
}


def refused(person: str) -> int:
    """The status a person gets from an endpoint they may not use."""
    if person == "signed out":
        return 401
    if person == "outsider":
        return 404  # a course you're not in looks like one that doesn't exist
    return 403


@dataclass
class Case:
    method: str
    path: str  # with {course}, {session}, {entry}, {student_id}, {join_code}
    who: str  # a key of ALLOWED
    ok: int  # what an allowed person gets
    body: dict | None = None
    # How the course starts: "waiting" (office hours open, the student in line),
    # "empty" (open, nobody in line), "called" (the student called), or "closed".
    start: str = "waiting"
    # Allowed people who get something else, and why.
    ok_for: dict[str, int] = field(default_factory=dict)

    def __str__(self) -> str:
        return f"{self.method} {self.path}"


CASES = [
    Case("GET", "/health", "anyone", 200),
    Case("POST", "/auth/magic-link", "anyone", 202, {"email": "someone@luc.edu"}),
    Case("POST", "/auth/verify", "anyone", 400, {"token": "not-a-real-token"}),
    Case("POST", "/auth/logout", "anyone", 204),
    Case("GET", "/me", "signed in", 200),
    Case("PATCH", "/me", "signed in", 200, {"name": "Ada"}),
    Case(
        "POST",
        "/courses",
        "signed in",
        201,
        {"code": "COMP 271", "title": "Data Structures", "term": "Spring 2027"},
    ),
    Case("GET", "/courses", "signed in", 200),
    Case("GET", "/courses/{course}", "member", 200),
    # Anyone signed in can join; people already in the course keep their role.
    Case(
        "POST",
        "/courses/join/{join_code}",
        "signed in",
        201,
        ok_for={"student": 200, "ta": 200, "instructor": 200},
    ),
    Case("GET", "/courses/{course}/tas", "instructor", 200),
    Case("POST", "/courses/{course}/tas", "instructor", 201, {"email": "new.ta@luc.edu"}),
    Case("DELETE", "/courses/{course}/members/{student_id}", "instructor", 204),
    Case("GET", "/courses/{course}/stats", "instructor", 200),
    Case("POST", "/courses/{course}/sessions", "staff", 201, start="closed"),
    Case("GET", "/courses/{course}/sessions/current", "member", 200),
    Case("GET", "/courses/{course}/state", "member", 200),
    Case("POST", "/sessions/{session}/close", "staff", 200),
    Case(
        "POST",
        "/sessions/{session}/entries",
        "student",
        201,
        {"topic": "Lab 4", "place": "zoom"},
        start="empty",
    ),
    Case("GET", "/sessions/{session}/entries", "staff", 200),
    Case("GET", "/sessions/{session}/entries/me", "student", 200),
    Case("DELETE", "/sessions/{session}/entries/me", "student", 204),
    Case("POST", "/sessions/{session}/call-next", "staff", 200),
    Case("PATCH", "/entries/{entry}", "staff", 200, {"status": "helped"}, start="called"),
]


def expected(case: Case, person: str) -> int:
    if person in ALLOWED[case.who]:
        return case.ok_for.get(person, case.ok)
    return refused(person)


def set_up(course: SimpleNamespace, start: str) -> dict[str, object]:
    """Puts the course in the state the case needs, and returns the ids for its path."""
    ids: dict[str, object] = {
        "course": course.id,
        "join_code": course.join_code,
        "student_id": course.users.student.id,
        "session": 0,
        "entry": 0,
    }
    if start == "closed":
        return ids
    opened = course.instructor.post(f"/courses/{course.id}/sessions")
    assert opened.status_code == 201
    ids["session"] = opened.json()["id"]
    if start == "empty":
        return ids
    joined = course.student.post(
        f"/sessions/{ids['session']}/entries", json={"topic": "Recursion", "place": "in_person"}
    )
    assert joined.status_code == 201
    ids["entry"] = joined.json()["entry_id"]
    if start == "called":
        assert course.instructor.post(f"/sessions/{ids['session']}/call-next").status_code == 200
    return ids


@pytest.mark.parametrize("person", PEOPLE)
@pytest.mark.parametrize("case", CASES, ids=str)
def test_each_person_gets_what_the_spec_says(
    case: Case, person: str, course: SimpleNamespace, anonymous: TestClient
) -> None:
    ids = set_up(course, case.start)
    client: TestClient = {
        "signed out": anonymous,
        "outsider": course.outsider,
        "student": course.student,
        "ta": course.ta,
        "instructor": course.instructor,
    }[person]
    response = client.request(case.method, case.path.format(**ids), json=case.body)
    assert response.status_code == expected(case, person), response.text


def test_every_endpoint_is_in_the_table(client: TestClient) -> None:
    routes = {
        f"{method.upper()} {path.removeprefix(API_PREFIX)}"
        for path, operations in client.app.openapi()["paths"].items()
        for method in operations
    }
    in_table = {
        f"{case.method} {case.path}".replace("{course}", "{course_id}")
        .replace("{session}", "{session_id}")
        .replace("{entry}", "{entry_id}")
        .replace("{student_id}", "{user_id}")
        for case in CASES
    }
    assert routes == in_table


def test_the_only_websocket_is_the_live_queue() -> None:
    """Its role rules are tested in test_live.py: signed out 4401, not in the course 4404,
    and students see only their own spot."""
    websockets = [r.path for r in live.router.routes if isinstance(r, APIWebSocketRoute)]
    assert websockets == ["/courses/{course_id}/live"]


def test_refusals_are_the_usual_ones() -> None:
    """A guard on the table itself: allowed people get success codes (or 400 for a bad
    token), and refusals are only ever 401, 403 or 404."""
    for case in CASES:
        for person in PEOPLE:
            status = expected(case, person)
            if person in ALLOWED[case.who]:
                assert status < 300 or status == 400, (str(case), person)
            else:
                assert status in (401, 403, 404), (str(case), person)
