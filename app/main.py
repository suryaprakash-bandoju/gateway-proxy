import time
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Header, HTTPException, Request, Response

from app.cache import get_cached_response, set_cached_response
from app.circuit_breaker import circuit_breaker
from app.config import UPSTREAM_URL
from app.database import (
    close_db,
    get_api_key_record,
    get_recent_logs,
    init_db,
    log_request,
    ping_db,
)
from app.rate_limiter import is_allowed
from app.redis_client import redis_client


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield
    await close_db()


app = FastAPI(lifespan=lifespan)


def elapsed_ms(start_time: float) -> float:
    return round((time.perf_counter() - start_time) * 1000, 2)


@app.get("/health")
async def health_check():
    try:
        await redis_client.ping()
        redis_status = "connected"
    except Exception:
        redis_status = "disconnected"

    try:
        mysql_status = "connected" if await ping_db() else "disconnected"
    except Exception:
        mysql_status = "disconnected"

    return {
        "status": "ok",
        "redis": redis_status,
        "mysql": mysql_status,
        "circuit_breaker": circuit_breaker.state,
    }


@app.get("/logs")
async def recent_logs(limit: int = 10):
    return {"logs": await get_recent_logs(limit)}


@app.get("/proxy/{path:path}")
async def proxy_request(
    path: str,
    request: Request,
    x_api_key: str | None = Header(default=None),
):
    start_time = time.perf_counter()
    client_ip = request.headers.get("x-real-ip") or (
        request.client.host if request.client else "unknown"
    )

    # 1. Authenticate API key via MySQL
    key_record = await get_api_key_record(x_api_key) if x_api_key else None
    if key_record is None:
        await log_request(None, client_ip, path, 401, "NONE", elapsed_ms(start_time))
        raise HTTPException(status_code=401, detail="Invalid or missing API key")

    api_key_id = key_record["id"]

    # 2. Enforce per-key rate limit in Redis
    if not await is_allowed(f"key:{api_key_id}", limit=key_record["rate_limit"]):
        await log_request(
            api_key_id, client_ip, path, 429, "NONE", elapsed_ms(start_time)
        )
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded. Try again later.",
        )

    # 3. Check Redis response cache
    cache_key = f"cache:{path}"
    cached = await get_cached_response(cache_key)
    if cached is not None:
        await log_request(
            api_key_id,
            client_ip,
            path,
            cached["status_code"],
            "HIT",
            elapsed_ms(start_time),
        )
        return Response(
            content=cached["body"],
            status_code=cached["status_code"],
            media_type=cached["media_type"],
            headers={"X-Cache": "HIT"},
        )

    # 4. Check Circuit Breaker before calling upstream
    if not circuit_breaker.can_execute():
        await log_request(
            api_key_id, client_ip, path, 503, "MISS", elapsed_ms(start_time)
        )
        raise HTTPException(
            status_code=503,
            detail="Circuit breaker is OPEN. Upstream service unavailable.",
        )

    target_url = f"{UPSTREAM_URL}/{path}"

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            upstream_response = await client.get(target_url)
    except httpx.TimeoutException:
        circuit_breaker.record_failure()
        await log_request(
            api_key_id, client_ip, path, 504, "MISS", elapsed_ms(start_time)
        )
        raise HTTPException(status_code=504, detail="Upstream server timed out")
    except httpx.RequestError:
        circuit_breaker.record_failure()
        await log_request(
            api_key_id, client_ip, path, 502, "MISS", elapsed_ms(start_time)
        )
        raise HTTPException(status_code=502, detail="Could not reach upstream server")

    if upstream_response.status_code >= 500:
        circuit_breaker.record_failure()
    else:
        circuit_breaker.record_success()

    if upstream_response.status_code == 200:
        await set_cached_response(
            cache_key=cache_key,
            body=upstream_response.text,
            status_code=upstream_response.status_code,
            media_type=upstream_response.headers.get("content-type"),
        )

    await log_request(
        api_key_id,
        client_ip,
        path,
        upstream_response.status_code,
        "MISS",
        elapsed_ms(start_time),
    )

    return Response(
        content=upstream_response.content,
        status_code=upstream_response.status_code,
        media_type=upstream_response.headers.get("content-type"),
        headers={"X-Cache": "MISS"},
    )
