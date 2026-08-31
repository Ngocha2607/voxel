import pytest
from fastapi.testclient import TestClient

from src.config import get_settings
from src.health import health_router
from src.main import app


@pytest.fixture(scope="session")
def settings() -> get_settings:
    return get_settings()

@pytest.fixture(scope="session")
def health_url() -> str:
    return f"{get_settings().api_prefix}{health_router.prefix}"

@pytest.fixture
def client() -> TestClient:
    with TestClient(app) as c:
        yield c

