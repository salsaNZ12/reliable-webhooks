import pytest


@pytest.fixture(autouse=True)
def allow_local_receivers(monkeypatch):
    """Test receivers run on 127.0.0.1, which the worker blocks by default."""
    monkeypatch.setenv("ALLOW_PRIVATE_DESTINATIONS", "1")
