"""Prometheus metrics: what each one counts, and that they're served on their own port."""

import socket
import urllib.error
import urllib.request
from collections.abc import Callable
from types import SimpleNamespace

from fastapi.testclient import TestClient
from prometheus_client import generate_latest
from prometheus_client.parser import text_string_to_metric_families
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.main import create_app

LIVE = "/api/v1/courses/{}/live"


def scrape(app: object) -> dict[tuple[str, frozenset[tuple[str, str]]], float]:
    """Every sample the app's metrics show now, keyed by name and labels."""
    text = generate_latest(app.state.metrics.registry).decode()  # type: ignore[attr-defined]
    return {
        (sample.name, frozenset(sample.labels.items())): sample.value
        for family in text_string_to_metric_families(text)
        for sample in family.samples
    }


def value(samples: dict, name: str, **labels: str) -> float | None:
    return samples.get((name, frozenset(labels.items())))


# ---------- HTTP requests ----------


def test_requests_are_counted_by_route_pattern_and_status(
    browser: Callable[..., TestClient],
) -> None:
    client = browser()
    client.get("/health")
    client.get("/health")
    client.get("/courses")  # not signed in: 401
    client.get("/courses/123")  # an id in the path
    client.get("/no-such-page")

    samples = scrape(client.app)
    requests = "ohq_http_requests_total"
    assert value(samples, requests, method="GET", route="/api/v1/health", status="200") == 2
    assert value(samples, requests, method="GET", route="/api/v1/courses", status="401") == 1
    # The pattern, not /courses/123: one series however many courses there are.
    assert (
        value(samples, requests, method="GET", route="/api/v1/courses/{course_id}", status="401")
        == 1
    )
    assert value(samples, requests, method="GET", route="unmatched", status="404") == 1
    assert not [labels for name, labels in samples if ("route", "/api/v1/courses/123") in labels]


def test_request_times_are_recorded_with_a_bucket_at_the_alert_line(
    browser: Callable[..., TestClient],
) -> None:
    client = browser()
    client.get("/health")

    samples = scrape(client.app)
    duration = "ohq_http_request_duration_seconds"
    health = {"method": "GET", "route": "/api/v1/health"}
    assert value(samples, f"{duration}_count", **health) == 1
    # The "slower than 300 ms" alert needs a bucket edge at exactly 0.3 s.
    assert value(samples, f"{duration}_bucket", **health, le="0.3") == 1


def test_refused_cross_site_requests_are_counted_too(browser: Callable[..., TestClient]) -> None:
    client = browser()
    client.post("/auth/logout", headers={"Origin": "https://evil.example"})

    samples = scrape(client.app)
    # Refused before routing, so no route is known.
    assert (
        value(samples, "ohq_http_requests_total", method="POST", route="unmatched", status="403")
        == 1
    )


# ---------- Sign-in emails ----------


def test_sign_in_emails_sent_and_failed_are_counted(browser: Callable[..., TestClient]) -> None:
    class BrokenMailer:
        def send(self, to: str, subject: str, body: str) -> None:
            raise OSError("SMTP server unreachable")

    working, broken = browser(), browser(mailer=BrokenMailer())
    # Both start at 0, so an alert on failures works before the first one.
    assert value(scrape(working.app), "ohq_signin_emails_total", result="failed") == 0

    working.post("/auth/magic-link", json={"email": "ana@luc.edu"})
    broken.post("/auth/magic-link", json={"email": "ben@luc.edu"})

    assert value(scrape(working.app), "ohq_signin_emails_total", result="sent") == 1
    assert value(scrape(working.app), "ohq_signin_emails_total", result="failed") == 0
    assert value(scrape(broken.app), "ohq_signin_emails_total", result="sent") == 0
    assert value(scrape(broken.app), "ohq_signin_emails_total", result="failed") == 1


# ---------- The queue ----------


def test_queue_length_and_oldest_wait_per_open_course(
    live_app: TestClient, people: SimpleNamespace
) -> None:
    samples = scrape(live_app.app)
    course = {"course_id": str(people.course_id), "course": "COMP 330"}
    assert value(samples, "ohq_open_sessions") == 1
    assert value(samples, "ohq_queue_waiting", **course) == 0
    assert value(samples, "ohq_queue_oldest_wait_seconds", **course) == 0

    for student in (people.student, people.other_student):
        live_app.post(
            f"/sessions/{people.session_id}/entries",
            json={"topic": "Lab 4", "place": "zoom"},
            headers=student,
        )
    samples = scrape(live_app.app)
    assert value(samples, "ohq_queue_waiting", **course) == 2
    assert 0 <= value(samples, "ohq_queue_oldest_wait_seconds", **course) < 60

    live_app.post(f"/sessions/{people.session_id}/call-next", headers=people.ta)
    assert value(scrape(live_app.app), "ohq_queue_waiting", **course) == 1

    live_app.post(f"/sessions/{people.session_id}/close", headers=people.ta)
    samples = scrape(live_app.app)
    assert value(samples, "ohq_open_sessions") == 0
    assert value(samples, "ohq_queue_waiting", **course) is None


def test_each_call_records_how_long_the_student_waited(
    live_app: TestClient, people: SimpleNamespace
) -> None:
    live_app.post(
        f"/sessions/{people.session_id}/entries",
        json={"topic": "Lab 4", "place": "zoom"},
        headers=people.student,
    )
    assert value(scrape(live_app.app), "ohq_queue_wait_seconds_count") == 0

    live_app.post(f"/sessions/{people.session_id}/call-next", headers=people.ta)
    # No one left: a refused Call next records nothing.
    live_app.post(f"/sessions/{people.session_id}/call-next", headers=people.ta)

    samples = scrape(live_app.app)
    assert value(samples, "ohq_queue_wait_seconds_count") == 1
    assert 0 <= value(samples, "ohq_queue_wait_seconds_sum") < 60


def test_database_trouble_shows_as_database_down(
    live_app: TestClient, committed: sessionmaker[Session]
) -> None:
    assert value(scrape(live_app.app), "ohq_database_up") == 1

    def broken_db() -> Session:
        raise ConnectionError("database unreachable")

    live_app.app.state.open_db = broken_db  # type: ignore[attr-defined]
    samples = scrape(live_app.app)
    assert value(samples, "ohq_database_up") == 0
    assert value(samples, "ohq_open_sessions") is None


# ---------- Live updates ----------


def test_live_connections_and_the_listener_are_reported(
    live_app: TestClient, people: SimpleNamespace
) -> None:
    samples = scrape(live_app.app)
    assert value(samples, "ohq_live_listener_up") == 1
    assert value(samples, "ohq_live_connections") == 0

    with (
        live_app.websocket_connect(LIVE.format(people.course_id), headers=people.ta) as ta,
        live_app.websocket_connect(LIVE.format(people.course_id), headers=people.student) as me,
    ):
        ta.receive_json()
        me.receive_json()
        assert value(scrape(live_app.app), "ohq_live_connections") == 2

    assert value(scrape(live_app.app), "ohq_live_connections") == 0


def test_listener_is_down_before_the_app_starts(browser: Callable[..., TestClient]) -> None:
    assert value(scrape(browser().app), "ohq_live_listener_up") == 0


# ---------- Where they're served ----------


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_metrics_are_served_on_their_own_port_not_by_the_api() -> None:
    port = free_port()
    settings = Settings(app_url="http://testserver", metrics_port=port, metrics_address="127.0.0.1")
    app = create_app(settings)

    with TestClient(app) as client:
        client.get("/api/v1/health")
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics", timeout=5) as response:
            text = response.read().decode()
        # nginx sends /api/... to the API; the API itself has no /metrics.
        assert client.get("/metrics").status_code == 404
        assert client.get("/api/v1/metrics").status_code == 404

    assert 'ohq_http_requests_total{method="GET",route="/api/v1/health",status="200"} 1.0' in text
    # Stopping the app stops the metrics server.
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics", timeout=2)
    except (urllib.error.URLError, ConnectionError):
        pass
    else:
        raise AssertionError("The metrics server is still running after the app stopped.")
