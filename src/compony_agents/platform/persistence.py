"""Shared PostgreSQL checkpointer and long-term store."""

import atexit
from functools import lru_cache

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.store.postgres import PostgresStore
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


class PostgresResources:
    """Own the connection pool shared by LangGraph state and long-term memory."""

    def __init__(self, dsn: str):
        self.pool = ConnectionPool(
            dsn,
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
            min_size=1,
            max_size=10,
            open=False,
        )
        self.checkpointer = PostgresSaver(self.pool)
        self.store = PostgresStore(self.pool)
        self._is_setup = False
        self._pool_started = False

    def setup(self) -> None:
        if self._is_setup:
            return
        if self.pool.closed:
            if self._pool_started:
                raise RuntimeError("A closed PostgreSQL resource pool cannot be reopened.")
            self.pool.open(wait=True)
            self._pool_started = True
        self.checkpointer.setup()
        self.store.setup()
        from compony_agents.platform.tasks.store import PostgresTaskStore

        PostgresTaskStore(self.pool).setup()
        self._is_setup = True

    def close(self) -> None:
        if not self.pool.closed:
            self.pool.close()
        self._is_setup = False


@lru_cache(maxsize=4)
def get_postgres_resources(dsn: str) -> PostgresResources:
    resources = PostgresResources(dsn)
    atexit.register(resources.close)
    return resources
