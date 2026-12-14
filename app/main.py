import httpx
from fastapi import FastAPI, HTTPException, Response, Request

from app.rate_limiter import is_allowed

app = FastAPI()

UPSTREAM_URL = "https://jsonplaceholder.typicode.com"

@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.get("/proxy/{path:path}")
async def proxy_request(path: str, request: Request):
    client_ip = request.client.host if request.client else "unknown"

    if not is_allowed(client_ip):
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded. Try again later.",
        )

    target_url = f"{UPSTREAM_URL}/{path}"

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            upstream_response = await client.get(target_url)
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="Upstream server timed out")
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="Cloud not reach upstream server")

    return Response(
        content=upstream_response.content,
        status_code=upstream_response.status_code,
        media_type=upstream_response.headers.get("content_type"),
    )
