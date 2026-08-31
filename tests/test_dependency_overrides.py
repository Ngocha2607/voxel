import pytest
from fastapi.testclient import TestClient

from src.config import get_settings
from src.main import app


def fake_settings():
    return get_settings().model_copy(update={"app_name": "TestVoxel", "version": "0.1.0"})

@pytest.fixture
def override_settings():
    app.dependency_overrides[get_settings] = fake_settings
    yield
    app.dependency_overrides.clear()

@pytest.mark.usefixtures("override_settings")
def test_dependency_overrides(client: TestClient, health_url: str) -> None:
    assert client.get(health_url).json()["app_name"] == "TestVoxel"

def test_without_overrides(client: TestClient, health_url: str) -> None:
    assert client.get(health_url).json()["app_name"] == get_settings().app_name