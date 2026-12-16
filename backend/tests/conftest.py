import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def client() -> TestClient:
    """A test client for a fresh app, so tests don't share state."""
    return TestClient(create_app())
