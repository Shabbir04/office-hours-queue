"""Live queue updates: how a change reaches every open page.

1. An endpoint that changes a course's queue calls `queue_changed(db, course_id)` before it
   commits. That queues a PostgreSQL NOTIFY with the course id, and PostgreSQL sends it
   only if the transaction commits, so a change that fails never wakes anyone.
2. Each API process keeps one connection that LISTENs for those (`Listener`) and wakes
   the WebSocket connections watching that course (`Hub`).
3. Each woken connection reads the course again, as that person may see it, and sends
   all of it (see app/api/live.py).

Sending the whole state, never a diff, means a page that reconnects after a dropped
connection gets the full picture in its first message. Because the signal goes through
PostgreSQL, it reaches every API process, on one server or several.
"""

import asyncio
import logging
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager

import anyio
import psycopg
from sqlalchemy import func, make_url, select
from sqlalchemy.orm import Session

log = logging.getLogger("app.live")

CHANNEL = "queue_changes"


def queue_changed(db: Session, course_id: int) -> None:
    """Wake every page watching this course once the current transaction commits."""
    db.execute(select(func.pg_notify(CHANNEL, str(course_id))))


class Watcher:
    """One open WebSocket's wake-up flag."""

    def __init__(self) -> None:
        self._changed = asyncio.Event()

    def wake(self) -> None:
        self._changed.set()

    async def wait(self, timeout: float) -> bool:
        """Wait for a change. False if `timeout` seconds pass first.

        Changes that arrive while the page is being sent its state leave the flag set,
        so the next wait returns at once and nothing is missed.
        """
        with anyio.move_on_after(timeout):
            await self._changed.wait()
            self._changed.clear()
            return True
        return False


class Hub:
    """The WebSocket connections in this process, by course. Used only on the event loop."""

    def __init__(self) -> None:
        self._watchers: defaultdict[int, set[Watcher]] = defaultdict(set)

    @contextmanager
    def watch(self, course_id: int) -> Iterator[Watcher]:
        watcher = Watcher()
        self._watchers[course_id].add(watcher)
        try:
            yield watcher
        finally:
            self._watchers[course_id].discard(watcher)
            if not self._watchers[course_id]:
                del self._watchers[course_id]

    def wake(self, course_id: int) -> None:
        for watcher in self._watchers.get(course_id, ()):
            watcher.wake()

    def wake_all(self) -> None:
        for watchers in self._watchers.values():
            for watcher in watchers:
                watcher.wake()

    @property
    def connections(self) -> int:
        return sum(len(watchers) for watchers in self._watchers.values())


class Listener:
    """Listens for queue changes on its own PostgreSQL connection and wakes the hub.

    If the connection drops, it reconnects, waiting 1, 2, 4… up to 30 seconds between
    tries. After reconnecting it wakes every page, since changes may have been missed.
    """

    def __init__(self, database_url: str, hub: Hub, retry_seconds: float = 1) -> None:
        # SQLAlchemy's URL names the driver ("postgresql+psycopg"); psycopg wants plain postgresql.
        url = make_url(database_url).set(drivername="postgresql")
        self._conninfo = url.render_as_string(hide_password=False)
        self._hub = hub
        self._retry_seconds = retry_seconds
        self.listening = asyncio.Event()

    async def run(self) -> None:
        delay = self._retry_seconds
        while True:
            try:
                async with await psycopg.AsyncConnection.connect(
                    self._conninfo, autocommit=True
                ) as connection:
                    await connection.execute(f"LISTEN {CHANNEL}")
                    self.listening.set()
                    log.info("Listening for queue changes.")
                    self._hub.wake_all()
                    delay = self._retry_seconds
                    async for notice in connection.notifies():
                        self._wake(notice.payload)
            except psycopg.Error as error:
                log.warning("Not listening for queue changes (%s). Retrying in %g s.", error, delay)
            self.listening.clear()
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)

    def _wake(self, payload: str) -> None:
        try:
            course_id = int(payload)
        except ValueError:
            log.warning("Ignored a queue change for course %r.", payload)
            return
        self._hub.wake(course_id)
