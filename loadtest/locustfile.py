"""A busy office hours: 200 students in one queue, each with the course page open, and a TA
calling the next student every few seconds.

Each student does what the real page does: loads the course once, keeps the live
WebSocket open, joins the line, and joins again a little after being helped. The TA calls
the next student and marks them helped. Besides the HTTP timings, it measures what
students feel: how long after the TA presses "Call next" each open page shows the line
moving ("WS / line moved after call next").

    loadtest/run.sh            # seeds the people, runs this, writes loadtest/results/

PEOPLE (default loadtest/people.json) is the output of seed.py. CALL_EVERY is the
seconds between the TA's calls (default 3).
"""

import json
import os
import random
import time
from itertools import count

import gevent
import websocket
from locust import HttpUser, between, constant, events, task

with open(os.environ.get("PEOPLE", "loadtest/people.json")) as file:
    PEOPLE = json.load(file)
COURSE = PEOPLE["course_id"]
SESSION = PEOPLE["session_id"]
CALL_EVERY = float(os.environ.get("CALL_EVERY", "3"))

next_student = count()
# When the TA last pressed Call next, for the pages' update delay.
last_call = {"at": 0.0}


class Page:
    """One open course page's live connection, read in its own greenlet."""

    def __init__(self, user: HttpUser, token: str) -> None:
        self.user = user
        self.state: dict | None = None
        self.seen_call = 0.0
        ws_url = user.host.replace("http", "ws", 1) + f"/api/v1/courses/{COURSE}/live"
        started = time.perf_counter()
        self.ws = websocket.create_connection(
            ws_url, cookie=f"ohq_session={token}", origin=user.host, timeout=30
        )
        self.fire("connect", (time.perf_counter() - started) * 1000)
        self.reader = gevent.spawn(self.read)

    def fire(self, name: str, ms: float, error: Exception | None = None) -> None:
        events.request.fire(
            request_type="WS",
            name=name,
            response_time=ms,
            response_length=0,
            exception=error,
            context={},
        )

    def read(self) -> None:
        while True:
            try:
                message = json.loads(self.ws.recv())
            except Exception as error:  # the connection closed
                self.fire("connection lost", 0, error)
                return
            if message["type"] != "state":
                continue
            self.state = message["state"]
            called_at = last_call["at"]
            if called_at > self.seen_call:
                self.seen_call = called_at
                self.fire("line moved after call next", (time.time() - called_at) * 1000)

    def close(self) -> None:
        self.reader.kill()
        self.ws.close()


class Student(HttpUser):
    wait_time = between(2, 6)

    def on_start(self) -> None:
        token = PEOPLE["students"][next(next_student) % len(PEOPLE["students"])]
        self.client.cookies.set("ohq_session", token)
        self.client.headers["Origin"] = self.host
        self.client.get(f"/api/v1/courses/{COURSE}/state", name="/courses/{id}/state")
        self.page = Page(self, token)

    def on_stop(self) -> None:
        self.page.close()

    def in_line(self) -> bool:
        spot = (self.page.state or {}).get("spot")
        return spot is not None and spot["status"] in ("waiting", "called")

    @task
    def join_when_not_in_line(self) -> None:
        if self.page.state is None or self.in_line():
            return
        with self.client.post(
            f"/api/v1/sessions/{SESSION}/entries",
            json={"topic": random.choice(["Lab 4", "Recursion", "Exam review"]), "place": "zoom"},
            name="/sessions/{id}/entries (join)",
            catch_response=True,
        ) as response:
            # 409: the page's state was a moment old and the student is already in line.
            if response.status_code in (201, 409):
                response.success()


class TA(HttpUser):
    fixed_count = 1
    wait_time = constant(CALL_EVERY)

    def on_start(self) -> None:
        self.client.cookies.set("ohq_session", PEOPLE["ta"])
        self.client.headers["Origin"] = self.host
        self.page = Page(self, PEOPLE["ta"])

    def on_stop(self) -> None:
        self.page.close()

    @task
    def call_next_and_help(self) -> None:
        last_call["at"] = time.time()
        with self.client.post(
            f"/api/v1/sessions/{SESSION}/call-next",
            name="/sessions/{id}/call-next",
            catch_response=True,
        ) as response:
            if response.status_code == 409:  # nobody waiting yet
                response.success()
                return
        if response.status_code == 200:
            self.client.patch(
                f"/api/v1/entries/{response.json()['id']}",
                json={"status": "helped"},
                name="/entries/{id} (helped)",
            )
