import time
import uuid

from app.config import RATE_LIMIT_REQUESTS, RATE_LIMIT_WINDOW
from app.redis_client import redis_client

async def is_allowed(client_ip: str) -> bool:
    now = time.time()
    window_start = now - RATE_LIMIT_WINDOW
    key = f"rate_limit:{client_ip}"

    # 1. Remove timestamps outside the sliding window
    await redis_client.zremrangebyscore(key, 0, window_start)

    # 2. Count remaining requests inside the window
    current_count = await redis_client.zcard(key)
    if current_count >= RATE_LIMIT_REQUESTS:
        return False

    # 3. Record this request with a unique member and set key expiration
    await redis_client.zadd(key, {f"{now}-{uuid.uuid4()}": now})
    await redis_client.expire(key, RATE_LIMIT_WINDOW)
    return True
