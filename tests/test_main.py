import time

import httpx
import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.circuit_breaker import CircuitBreaker

client = TestClient(main_module.app)


@pytest.fixture(autouse=True)
def reset_state(monkeypatch):
    main_module.circuit_breaker.failure_count = 0
    main_module.circuit_breaker.state = "CLOSED"
    main_module.circuit_breaker.last_failure_time = 0.0

    fake_cache: dict[str, dict] = {}
    fake_counts: dict[str, int] = {}
    fake_logs: list[dict] = []

    async def fake_get_api_key(api_key: str):
        keys = {
            "demo-key-123": {
                "id": 1,
                "api_key": "demo-key-123",
                "client_name": "Demo",
                "rate_limit": 5,
            },
            "pro-key-999": {
                "id": 2,
                "api_key": "pro-key-999",
                "client_name": "Pro",
                "rate_limit": 20,
            },
        }
        return keys.get(api_key)

    async def fake_is_allowed(identifier: str, limit: int = 5) -> bool:
        count = fake_counts.get(identifier, 0)
        if count >= limit:
            return False
        fake_counts[identifier] = count + 1
        return True

    async def fake_get_cache(cache_key: str):
        return fake_cache.get(cache_key)

    async def fake_set_cache(
        cache_key: str,
        body: str,
        status_code: int,
        media_type: str | None,
    ):
        fake_cache[cache_key] = {
            "body": body,
            "status_code": status_code,
            "media_type": media_type,
        }

    async def fake_log_request(
        api_key_id, client_ip, path, status_code, cache_status, latency_ms
    ):
        fake_logs.append(
            {"status_code": status_code, "cache_status": cache_status, "path": path}
        )

    async def fake_ping_db():
        return True

    async def fake_redis_ping():
        return True

    monkeypatch.setattr(main_module, "get_api_key_record", fake_get_api_key)
    monkeypatch.setattr(main_module, "is_allowed", fake_is_allowed)
    monkeypatch.setattr(main_module, "get_cached_response", fake_get_cache)
    monkeypatch.setattr(main_module, "set_cached_response", fake_set_cache)
    monkeypatch.setattr(main_module, "log_request", fake_log_request)
    monkeypatch.setattr(main_module, "ping_db", fake_ping_db)
    monkeypatch.setattr(main_module.redis_client, "ping", fake_redis_ping)


def test_health_check():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "redis": "connected",
        "mysql": "connected",
        "circuit_breaker": "CLOSED",
    }


def test_proxy_rejects_missing_or_invalid_api_key():
    missing = client.get("/proxy/posts/1")
    assert missing.status_code == 401

    invalid = client.get("/proxy/posts/1", headers={"X-API-Key": "wrong-key"})
    assert invalid.status_code == 401


def test_proxy_caches_response_miss_then_hit(monkeypatch):
    upstream_calls = 0

    async def fake_get(self, url, *args, **kwargs):
        nonlocal upstream_calls
        upstream_calls += 1
        return httpx.Response(status_code=200, json={"id": 1, "title": "cached post"})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    first = client.get("/proxy/posts/1", headers={"X-API-Key": "demo-key-123"})
    assert first.status_code == 200
    assert first.headers["x-cache"] == "MISS"

    second = client.get("/proxy/posts/1", headers={"X-API-Key": "demo-key-123"})
    assert second.status_code == 200
    assert second.headers["x-cache"] == "HIT"
    assert upstream_calls == 1


def test_proxy_rate_limit_per_key(monkeypatch):
    async def fake_get(self, url, *args, **kwargs):
        return httpx.Response(status_code=200, json={"ok": True})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    for _ in range(5):
        res = client.get("/proxy/posts/1", headers={"X-API-Key": "demo-key-123"})
        assert res.status_code == 200

    blocked = client.get("/proxy/posts/1", headers={"X-API-Key": "demo-key-123"})
    assert blocked.status_code == 429

    other_key = client.get("/proxy/posts/1", headers={"X-API-Key": "pro-key-999"})
    assert other_key.status_code == 200


def test_proxy_returns_504_on_timeout(monkeypatch):
    async def fake_timeout(self, url, *args, **kwargs):
        raise httpx.TimeoutException("Timed out")

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_timeout)

    response = client.get("/proxy/posts/1", headers={"X-API-Key": "demo-key-123"})
    assert response.status_code == 504


def test_circuit_breaker_opens_after_three_failures(monkeypatch):
    async def fake_connect_error(self, url, *args, **kwargs):
        raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_connect_error)

    for i in range(1, 4):
        res = client.get(f"/proxy/fail-{i}", headers={"X-API-Key": "pro-key-999"})
        assert res.status_code == 502

    fast_fail = client.get("/proxy/fail-4", headers={"X-API-Key": "pro-key-999"})
    assert fast_fail.status_code == 503

    health = client.get("/health")
    assert health.json()["circuit_breaker"] == "OPEN"


def test_circuit_breaker_unit_recovery():
    cb = CircuitBreaker(failure_threshold=2, recovery_timeout=1)
    cb.record_failure()
    cb.record_failure()

    assert cb.state == "OPEN"
    assert cb.can_execute() is False

    cb.last_failure_time = time.time() - 2
    assert cb.can_execute() is True
    assert cb.state == "HALF_OPEN"

    cb.record_success()
    assert cb.state == "CLOSED"
    assert cb.failure_count == 0
