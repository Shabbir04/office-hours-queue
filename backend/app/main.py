from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from app.api.auth import router as auth_router
from app.api.courses import router as courses_router
from app.api.entries import router as entries_router
from app.api.health import router as health_router
from app.api.sessions import router as sessions_router
from app.config import Settings, get_settings
from app.mail import Mailer, mailer_for

API_PREFIX = "/api/v1"
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def create_app(settings: Settings | None = None, mailer: Mailer | None = None) -> FastAPI:
    """Build the FastAPI app. Tests call this to get a fresh app with their own settings."""
    settings = settings or get_settings()
    app = FastAPI(title="Office Hours Queue API", version="0.1.0")
    app.state.settings = settings
    app.state.mailer = mailer or mailer_for(settings)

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

    for router in (health_router, auth_router, courses_router, sessions_router, entries_router):
        app.include_router(router, prefix=API_PREFIX)
    return app


app = create_app()
