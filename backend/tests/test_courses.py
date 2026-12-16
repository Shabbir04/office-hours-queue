"""The course endpoints: what each one does, and who is allowed to call it."""

import re
from collections.abc import Callable
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api import courses
from app.models import (
    Course,
    CourseMember,
    EntryStatus,
    OfficeHoursSession,
    Place,
    QueueEntry,
    Role,
    User,
)

NEW_COURSE = {"code": "COMP 330", "title": "Software Engineering", "term": "Spring 2027"}


@pytest.fixture
def course(
    make_user: Callable[[str], User], client_as: Callable[[User], TestClient]
) -> SimpleNamespace:
    """A course set up through the API: its instructor, a TA, a student, and an outsider.

    course.student is a test client signed in as the student; course.users.student is the user.
    """
    users = SimpleNamespace(
        **{
            name: make_user(f"{name}@luc.edu")
            for name in ("instructor", "ta", "student", "outsider")
        }
    )
    clients = {name: client_as(user) for name, user in vars(users).items()}

    created = clients["instructor"].post("/courses", json=NEW_COURSE)
    assert created.status_code == 201
    course_id, join_code = created.json()["id"], created.json()["join_code"]
    added = clients["instructor"].post(f"/courses/{course_id}/tas", json={"email": "ta@luc.edu"})
    assert added.status_code == 201
    assert clients["student"].post(f"/courses/join/{join_code}").status_code == 201

    return SimpleNamespace(id=course_id, join_code=join_code, users=users, **clients)


def role_in_course(db: Session, course_id: int, user: User) -> Role | None:
    return db.scalar(
        select(CourseMember.role).where(
            CourseMember.course_id == course_id, CourseMember.user_id == user.id
        )
    )


# ---------- POST /courses ----------


def test_anyone_signed_in_can_create_a_course_and_becomes_its_instructor(
    db: Session, make_user: Callable[[str], User], client_as: Callable[[User], TestClient]
) -> None:
    alice = make_user("alice@luc.edu")

    response = client_as(alice).post(
        "/courses", json={"code": "  COMP 330 ", "title": "Software Engineering", "term": "Fall"}
    )

    assert response.status_code == 201
    body = response.json()
    assert {key: body[key] for key in ("code", "title", "term", "role")} == {
        "code": "COMP 330",
        "title": "Software Engineering",
        "term": "Fall",
        "role": "instructor",
    }
    assert re.fullmatch(f"[{courses.JOIN_CODE_ALPHABET}]{{8}}", body["join_code"])
    assert db.get_one(Course, body["id"]).created_by == alice.id
    assert role_in_course(db, body["id"], alice) == Role.INSTRUCTOR


@pytest.mark.parametrize(
    "changes",
    [
        {"code": ""},
        {"code": "   "},
        {"code": "C" * 21},
        {"title": "T" * 201},
        {"term": None},
        {"room": "Cuneo 103"},
    ],
    ids=["empty", "only-spaces", "code-too-long", "title-too-long", "missing-term", "unknown"],
)
def test_course_fields_are_checked(
    db: Session,
    make_user: Callable[[str], User],
    client_as: Callable[[User], TestClient],
    changes: dict[str, object],
) -> None:
    body = {key: value for key, value in (NEW_COURSE | changes).items() if value is not None}

    response = client_as(make_user("alice@luc.edu")).post("/courses", json=body)

    assert response.status_code == 422
    assert db.scalar(select(func.count()).select_from(Course)) == 0


def test_a_join_code_that_is_taken_is_replaced(
    course: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    codes = iter([course.join_code, "ZZZZ2222"])
    monkeypatch.setattr(courses, "new_join_code", lambda: next(codes))

    response = course.outsider.post("/courses", json=NEW_COURSE)

    assert response.status_code == 201
    assert response.json()["join_code"] == "ZZZZ2222"


# ---------- GET /courses ----------


def test_courses_lists_my_courses_with_my_role(course: SimpleNamespace) -> None:
    def listed(client: TestClient) -> list[tuple[int, str, str | None]]:
        response = client.get("/courses")
        assert response.status_code == 200
        return [(c["id"], c["role"], c["join_code"]) for c in response.json()]

    assert listed(course.instructor) == [(course.id, "instructor", course.join_code)]
    assert listed(course.ta) == [(course.id, "ta", course.join_code)]
    # Students don't get the join code; they already used it.
    assert listed(course.student) == [(course.id, "student", None)]
    assert listed(course.outsider) == []

    newer = course.student.post("/courses", json=NEW_COURSE | {"code": "COMP 271"}).json()
    assert listed(course.student) == [
        (newer["id"], "instructor", newer["join_code"]),
        (course.id, "student", None),
    ]


# ---------- POST /courses/join/{join_code} ----------


def test_joining_with_the_code_adds_a_student(course: SimpleNamespace) -> None:
    first = course.outsider.post(f"/courses/join/{course.join_code.lower()}")
    again = course.outsider.post(f"/courses/join/{course.join_code}")

    assert (first.status_code, first.json()["role"]) == (201, "student")
    assert (again.status_code, again.json()["role"]) == (200, "student")
    assert [c["id"] for c in course.outsider.get("/courses").json()] == [course.id]


def test_staff_who_use_the_join_code_keep_their_role(course: SimpleNamespace) -> None:
    for client, role in ((course.ta, "ta"), (course.instructor, "instructor")):
        response = client.post(f"/courses/join/{course.join_code}")
        assert (response.status_code, response.json()["role"]) == (200, role)


def test_an_unknown_join_code_is_not_found(course: SimpleNamespace) -> None:
    response = course.outsider.post("/courses/join/NOPE2345")

    assert response.status_code == 404
    assert course.outsider.get("/courses").json() == []


# ---------- POST and GET /courses/{course_id}/tas ----------


def test_the_instructor_adds_a_ta_by_email(db: Session, course: SimpleNamespace) -> None:
    response = course.instructor.post(
        f"/courses/{course.id}/tas", json={"email": "  New.TA@LUC.edu "}
    )

    assert response.status_code == 201
    new_ta = db.scalars(select(User).where(User.email == "new.ta@luc.edu")).one()
    assert response.json() == {
        "user_id": new_ta.id,
        "email": "new.ta@luc.edu",
        "name": None,
        "role": "ta",
    }
    assert [ta["email"] for ta in course.instructor.get(f"/courses/{course.id}/tas").json()] == [
        "new.ta@luc.edu",
        "ta@luc.edu",
    ]


def test_adding_a_student_as_a_ta_makes_them_a_ta(db: Session, course: SimpleNamespace) -> None:
    response = course.instructor.post(
        f"/courses/{course.id}/tas", json={"email": "student@luc.edu"}
    )
    again = course.instructor.post(f"/courses/{course.id}/tas", json={"email": "student@luc.edu"})

    assert (response.status_code, response.json()["role"]) == (200, "ta")
    assert (again.status_code, again.json()["role"]) == (200, "ta")
    assert role_in_course(db, course.id, course.users.student) == Role.TA


@pytest.mark.parametrize(
    "email",
    ["ta@gmail.com", "ta@luc.edu.example.com", "ta@mail.luc.edu", "luc.edu", "", "a b@luc.edu"],
)
def test_a_ta_needs_a_luc_edu_email(course: SimpleNamespace, email: str) -> None:
    response = course.instructor.post(f"/courses/{course.id}/tas", json={"email": email})

    assert response.status_code == 422


def test_the_instructor_cannot_be_added_as_a_ta(db: Session, course: SimpleNamespace) -> None:
    response = course.instructor.post(
        f"/courses/{course.id}/tas", json={"email": "instructor@luc.edu"}
    )

    assert response.status_code == 409
    assert role_in_course(db, course.id, course.users.instructor) == Role.INSTRUCTOR


def test_the_ta_list_shows_only_tas(course: SimpleNamespace) -> None:
    response = course.instructor.get(f"/courses/{course.id}/tas")

    assert response.status_code == 200
    assert response.json() == [
        {"user_id": course.users.ta.id, "email": "ta@luc.edu", "name": None, "role": "ta"}
    ]


# ---------- DELETE /courses/{course_id}/members/{user_id} ----------


def test_the_instructor_removes_a_ta_or_a_student(course: SimpleNamespace) -> None:
    for name in ("ta", "student"):
        user_id = getattr(course.users, name).id

        removed = course.instructor.delete(f"/courses/{course.id}/members/{user_id}")
        removed_again = course.instructor.delete(f"/courses/{course.id}/members/{user_id}")

        assert removed.status_code == 204
        assert removed_again.status_code == 404
        assert getattr(course, name).get("/courses").json() == []


def test_a_removed_student_leaves_the_queue(db: Session, course: SimpleNamespace) -> None:
    session = OfficeHoursSession(course_id=course.id, opened_by=course.users.ta.id)
    db.add(session)
    db.flush()
    entry = QueueEntry(
        session_id=session.id, student_id=course.users.student.id, topic="Lab 4", place=Place.ZOOM
    )
    db.add(entry)
    db.flush()

    response = course.instructor.delete(f"/courses/{course.id}/members/{course.users.student.id}")

    assert response.status_code == 204
    db.refresh(entry)
    assert entry.status == EntryStatus.LEFT
    assert entry.finished_at is not None


def test_the_instructor_cannot_be_removed(db: Session, course: SimpleNamespace) -> None:
    response = course.instructor.delete(
        f"/courses/{course.id}/members/{course.users.instructor.id}"
    )

    assert response.status_code == 409
    assert role_in_course(db, course.id, course.users.instructor) == Role.INSTRUCTOR


# ---------- Who may call what ----------

INSTRUCTOR_ONLY = [
    ("POST", "/courses/{course_id}/tas", {"email": "someone@luc.edu"}),
    ("GET", "/courses/{course_id}/tas", None),
    ("DELETE", "/courses/{course_id}/members/{student_id}", None),
]


@pytest.mark.parametrize(("method", "path", "body"), INSTRUCTOR_ONLY)
@pytest.mark.parametrize(
    ("who", "expected"),
    [("student", 403), ("ta", 403), ("outsider", 404)],
    ids=["student-is-refused", "ta-is-refused", "outsider-cant-see-course"],
)
def test_only_the_instructor_manages_the_course(
    db: Session,
    course: SimpleNamespace,
    method: str,
    path: str,
    body: dict[str, str] | None,
    who: str,
    expected: int,
) -> None:
    url = path.format(course_id=course.id, student_id=course.users.student.id)

    response = getattr(course, who).request(method, url, json=body)

    assert response.status_code == expected
    # Nothing changed: the student is still a student, and no one new was added.
    assert role_in_course(db, course.id, course.users.student) == Role.STUDENT
    assert db.scalar(select(User).where(User.email == "someone@luc.edu")) is None


@pytest.mark.parametrize(("method", "path", "body"), INSTRUCTOR_ONLY)
def test_a_course_that_does_not_exist_is_not_found(
    course: SimpleNamespace, method: str, path: str, body: dict[str, str] | None
) -> None:
    url = path.format(course_id=course.id + 1000, student_id=course.users.student.id)

    assert course.instructor.request(method, url, json=body).status_code == 404


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/courses", NEW_COURSE),
        ("GET", "/courses", None),
        ("POST", "/courses/join/ABCD2345", None),
        *INSTRUCTOR_ONLY,
    ],
)
def test_every_course_endpoint_needs_sign_in(
    anonymous: TestClient, method: str, path: str, body: dict[str, str] | None
) -> None:
    response = anonymous.request(method, path.format(course_id=1, student_id=1), json=body)

    assert response.status_code == 401
    assert response.json() == {"detail": "Sign in to continue."}
