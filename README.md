# Gateway Proxy — Distributed API Gateway & Caching Reverse Proxy

![Gateway Proxy CI](https://github.com/suryaprakash-bandoju/gateway-proxy/actions/workflows/ci.yml/badge.svg)

A containerized, production-style API Gateway built with **FastAPI**, **Nginx**, **Redis**, **MySQL**, and **Docker Compose**. It sits in front of upstream HTTP services to enforce per-client API key authentication, distributed sliding-window rate limiting, response caching, fault-tolerant circuit breaking, and request audit logging.

## Architecture

```text
Client Request
      │
      ▼
┌───────────┐
│   Nginx   │  Port 80 (Edge reverse proxy, X-Real-IP forwarding)
└─────┬─────┘
      │
      ▼
┌───────────────────────────────────────────────────────────┐
│                 FastAPI Gateway (Port 8000)               │
│  1. API Key Auth          ──► MySQL (api_keys)            │
│  2. Sliding-Window Limit  ──► Redis (Sorted Sets / ZSET)  │
│  3. Response Cache        ──► Redis (TTL 30s, HIT / MISS) │
│  4. Circuit Breaker       ──► CLOSED / OPEN / HALF_OPEN   │
│  5. Audit Logging         ──► MySQL (request_logs)        │
└─────┬─────────────────────────────────────────────────────┘
      │
      ▼
Upstream Service (configurable via UPSTREAM_URL)
```

## Key Features

- **Edge Reverse Proxy (Nginx):** Terminates external HTTP traffic on port `80`, forwards `X-Real-IP` headers, and isolates the FastAPI container on Docker's internal network.
- **API Key Authentication & Per-Client Quotas (MySQL):** Validates `X-API-Key` headers against `api_keys`, rejects missing or invalid keys with `401 Unauthorized`, and applies each client's individual rate limit (`demo-key-123`: 5 req/min, `pro-key-999`: 20 req/min).
- **Distributed Sliding-Window Rate Limiting (Redis ZSET):** Tracks per-key request timestamps in Redis Sorted Sets so limits persist across API container restarts and scale across multiple instances (`429 Too Many Requests`).
- **Response Caching (Redis):** Caches `200 OK` upstream responses with a 30-second TTL and returns `X-Cache: HIT` or `X-Cache: MISS`. Observed local benchmark: **865.55 ms** on cache `MISS` vs. **5.13 ms** on cache `HIT` (~99% latency reduction).
- **Circuit Breaker:** Tracks consecutive upstream failures (`5xx`, timeouts, connection errors). Opens after 3 failures to fail fast with `503 Service Unavailable` during a 30-second cooldown before probing recovery in `HALF_OPEN`.
- **Audit Logging & Observability (MySQL):** Persists every request's key ID, client IP, path, status code, cache status, and latency (`ms`) into `request_logs`, queryable via `GET /logs` alongside dependency health checks at `GET /health`.
- **Automated CI Pipeline (GitHub Actions):** Runs the offline `pytest` suite (unit + mocked integration tests) and verifies the `Dockerfile` build on every push to `main`.

## Tech Stack

- **Backend:** Python 3.12, FastAPI, Uvicorn, HTTPX (`AsyncClient`)
- **Edge & Infrastructure:** Nginx, Docker, Docker Compose, GitHub Actions
- **Data Stores:** Redis 7 (rate limiting & caching), MySQL 8.0 (`aiomysql` async pool for API keys & audit logs)
- **Testing:** Pytest, FastAPI `TestClient`, `monkeypatch`

## Quick Start (Docker Compose)

```bash
git clone [https://github.com/suryaprakash-bandoju/gateway-proxy.git](https://github.com/suryaprakash-bandoju/gateway-proxy.git)
cd gateway-proxy
docker compose up --build -d
```

Wait ~10 seconds for MySQL initialization, then verify the stack:

```bash
# 1. Dependency health & circuit breaker state
curl http://localhost/health

# 2. Missing API key -> 401 Unauthorized
curl -i http://localhost/proxy/posts/1

# 3. Valid API key -> 200 OK (first call MISS, second call HIT)
curl -i -H "X-API-Key: demo-key-123" http://localhost/proxy/posts/1
curl -i -H "X-API-Key: demo-key-123" http://localhost/proxy/posts/1

# 4. Inspect persisted MySQL audit logs
curl http://localhost/logs
```

Stop all containers:

```bash
docker compose down
```

## API Endpoints

| Method | Endpoint | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Public | Returns gateway status, Redis/MySQL connectivity, and circuit breaker state |
| `GET` | `/proxy/{path}` | `X-API-Key` | Authenticates, rate-limits, checks cache/breaker, and proxies to `UPSTREAM_URL/{path}` |
| `GET` | `/logs?limit=10` | Public | Returns the latest request audit logs stored in MySQL |

## Configuration

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `UPSTREAM_URL` | `https://jsonplaceholder.typicode.com` | Target backend base URL |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis connection URI |
| `RATE_LIMIT_REQUESTS` | `5` | Fallback max requests per window |
| `RATE_LIMIT_WINDOW` | `60` | Sliding window size in seconds |
| `CACHE_TTL_SECONDS` | `30` | Cache entry time-to-live in seconds |
| `CB_FAILURE_THRESHOLD` | `3` | Consecutive upstream failures to trip breaker |
| `CB_RECOVERY_TIMEOUT` | `30` | Cooldown seconds before `HALF_OPEN` probe |
| `MYSQL_HOST` / `PORT` / `USER` / `PASSWORD` / `DATABASE` | `localhost` / `3307` / `gateway_user` / ... | MySQL connection parameters |

## Running Tests Locally

All 7 tests mock external Redis, MySQL, and HTTP calls so they run offline in under 2 seconds:

```bash
pip install -r requirements.txt
python -m pytest -v
```
