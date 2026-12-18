"""Prometheus metrics, served on their own port (METRICS_PORT) and never through nginx.

What they answer:
  - Is the API up, how busy is it, how many answers are errors, how slow is it?
      ohq_http_requests_total, ohq_http_request_duration_seconds
  - How long is the line right now, and how long do students wait?
      ohq_queue_waiting, ohq_queue_oldest_wait_seconds, ohq_open_sessions,
      ohq_queue_wait_seconds
  - Are live updates working? ohq_live_connections, ohq_live_listener_up
  - Can people sign in? ohq_signin_emails_total{result="sent"|"failed"}
  - Can the API reach its database? ohq_database_up
"""

import logging
import socketserver
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, make_wsgi_app
from prometheus_client.core import GaugeMetricFamily, Metric
from prometheus_client.registry import Collector
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.models import Course, EntryStatus, OfficeHoursSession, QueueEntry

log = logging.getLogger(__name__)

# Seconds. 0.3 is the "too slow" line in the alerts, so it needs a bucket of its own.
LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 1, 2.5, 5, 10)
# Minutes, in seconds: office-hours waits run from a minute to about two hours.
WAIT_BUCKETS = tuple(minutes * 60 for minutes in (1, 2, 5, 10, 15, 20, 30, 45, 60, 90, 120))


class QueueCollector(Collector):
    """Reads the open queues from the database each time Prometheus asks."""

    def __init__(self, open_db: Callable[[], Session]) -> None:
        self.open_db = open_db

    def collect(self) -> Iterator[Metric]:
        database_up = GaugeMetricFamily(
            "ohq_database_up", "1 if the API could read the database for these metrics."
        )
        waiting = GaugeMetricFamily(
            "ohq_queue_waiting",
            "Students waiting to be called, for each course with office hours open.",
            labels=["course_id", "course"],
        )
        oldest = GaugeMetricFamily(
            "ohq_queue_oldest_wait_seconds",
            "How long the first student in line has waited, for each open course.",
            labels=["course_id", "course"],
        )
        open_sessions = GaugeMetricFamily("ohq_open_sessions", "Office hours open right now.")
        try:
            rows = self._read_open_queues()
        except Exception:
            log.exception("Couldn't read the queues for metrics")
            database_up.add_metric([], 0)
            yield database_up
            return

        database_up.add_metric([], 1)
        open_sessions.add_metric([], len(rows))
        for course_id, code, count, oldest_seconds in rows:
            waiting.add_metric([str(course_id), code], count)
            oldest.add_metric([str(course_id), code], oldest_seconds or 0)
        yield from (database_up, open_sessions, waiting, oldest)

    def _read_open_queues(self) -> list[tuple[int, str, int, float | None]]:
        is_waiting = QueueEntry.status == EntryStatus.WAITING
        query = (
            select(
                Course.id,
                Course.code,
                func.count(QueueEntry.id).filter(is_waiting),
                func.extract(
                    "epoch", func.now() - func.min(QueueEntry.joined_at).filter(is_waiting)
                ),
            )
            .select_from(OfficeHoursSession)
            .join(Course, Course.id == OfficeHoursSession.course_id)
            .outerjoin(QueueEntry, QueueEntry.session_id == OfficeHoursSession.id)
            .where(OfficeHoursSession.closed_at.is_(None))
            .group_by(Course.id, Course.code)
            .order_by(Course.id)
        )
        with self.open_db() as db:
            return [(id_, code, count, oldest) for id_, code, count, oldest in db.execute(query)]


class Metrics:
    """One app's metrics, in their own registry, so each test's app starts from zero."""

    def __init__(
        self,
        open_db: Callable[[], Session],
        live_connections: Callable[[], int],
        listener_up: Callable[[], bool],
    ) -> None:
        self.registry = CollectorRegistry()
        self.requests = Counter(
            "ohq_http_requests",
            "HTTP requests answered, by route and status code.",
            ["method", "route", "status"],
            registry=self.registry,
        )
        self.duration = Histogram(
            "ohq_http_request_duration_seconds",
            "Time to answer an HTTP request, by route.",
            ["method", "route"],
            buckets=LATENCY_BUCKETS,
            registry=self.registry,
        )
        self.queue_wait = Histogram(
            "ohq_queue_wait_seconds",
            "How long each student waited in line before a TA called them.",
            buckets=WAIT_BUCKETS,
            registry=self.registry,
        )
        self.sign_in_emails = Counter(
            "ohq_signin_emails",
            "Sign-in emails, by whether the mail server accepted them.",
            ["result"],
            registry=self.registry,
        )
        for result in ("sent", "failed"):
            # Start both at 0, so an alert on "failed" works before the first failure.
            self.sign_in_emails.labels(result=result)

        Gauge(
            "ohq_live_connections",
            "Pages connected for live queue updates.",
            registry=self.registry,
        ).set_function(live_connections)
        Gauge(
            "ohq_live_listener_up",
            "1 while the API is listening to PostgreSQL for queue changes.",
            registry=self.registry,
        ).set_function(lambda: 1 if listener_up() else 0)
        self.registry.register(QueueCollector(open_db))


class HttpMetrics:
    """ASGI middleware: counts and times each HTTP request by its route.

    The route is the path pattern, such as /api/v1/courses/{course_id}, so metrics
    don't grow a new series for every id. Paths no route matched count as "unmatched".
    WebSockets aren't requests that finish, so they're counted by ohq_live_connections.
    """

    def __init__(self, app: ASGIApp, metrics: Metrics, prefix: str = "") -> None:
        self.app = app
        self.metrics = metrics
        # Routes of an included router may carry their path without the router's
        # prefix (/health for /api/v1/health), so the label adds it back.
        self.prefix = prefix

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        status = 500
        started = time.perf_counter()

        async def send_and_note_status(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_and_note_status)
        finally:
            method = scope["method"]
            path = self.route_of(scope)
            self.metrics.requests.labels(method=method, route=path, status=str(status)).inc()
            self.metrics.duration.labels(method=method, route=path).observe(
                time.perf_counter() - started
            )

    def route_of(self, scope: Scope) -> str:
        route: Any = scope.get("route")
        path = getattr(route, "path", None)
        if path is None:
            return "unmatched"
        if scope["path"].startswith(self.prefix) and not path.startswith(self.prefix):
            return self.prefix + path
        return path


# ---------- The metrics server ----------


class _QuietHandler(WSGIRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        """Scrapes every 30 seconds would flood the log."""


class _MetricsServer(socketserver.ThreadingMixIn, WSGIServer):
    daemon_threads = True

    def server_bind(self) -> None:
        # http.server looks up this host's name here (socket.getfqdn), which can hang
        # for 30 seconds where reverse DNS is slow. The name is only used in WSGI's
        # SERVER_NAME, so use the address itself.
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name, self.server_port = str(host), int(port)
        self.setup_environ()


def serve_in_background(registry: CollectorRegistry, address: str, port: int) -> WSGIServer:
    """Serve /metrics from a background thread. Call shutdown() and server_close() to stop."""
    server = make_server(
        address, port, make_wsgi_app(registry), _MetricsServer, handler_class=_QuietHandler
    )
    threading.Thread(target=server.serve_forever, name="metrics", daemon=True).start()
    return server
