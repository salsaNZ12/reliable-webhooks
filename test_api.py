import pytest
from fastapi.testclient import TestClient

from api import app
from test_claims import DSN, db

GOOD = {"endpoint_url": "http://93.184.216.34/hook", "payload": {"order": 1}}


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DSN)
    return TestClient(app)


def post(client, body, key="order-1"):
    return client.post("/deliveries", json=body, headers={"Idempotency-Key": key})


def test_new_delivery_can_be_read_back(client):
    created = post(client, GOOD)
    assert created.status_code == 201
    shown = client.get(f"/deliveries/{created.json()['id']}").json()
    assert (shown["status"], shown["attempts"]) == ("pending", 0)


def test_repeating_a_request_does_not_duplicate_it(client, db):
    first = post(client, GOOD)
    second = post(client, GOOD)
    assert second.status_code == 200
    assert second.json() == first.json()
    assert db.execute("SELECT count(*) FROM deliveries").fetchone()[0] == 1


def test_same_key_with_different_body_is_rejected(client):
    post(client, GOOD)
    assert post(client, {**GOOD, "payload": {"order": 2}}).status_code == 409


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/hook",
        "http://10.0.0.5/hook",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/hook",
        "file:///etc/passwd",
    ],
)
def test_unsafe_destination_is_rejected(client, url):
    assert post(client, {**GOOD, "endpoint_url": url}).status_code == 422


def test_unknown_delivery_is_404(client):
    assert client.get("/deliveries/999").status_code == 404
