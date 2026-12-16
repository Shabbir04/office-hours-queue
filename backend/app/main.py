from fastapi import FastAPI

from app.api.health import router as health_router

API_PREFIX = "/api/v1"


def create_app() -> FastAPI:
    """Build the FastAPI app. Tests call this to get a fresh app."""
    app = FastAPI(title="Office Hours Queue API", version="0.1.0")
    app.include_router(health_router, prefix=API_PREFIX)
    return app


app = create_app()
