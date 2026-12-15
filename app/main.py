import httpx
from fastapi import FastAPI, HTTPException, Request, Response

from app.cache import get_cached_response, set_cached_response
from app.config import UPSTREAM_URL
from app.rate_limiter import is_allowed
from app.redis_client import redis_client

app = FastAPI()


@app.get("/health")
async def health_check():
    try:
        await redis_client.ping()
        redis_status = "connected"
    except Exception:
        redis_status = "disconnected"
    return {"status": "ok", "redis": redis_status}


@app.get("/proxy/{path:path}")
async def proxy_request(path: str, request: Request):
    client_ip = request.client.host if request.client else "unknown"

    if not await is_allowed(client_ip):
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded. Try again later.",
        )

    cache_key = f"cache:{path}"
    cached = await get_cached_response(cache_key)
    if cached is not None:
        return Response(
            content=cached["body"],
            status_code=cached["status_code"],
            media_type=cached["media_type"],
            headers={"X-Cache": "HIT"},
        )

    target_url = f"{UPSTREAM_URL}/{path}"

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            upstream_response = await client.get(target_url)
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="Upstream server timed out")
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="Could not reach upstream server")

    if upstream_response.status_code == 200:
        await set_cached_response(
            cache_key=cache_key,
            body=upstream_response.text,
            status_code=upstream_response.status_code,
            media_type=upstream_response.headers.get("content-type"),
        )

    return Response(
        content=upstream_response.content,
        status_code=upstream_response.status_code,
        media_type=upstream_response.headers.get("content-type"),
        headers={"X-Cache": "MISS"},
    )
