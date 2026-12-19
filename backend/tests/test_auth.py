"""Sign-in with a magic link, sessions, sign-out, and /me."""

import logging
import re
from collections.abc import Callable
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.auth import SESSION_COOKIE, hash_token
from app.config import Settings
from app.mail import LogMailer, SmtpMailer, mailer_for
from app.models import AuthSession, LoginToken, User

Browser = Callable[..., TestClient]


def link_token(mailbox, to: str | None = None) -> str:
    email = mailbox.sent[-1]
    if to is not None:
        assert email.to == to
    match = re.search(r"http://testserver/signin#token=([A-Za-z0-9_-]+)", email.body)
    assert match, email.body
    return match.group(1)


def sign_in(client: TestClient, mailbox, email: str) -> dict:
    assert client.post("/auth/magic-link", json={"email": email}).status_code == 202
    response = client.post("/auth/verify", json={"token": link_token(mailbox)})
    assert response.status_code == 200, response.text
    return response.json()


# ---------- POST /auth/magic-link ----------


def test_a_luc_edu_address_gets_a_one_time_link(db: Session, browser: Browser, mailbox) -> None:
    response = browser().post("/auth/magic-link", json={"email": "  Ana@LUC.edu "})

    assert response.status_code == 202
    assert response.json() == {"detail": "Check your luc.edu inbox for a sign-in link."}
    assert len(mailbox.sent) == 1
    assert mailbox.sent[0].to == "ana@luc.edu"
    assert "works once, for the next 15 minutes" in mailbox.sent[0].body
    assert "only in the browser where you open it" in mailbox.sent[0].body
    token = link_token(mailbox)
    stored = db.scalars(select(LoginToken)).one()
    # Only the hash is stored, never the token itself.
    assert (stored.email, stored.token_hash) == ("ana@luc.edu", hash_token(token))
    assert token not in stored.token_hash


@pytest.mark.parametrize(
    "email",
    ["ana@gmail.com", "ana@luc.edu.example.com", "ana@mail.luc.edu", "ana", "", "a b@luc.edu"],
)
def test_other_addresses_are_refused(
    db: Session,
    browser: Browser,
    mailbox,
    email: str,
) -> None:
    response = browser().post("/auth/magic-link", json={"email": email})

    assert response.status_code == 422
    assert mailbox.sent == []
    assert db.scalar(select(func.count()).select_from(LoginToken)) == 0


def test_too_many_links_for_one_address_are_refused(browser: Browser, mailbox) -> None:
    client = browser()
    for _ in range(5):
        assert client.post("/auth/magic-link", json={"email": "ana@luc.edu"}).status_code == 202

    sixth = client.post("/auth/magic-link", json={"email": "ana@luc.edu"})

    assert sixth.status_code == 429
    assert len(mailbox.sent) == 5
    # Other addresses aren't affected.
    assert client.post("/auth/magic-link", json={"email": "ben@luc.edu"}).status_code == 202


def test_a_failed_email_is_logged_and_the_answer_stays_the_same(
    browser: Browser, caplog: pytest.LogCaptureFixture
) -> None:
    class BrokenMailer:
        def send(self, to: str, subject: str, body: str) -> None:
            raise OSError("SMTP server unreachable")

    with caplog.at_level(logging.ERROR, logger="app.auth"):
        response = browser(mailer=BrokenMailer()).post(
            "/auth/magic-link", json={"email": "ana@luc.edu"}
        )

    assert response.status_code == 202
    assert "Couldn't send the sign-in email to ana@luc.edu" in caplog.text


# ---------- POST /auth/verify ----------


def test_the_link_signs_you_in(db: Session, browser: Browser, mailbox) -> None:
    client = browser()
    client.post("/auth/magic-link", json={"email": "ana@luc.edu"})

    response = client.post("/auth/verify", json={"token": link_token(mailbox)})

    assert response.status_code == 200
    user = db.scalars(select(User).where(User.email == "ana@luc.edu")).one()
    assert response.json() == {"id": user.id, "email": "ana@luc.edu", "name": None, "courses": []}
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{SESSION_COOKIE}=")
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    assert "Path=/" in cookie
    assert "Secure" not in cookie  # http:// app; see the https test below
    # The cookie works on every endpoint, through the real sign-in check.
    assert client.get("/me").json()["email"] == "ana@luc.edu"
    assert client.get("/courses").status_code == 200


def test_cookies_are_secure_when_the_app_uses_https(browser: Browser, mailbox) -> None:
    client = browser(app_url="https://queue.example.edu")
    client.post("/auth/magic-link", json={"email": "ana@luc.edu"})
    token = re.search(r"https://queue\.example\.edu/signin#token=(\S+)", mailbox.sent[0].body)

    response = client.post("/auth/verify", json={"token": token.group(1)})

    assert "Secure" in response.headers["set-cookie"]


def test_a_link_works_only_once(browser: Browser, mailbox) -> None:
    client = browser()
    client.post("/auth/magic-link", json={"email": "ana@luc.edu"})
    token = link_token(mailbox)
    assert client.post("/auth/verify", json={"token": token}).status_code == 200

    again = browser().post("/auth/verify", json={"token": token})

    assert again.status_code == 400
    assert "expired or was already used" in again.json()["detail"]


def test_an_expired_link_is_refused(db: Session, browser: Browser, mailbox) -> None:
    client = browser()
    client.post("/auth/magic-link", json={"email": "ana@luc.edu"})
    db.execute(update(LoginToken).values(expires_at=func.now() - timedelta(minutes=1)))

    response = client.post("/auth/verify", json={"token": link_token(mailbox)})

    assert response.status_code == 400


def test_signing_in_cancels_the_other_links(browser: Browser, mailbox) -> None:
    client = browser()
    client.post("/auth/magic-link", json={"email": "ana@luc.edu"})
    first = link_token(mailbox)
    client.post("/auth/magic-link", json={"email": "ana@luc.edu"})
    assert client.post("/auth/verify", json={"token": link_token(mailbox)}).status_code == 200

    assert browser().post("/auth/verify", json={"token": first}).status_code == 400


@pytest.mark.parametrize("token", ["not-a-real-token", "x" * 200])
def test_a_made_up_token_is_refused(browser: Browser, token: str) -> None:
    assert browser().post("/auth/verify", json={"token": token}).status_code == 400


def test_sessions_are_stored_only_as_hashes(db: Session, browser: Browser, mailbox) -> None:
    client = browser()
    sign_in(client, mailbox, "ana@luc.edu")

    cookie = client.cookies[SESSION_COOKIE]
    stored = db.scalars(select(AuthSession)).one()
    assert stored.token_hash == hash_token(cookie)
    assert cookie not in stored.token_hash


# ---------- Sessions and sign-out ----------


def test_signing_out_ends_the_session(db: Session, browser: Browser, mailbox) -> None:
    client = browser()
    sign_in(client, mailbox, "ana@luc.edu")
    stolen_copy = client.cookies[SESSION_COOKIE]

    response = client.post("/auth/logout")

    assert response.status_code == 204
    assert f'{SESSION_COOKIE}=""' in response.headers["set-cookie"]
    assert client.get("/me").status_code == 401
    # The old cookie no longer works anywhere, even if someone kept a copy.
    other = browser()
    other.cookies.set(SESSION_COOKIE, stolen_copy)
    assert other.get("/me").status_code == 401


def test_signing_out_when_signed_out_is_fine(browser: Browser) -> None:
    assert browser().post("/auth/logout").status_code == 204


def test_an_expired_session_is_refused(db: Session, browser: Browser, mailbox) -> None:
    client = browser()
    sign_in(client, mailbox, "ana@luc.edu")
    db.execute(update(AuthSession).values(expires_at=func.now()))

    assert client.get("/me").status_code == 401


def test_a_made_up_cookie_is_refused(browser: Browser) -> None:
    client = browser()
    client.cookies.set(SESSION_COOKIE, "made-up")

    assert client.get("/me").status_code == 401


# ---------- /me ----------


def test_me_lists_my_role_in_each_course(browser: Browser, mailbox) -> None:
    client = browser()
    sign_in(client, mailbox, "ana@luc.edu")
    course = client.post(
        "/courses", json={"code": "COMP 330", "title": "Software Eng", "term": "Spring 2027"}
    ).json()

    assert client.get("/me").json()["courses"] == [
        {"course_id": course["id"], "role": "instructor"}
    ]


def test_people_set_the_name_tas_see(browser: Browser, mailbox) -> None:
    client = browser()
    sign_in(client, mailbox, "ana@luc.edu")

    response = client.patch("/me", json={"name": "  Ana Reyes "})

    assert (response.status_code, response.json()["name"]) == (200, "Ana Reyes")
    assert client.patch("/me", json={"name": "   "}).status_code == 422
    assert client.patch("/me", json={"name": "x" * 101}).status_code == 422
    assert client.get("/me").json()["name"] == "Ana Reyes"


@pytest.mark.parametrize(("method", "body"), [("GET", None), ("PATCH", {"name": "Ana"})])
def test_me_needs_sign_in(browser: Browser, method: str, body: dict | None) -> None:
    assert browser().request(method, "/me", json=body).status_code == 401


# ---------- Roles, with real sign-in ----------


def test_a_signed_in_student_cannot_use_ta_endpoints(browser: Browser, mailbox) -> None:
    instructor, student = browser(), browser()
    sign_in(instructor, mailbox, "prof@luc.edu")
    sign_in(student, mailbox, "ana@luc.edu")
    course = instructor.post(
        "/courses", json={"code": "COMP 330", "title": "Software Eng", "term": "Spring 2027"}
    ).json()
    session = instructor.post(f"/courses/{course['id']}/sessions").json()
    assert student.post(f"/courses/join/{course['join_code']}").status_code == 201
    joined = student.post(
        f"/sessions/{session['id']}/entries", json={"topic": "Lab 4", "place": "zoom"}
    )
    assert joined.status_code == 201

    assert student.get(f"/sessions/{session['id']}/entries").status_code == 403
    assert student.post(f"/sessions/{session['id']}/call-next").status_code == 403
    assert student.post(f"/sessions/{session['id']}/close").status_code == 403
    assert student.post(f"/courses/{course['id']}/sessions").status_code == 403
    assert (
        student.post(f"/courses/{course['id']}/tas", json={"email": "x@luc.edu"}).status_code == 403
    )
    assert instructor.post(f"/sessions/{session['id']}/call-next").status_code == 200


# ---------- Cross-site requests ----------


def test_changes_from_other_websites_are_refused(browser: Browser, mailbox) -> None:
    client = browser()

    evil = client.post(
        "/auth/magic-link",
        json={"email": "ana@luc.edu"},
        headers={"Origin": "https://evil.example"},
    )
    ours = client.post(
        "/auth/magic-link",
        json={"email": "ana@luc.edu"},
        headers={"Origin": "http://testserver"},
    )
    reading = client.get("/health", headers={"Origin": "https://evil.example"})

    assert (evil.status_code, evil.json()) == (403, {"detail": "Cross-site request refused."})
    assert ours.status_code == 202
    assert reading.status_code == 200
    assert len(mailbox.sent) == 1


# ---------- Sending email ----------


def test_without_smtp_the_link_goes_to_the_log(caplog: pytest.LogCaptureFixture) -> None:
    mailer = mailer_for(Settings())
    assert isinstance(mailer, LogMailer)

    with caplog.at_level(logging.WARNING, logger="app.mail"):
        mailer.send("ana@luc.edu", "Subject", "the link")

    assert "ana@luc.edu" in caplog.text
    assert "the link" in caplog.text


@pytest.mark.parametrize("starttls", [True, False])
def test_smtp_settings_are_used(monkeypatch: pytest.MonkeyPatch, starttls: bool) -> None:
    calls: list[tuple] = []

    class FakeSMTP:
        def __init__(self, host: str, port: int, timeout: int) -> None:
            calls.append(("connect", host, port))

        def __enter__(self) -> "FakeSMTP":
            return self

        def __exit__(self, *args: object) -> None:
            calls.append(("quit",))

        def starttls(self) -> None:
            calls.append(("starttls",))

        def login(self, username: str, password: str) -> None:
            calls.append(("login", username, password))

        def send_message(self, message) -> None:
            calls.append(("send", message["From"], message["To"], message["Subject"]))

    monkeypatch.setattr("app.mail.smtplib.SMTP", FakeSMTP)
    settings = Settings(
        smtp_host="smtp.gmail.com",
        smtp_starttls=starttls,
        smtp_username="queue@gmail.com",
        smtp_password="app-password",
        mail_from="Office Hours Queue <queue@gmail.com>",
    )
    mailer = mailer_for(settings)
    assert isinstance(mailer, SmtpMailer)

    mailer.send("ana@luc.edu", "Sign in", "body")

    expected = [("connect", "smtp.gmail.com", 587)]
    expected += [("starttls",)] if starttls else []
    expected += [
        ("login", "queue@gmail.com", "app-password"),
        ("send", "Office Hours Queue <queue@gmail.com>", "ana@luc.edu", "Sign in"),
        ("quit",),
    ]
    assert calls == expected
