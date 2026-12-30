import socket

import pytest

from test_worker import receiver
from worker import send


@pytest.fixture(autouse=True)
def check_is_on(monkeypatch):
    monkeypatch.delenv("ALLOW_PRIVATE_DESTINATIONS", raising=False)


@pytest.mark.parametrize("url", ["http://127.0.0.1:{}/hook", "http://localhost:{}/hook",
                                 "https://127.0.0.1:{}/hook"])
def test_private_address_is_not_contacted(receiver, url):
    assert send(url.format(receiver.server_port), "order-1", {}) is False
    assert receiver.keys == []


def test_connects_to_the_address_that_was_checked(monkeypatch):
    lookups, connections = [], []

    def rebinding_dns(host, port, *args, **kwargs):
        lookups.append(host)
        ip = "93.184.216.34" if len(lookups) == 1 else "127.0.0.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

    def record(address, *args, **kwargs):
        connections.append(address)
        raise OSError("stop before using the network")

    monkeypatch.setattr(socket, "getaddrinfo", rebinding_dns)
    monkeypatch.setattr(socket, "create_connection", record)
    assert send("http://rebind.test/hook", "order-1", {}) is False
    assert lookups == ["rebind.test"]
    assert connections == [("93.184.216.34", 80)]
