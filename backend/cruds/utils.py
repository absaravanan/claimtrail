from psycopg_pool import AsyncConnectionPool

from settings import DATABASE_URL


async def get_connection_pool():
    global _connection_pool

    _connection_pool = AsyncConnectionPool(
        DATABASE_URL,
        open=False,
        max_size=10,
        kwargs={
            "autocommit": True,
            "connect_timeout": 5,
            "prepare_threshold": None,
            "options": "-c idle_in_transaction_session_timeout=5min",
        },
    )
    await _connection_pool.open()
    return _connection_pool
