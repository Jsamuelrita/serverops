import pytest
from fastapi.testclient import TestClient

from main import app

TOKEN = "test-token"
HEADERS = {"X-API-Key": TOKEN}

VALID = {
    "server_name": "serverops-lab",
    "cpu_percent": 12.5,
    "memory_percent": 40.0,
    "disk_percent": 25.3,
    "uptime_seconds": 3600,
    "cpu_count": 2,
}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SERVEROPS_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("SERVEROPS_TOKEN", TOKEN)
    with TestClient(app, headers=HEADERS) as test_client:
        yield test_client


@pytest.fixture
def anon_client(tmp_path, monkeypatch):
    monkeypatch.setenv("SERVEROPS_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("SERVEROPS_TOKEN", TOKEN)
    with TestClient(app) as test_client:
        yield test_client


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_valid_reading_is_accepted(client):
    response = client.post("/readings", json=VALID)
    assert response.status_code == 201
    assert response.json()["reading"]["server_name"] == "serverops-lab"


def test_cpu_over_100_is_rejected(client):
    bad = {**VALID, "cpu_percent": 150}
    response = client.post("/readings", json=bad)
    assert response.status_code == 422


def test_missing_field_is_rejected(client):
    bad = {k: v for k, v in VALID.items() if k != "disk_percent"}
    response = client.post("/readings", json=bad)
    assert response.status_code == 422


def test_latest_returns_most_recent_reading(client):
    client.post("/readings", json=VALID)
    client.post("/readings", json={**VALID, "cpu_percent": 77.0})
    response = client.get("/servers/serverops-lab/latest")
    assert response.status_code == 200
    assert response.json()["cpu_percent"] == 77.0


def test_latest_for_unknown_server_is_404(client):
    response = client.get("/servers/does-not-exist/latest")
    assert response.status_code == 404


def test_reading_survives_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("SERVEROPS_DB", str(tmp_path / "restart.db"))
    monkeypatch.setenv("SERVEROPS_TOKEN", TOKEN)
    with TestClient(app, headers=HEADERS) as first:
        first.post("/readings", json=VALID)
    with TestClient(app, headers=HEADERS) as second:
        response = second.get("/servers/serverops-lab/latest")
        assert response.status_code == 200


def test_missing_token_is_rejected_and_nothing_is_saved(anon_client):
    response = anon_client.post("/readings", json=VALID)
    assert response.status_code == 401
    assert anon_client.get("/servers/serverops-lab/latest").status_code == 404


def test_wrong_token_is_rejected(client):
    response = client.post(
        "/readings", json=VALID, headers={"X-API-Key": "wrong-token"}
    )
    assert response.status_code == 401


def test_server_without_configured_token_rejects_everything(client, monkeypatch):
    monkeypatch.delenv("SERVEROPS_TOKEN")
    response = client.post("/readings", json=VALID)
    assert response.status_code == 401




def test_servers_lists_latest_reading_per_server(client):
    client.post("/readings", json=VALID)
    client.post("/readings", json={**VALID, "cpu_percent": 77.0})
    client.post("/readings", json={**VALID, "server_name": "other"})
    response = client.get("/servers")
    assert response.status_code == 200
    data = response.json()
    assert [s["server_name"] for s in data] == ["other", "serverops-lab"]
    lab = next(s for s in data if s["server_name"] == "serverops-lab")
    assert lab["cpu_percent"] == 77.0


def test_servers_is_empty_before_any_reading(client):
    assert client.get("/servers").json() == []


def test_dashboard_page_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]



def test_history_returns_readings_oldest_first(client):
    client.post("/readings", json={**VALID, "cpu_percent": 10.0})
    client.post("/readings", json={**VALID, "cpu_percent": 20.0})
    response = client.get("/servers/serverops-lab/history?minutes=60")
    assert response.status_code == 200
    assert [r["cpu_percent"] for r in response.json()] == [10.0, 20.0]


def test_history_excludes_readings_outside_the_window(client):
    from datetime import datetime, timedelta, timezone

    from database import save_reading

    old = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    save_reading({**VALID, "cpu_percent": 99.0}, old)
    client.post("/readings", json={**VALID, "cpu_percent": 5.0})
    response = client.get("/servers/serverops-lab/history?minutes=60")
    assert [r["cpu_percent"] for r in response.json()] == [5.0]


def test_history_for_unknown_server_is_empty(client):
    assert client.get("/servers/nothing/history").json() == []


def test_history_rejects_invalid_window(client):
    assert client.get("/servers/serverops-lab/history?minutes=0").status_code == 422
    assert client.get("/servers/serverops-lab/history?minutes=99999").status_code == 422



def test_recent_reading_is_online(client):
    client.post("/readings", json=VALID)
    server = client.get("/servers").json()[0]
    assert server["status"] == "online"


def test_old_reading_is_offline(client):
    from datetime import datetime, timedelta, timezone

    from database import save_reading

    old = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    save_reading(VALID, old)
    server = client.get("/servers").json()[0]
    assert server["status"] == "offline"
    assert server["age_seconds"] >= 300


def test_offline_threshold_is_configurable(client, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from database import save_reading

    old = (datetime.now(timezone.utc) - timedelta(seconds=60)).isoformat()
    save_reading(VALID, old)
    assert client.get("/servers").json()[0]["status"] == "offline"
    monkeypatch.setenv("SERVEROPS_OFFLINE_SECONDS", "120")
    assert client.get("/servers").json()[0]["status"] == "online"


def test_latest_endpoint_includes_status(client):
    client.post("/readings", json=VALID)
    body = client.get("/servers/serverops-lab/latest").json()
    assert body["status"] == "online"