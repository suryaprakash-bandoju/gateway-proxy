import json

from app.config import CACHE_TTL_SECONDS
from app.redis_client import redis_client


async def get_cached_response(cache_key: str) -> dict | None:
    data = await redis_client.get(cache_key)
    if data is None:
        return None
    return json.loads(data)


async def set_cached_response(
    cache_key: str,
    body: str,
    status_code: int,
    media_type: str | None,
) -> None:
    payload = json.dumps(
        {
            "body": body,
            "status_code": status_code,
            "media_type": media_type,
        }
    )
    await redis_client.setex(cache_key, CACHE_TTL_SECONDS, payload)
