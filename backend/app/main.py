from fastapi import FastAPI

from app.api.courses import router as courses_router
from app.api.entries import router as entries_router
from app.api.health import router as health_router
from app.api.sessions import router as sessions_router

API_PREFIX = "/api/v1"


def create_app() -> FastAPI:
    """Build the FastAPI app. Tests call this to get a fresh app."""
    app = FastAPI(title="Office Hours Queue API", version="0.1.0")
    app.include_router(health_router, prefix=API_PREFIX)
    app.include_router(courses_router, prefix=API_PREFIX)
    app.include_router(sessions_router, prefix=API_PREFIX)
    app.include_router(entries_router, prefix=API_PREFIX)
    return app


app = create_app()
