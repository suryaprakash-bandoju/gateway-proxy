import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.rate_limiter import is_allowed, request_log

client = TestClient(app)

@pytest.fixture(autouse=True)
def reset_rate_limiter():
    request_log.clear()


def test_health_check():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_rate_limiter_blocks_after_five_requests():
    for _ in range(5):
        assert is_allowed("10.0.0.1") is True

    assert is_allowed("10.0.0.1") is False

def test_rate_limiter_tracks_ips_separately():
    for _ in range(5):
        is_allowed("10.0.0.1")

    assert is_allowed("10.0.0.1") is False
    assert is_allowed("10.0.0.2") is True

def test_proxy_frowards_response(monkeypatch):
    async def fake_get(self, url, *args, **kwargs):
        return httpx.Response(status_code=200, json={"id":1, "title": "test post"})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    response = client.get("/proxy/posts/1")
    assert response.status_code == 200
    assert response.json() == {"id": 1, "title": "test post"}

def test_proxy_returns_429_after_fice_requests(monkeypatch):
    async def fake_get(self, url, *args, **kwargs):
        return httpx.Response(status_code=200, json={"ok": True})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    for _ in range(5):
        response = client.get("/proxy/posts/1")
        assert response.status_code == 200

    blocked = client.get("/proxy/posts/1")
    assert blocked.status_code == 429

    health = client.get("/health")
    assert health.status_code == 200

def test_proxy_returns_504_on_timeout(monkeypatch):
    async def fake_timeout(self, url, *args, **kwargs):
        raise httpx.TimeoutException("Time out")

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_timeout)

    response = client.get("proxy/posts/1")
    assert response.status_code == 504