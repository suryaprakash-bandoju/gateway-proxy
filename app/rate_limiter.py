import time
import uuid

from app.config import RATE_LIMIT_REQUESTS, RATE_LIMIT_WINDOW
from app.redis_client import redis_client


async def is_allowed(identifier: str, limit: int = RATE_LIMIT_REQUESTS) -> bool:
    now = time.time()
    window_start = now - RATE_LIMIT_WINDOW
    key = f"rate_limit:{identifier}"

    await redis_client.zremrangebyscore(key, 0, window_start)

    current_count = await redis_client.zcard(key)
    if current_count >= limit:
        return False

    await redis_client.zadd(key, {f"{now}-{uuid.uuid4()}": now})
    await redis_client.expire(key, RATE_LIMIT_WINDOW)
    return True
