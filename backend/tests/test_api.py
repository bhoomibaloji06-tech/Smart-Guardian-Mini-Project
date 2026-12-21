import os
import tempfile
import time

_tmp = tempfile.mkdtemp()
os.environ["USE_MOCK_ESP32"] = "true"
os.environ["POLL_INTERVAL"] = "0.05"
os.environ["DATABASE_URL"] = os.path.join(_tmp, "test.db")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        time.sleep(0.4)
        yield c


def test_root(client):
    assert client.get("/").json()["status"] == "online"


def test_status(client):
    r = client.get("/api/status")
    assert r.status_code == 200
    assert "temp" in r.json()


def test_sessions_and_faults_lists(client):
    assert client.get("/api/sessions").json()["count"] >= 1
    assert "faults" in client.get("/api/faults").json()


def test_scenario_creates_fault_and_resolves(client):
    client.post("/api/mock/scenario", json={"scenario": "DOOR_OPEN"})
    time.sleep(0.4)
    faults = client.get("/api/faults").json()["faults"]
    assert any(f["fault_type"] == "DOOR_OPEN" for f in faults)

    client.post("/api/mock/scenario", json={"scenario": "NORMAL"})
    time.sleep(0.4)
    faults = client.get("/api/faults").json()["faults"]
    door = [f for f in faults if f["fault_type"] == "DOOR_OPEN"]
    assert len(door) == 1 and door[0]["resolved"] == 1


def test_invalid_scenario(client):
    r = client.post("/api/mock/scenario", json={"scenario": "BAD"})
    assert r.status_code == 400


def test_estop(client):
    r = client.post("/api/estop", json={"active": True})
    assert r.json()["success"] is True
    time.sleep(0.3)
    assert client.get("/api/status").json()["eStop"] is True
    client.post("/api/estop", json={"active": False})


def test_websocket(client):
    with client.websocket_connect("/ws/telemetry") as ws:
        msg = ws.receive_json()
        assert "telemetry" in msg
