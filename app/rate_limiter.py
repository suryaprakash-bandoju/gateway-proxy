import time

MAX_REQUESTS = 5
WINDOW_SECONDS = 60

request_log: dict[str, list[float]] = {}

def is_allowed(client_ip: str) -> bool:
    now = time.time()
    timestamps = request_log.get(client_ip, [])

    recent = []
    for old_time in timestamps:
        if now - old_time < WINDOW_SECONDS:
            recent.append(old_time)

    if len(recent) >= MAX_REQUESTS:
        request_log[client_ip] = recent
        return False

    recent.append(now)
    request_log[client_ip] = recent
    return True