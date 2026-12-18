import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.auth import router as auth_router
from app.api.courses import router as courses_router
from app.api.entries import router as entries_router
from app.api.health import router as health_router
from app.api.live import router as live_router
from app.api.sessions import router as sessions_router
from app.api.stats import router as stats_router
from app.config import Settings, get_settings
from app.db import get_engine
from app.live import Hub, Listener
from app.mail import Mailer, mailer_for
from app.metrics import HttpMetrics, Metrics, serve_in_background

API_PREFIX = "/api/v1"
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

log = logging.getLogger("app")


def log_to_stderr() -> None:
    """Print the app's own log lines (INFO and up) next to uvicorn's, once."""
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)-9s %(name)s: %(message)s"))
        log.addHandler(handler)
        log.setLevel(logging.INFO)


log_to_stderr()


@contextlib.asynccontextmanager
async def listen_for_queue_changes(app: FastAPI) -> AsyncIterator[None]:
    """While the API runs, listen for queue changes so live pages update."""
    settings: Settings = app.state.settings
    if not settings.database_url:
        yield
        return
    listener = Listener(settings.database_url, app.state.hub)
    app.state.listener = listener
    task = asyncio.create_task(listener.run())
    try:
        # Start answering requests once listening, so no change made right after a
        # deploy goes unseen. If the database is down, start anyway and keep retrying.
        await asyncio.wait_for(listener.listening.wait(), timeout=10)
    except TimeoutError:
        log.warning("Started before listening for queue changes; still trying.")
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


@contextlib.asynccontextmanager
async def serve_metrics(app: FastAPI) -> AsyncIterator[None]:
    """Serve Prometheus metrics on their own port while the API runs."""
    port = app.state.settings.metrics_port
    if not port:
        yield
        return
    settings = app.state.settings
    server = serve_in_background(app.state.metrics.registry, settings.metrics_address, port)
    log.info("Serving metrics on port %d.", port)
    try:
        yield
    finally:
        server.shutdown()
        server.server_close()


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    async with serve_metrics(app), listen_for_queue_changes(app):
        yield


def create_app(settings: Settings | None = None, mailer: Mailer | None = None) -> FastAPI:
    """Build the FastAPI app. Tests call this to get a fresh app with their own settings."""
    settings = settings or get_settings()
    app = FastAPI(title="Office Hours Queue API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.mailer = mailer or mailer_for(settings)
    app.state.hub = Hub()
    # Live connections open a short database session for each update (tests swap this).
    app.state.open_db = lambda: Session(get_engine())
    app.state.listener = None
    app.state.live_refresh_limiter = None  # made on the event loop, at the first page
    app.state.metrics = Metrics(
        open_db=lambda: app.state.open_db(),
        live_connections=lambda: app.state.hub.connections,
        listener_up=lambda: (
            app.state.listener is not None and app.state.listener.listening.is_set()
        ),
    )

    @app.middleware("http")
    async def refuse_cross_site_changes(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Refuse changes sent from other websites (cross-site request forgery).

        Browsers send an Origin header with every POST, PATCH and DELETE. The session
        cookie is also SameSite=Lax; this check is a second lock on the same door.
        """
        origin = request.headers.get("origin")
        if request.method in UNSAFE_METHODS and origin and origin != settings.app_origin:
            return JSONResponse({"detail": "Cross-site request refused."}, status_code=403)
        return await call_next(request)

    # Added last, so it runs first and also counts what the check above refuses.
    app.add_middleware(HttpMetrics, metrics=app.state.metrics, prefix=API_PREFIX)

    routers = (
        health_router,
        auth_router,
        courses_router,
        sessions_router,
        entries_router,
        stats_router,
    )
    for router in (*routers, live_router):
        app.include_router(router, prefix=API_PREFIX)
    return app


app = create_app()
