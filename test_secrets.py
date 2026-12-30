from signing import verify
from test_api import client
from test_claims import db
from test_signing import add_job, recorder
from urlcheck import origin_of
from worker import run_once

A = "http://93.184.216.34/hook"
B = "http://93.184.216.35/hook"


def register(client, url, **extra):
    return client.post("/destinations", json={"endpoint_url": url, **extra})


def test_each_destination_gets_its_own_secret(client):
    first, second = register(client, A), register(client, B)
    assert first.status_code == second.status_code == 201
    assert first.json()["secret"] != second.json()["secret"]


def test_secret_is_replaced_only_when_asked(client, db):
    old = register(client, A).json()["secret"]
    assert register(client, A + "/other-path").status_code == 409
    new = register(client, A, rotate=True).json()["secret"]
    assert new != old
    assert db.execute("SELECT secret FROM destinations").fetchall() == [(new,)]


def test_registering_needs_an_api_key_and_a_public_url(client):
    assert register(client, "http://127.0.0.1/hook").status_code == 422
    client.headers.pop("X-API-Key")
    assert register(client, A).status_code == 401


def test_worker_signs_with_the_destination_secret(db, recorder, monkeypatch):
    monkeypatch.setenv("WEBHOOK_SECRET", "shared-secret")
    url = f"http://127.0.0.1:{recorder.server_port}/hook"
    db.execute("INSERT INTO destinations (origin, secret) VALUES (%s, 'own-secret')",
               (origin_of(url),))
    add_job(db, recorder, "order-1")
    run_once(db)
    headers, body = recorder.requests[0]
    signed = headers["Webhook-Timestamp"], body, headers["Webhook-Signature"]
    assert verify("own-secret", *signed)
    assert not verify("shared-secret", *signed)


def test_one_server_has_one_origin():
    assert origin_of("HTTPS://Example.com./a") == origin_of("https://example.com:443/b")
    assert origin_of("http://example.com/") != origin_of("https://example.com/")
