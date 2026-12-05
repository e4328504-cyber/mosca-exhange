import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ["DATABASE_PATH"] = str(Path(os.getenv("PYTEST_TMP_DIR", "/tmp")) / "mosca-test.sqlite3")
os.environ.pop("BOT_TOKEN", None)

from app import app  # noqa: E402


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_health_endpoint(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert response.json()["bot_configured"] is False


def test_rates_endpoint_returns_initialized_values(client):
    response = client.get("/api/rates")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"buy", "sell", "updated_at"}
    assert isinstance(body["buy"], str) and body["buy"]
    assert isinstance(body["sell"], str) and body["sell"]
    assert isinstance(body["updated_at"], int)


def test_mini_app_and_api_script_are_served(client):
    page = client.get("/")
    script = client.get("/api.js")
    assert page.status_code == 200
    assert 'id="page-exchange"' in page.text
    assert script.status_code == 200
    assert "createApplication" in script.text



def test_primary_telegram_admin_id_is_always_authorized():
    from app import ADMIN_IDS

    assert 9077590771 in ADMIN_IDS
