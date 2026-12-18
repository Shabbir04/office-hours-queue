from fastapi import APIRouter, Request
from pydantic import BaseModel

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str
    # The git commit the server runs, so a deploy can check the new version is live.
    version: str


@router.get("/health")
def health(request: Request) -> HealthResponse:
    """Tell load balancers and uptime checks that the API is up, and which version it is."""
    return HealthResponse(status="ok", version=request.app.state.settings.app_version)
