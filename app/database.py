import aiomysql

from app.config import (
    MYSQL_DATABASE,
    MYSQL_HOST,
    MYSQL_PASSWORD,
    MYSQL_PORT,
    MYSQL_USER,
)

pool: aiomysql.Pool | None = None


async def init_db() -> None:
    global pool
    pool = await aiomysql.create_pool(
        host=MYSQL_HOST,
        port=MYSQL_PORT,
        user=MYSQL_USER,
        password=MYSQL_PASSWORD,
        db=MYSQL_DATABASE,
        autocommit=True,
    )

    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute("""
                CREATE TABLE IF NOT EXISTS api_keys (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    api_key VARCHAR(64) UNIQUE NOT NULL,
                    client_name VARCHAR(100) NOT NULL,
                    rate_limit INT NOT NULL DEFAULT 5,
                    is_active BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """)
            await cur.execute("""
                CREATE TABLE IF NOT EXISTS request_logs (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    api_key_id INT NULL,
                    client_ip VARCHAR(45),
                    path VARCHAR(255) NOT NULL,
                    status_code INT NOT NULL,
                    cache_status VARCHAR(10) NOT NULL,
                    latency_ms FLOAT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (api_key_id) REFERENCES api_keys(id)
                )
                """)
            await cur.execute("""
                INSERT IGNORE INTO api_keys (api_key, client_name, rate_limit)
                VALUES
                    ('demo-key-123', 'Demo Client', 5),
                    ('pro-key-999', 'Pro Client', 20)
                """)


async def close_db() -> None:
    global pool
    if pool is not None:
        pool.close()
        await pool.wait_closed()
        pool = None


async def ping_db() -> bool:
    if pool is None:
        return False
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SELECT 1")
            return True


async def get_api_key_record(api_key: str) -> dict | None:
    if pool is None:
        return None
    async with pool.acquire() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                """
                SELECT id, api_key, client_name, rate_limit
                FROM api_keys
                WHERE api_key = %s AND is_active = TRUE
                """,
                (api_key,),
            )
            return await cur.fetchone()


async def log_request(
    api_key_id: int | None,
    client_ip: str,
    path: str,
    status_code: int,
    cache_status: str,
    latency_ms: float,
) -> None:
    if pool is None:
        return
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO request_logs
                    (api_key_id, client_ip, path, status_code, cache_status, latency_ms)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (api_key_id, client_ip, path, status_code, cache_status, latency_ms),
            )


async def get_recent_logs(limit: int = 10) -> list[dict]:
    if pool is None:
        return []
    async with pool.acquire() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                """
                SELECT id, api_key_id, client_ip, path, status_code, cache_status, latency_ms, created_at
                FROM request_logs
                ORDER BY id DESC
                LIMIT %s
                """,
                (limit,),
            )
            return await cur.fetchall()
