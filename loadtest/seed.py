"""Makes a course for the load test: an instructor who is also the TA, N students, open
office hours, and a signed-in session for each person. Prints them as JSON.

It runs inside the API container, which has the app's code and the database address:

    docker compose exec -T -e STUDENTS=200 api python - < loadtest/seed.py > loadtest/people.json

Every row it makes belongs to the course it makes, and the email addresses end in
@loadtest.luc.edu, so they're easy to find and delete.
"""

import json
import os
import secrets
from datetime import timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.auth import hash_token, new_token
from app.db import get_engine
from app.models import AuthSession, Course, CourseMember, OfficeHoursSession, Role, User

STUDENTS = int(os.environ.get("STUDENTS", "200"))
run = secrets.token_hex(3)


def person(db: Session, email: str) -> tuple[User, str]:
    user = User(email=email, name=email.split("@")[0])
    db.add(user)
    db.flush()
    token = new_token()
    db.add(
        AuthSession(
            user_id=user.id,
            token_hash=hash_token(token),
            expires_at=func.now() + timedelta(days=1),
        )
    )
    return user, token


with Session(get_engine()) as db:
    ta, ta_token = person(db, f"ta-{run}@loadtest.luc.edu")
    course = Course(
        code="LOAD 200",
        title="Load test",
        term="Never",
        join_code=secrets.token_hex(4).upper(),
        created_by=ta.id,
    )
    db.add(course)
    db.flush()
    db.add(CourseMember(course_id=course.id, user_id=ta.id, role=Role.INSTRUCTOR))
    students = []
    for n in range(STUDENTS):
        student, token = person(db, f"student{n}-{run}@loadtest.luc.edu")
        db.add(CourseMember(course_id=course.id, user_id=student.id, role=Role.STUDENT))
        students.append(token)
    session = OfficeHoursSession(course_id=course.id, opened_by=ta.id)
    db.add(session)
    db.commit()
    print(
        json.dumps(
            {
                "course_id": course.id,
                "session_id": session.id,
                "ta": ta_token,
                "students": students,
            }
        )
    )
