"""Shared PostgreSQL checkpointer and long-term store."""

import atexit
from functools import lru_cache
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.store.postgres import PostgresStore
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool, ConnectionPool


class LazyAsyncPostgresSaver(BaseCheckpointSaver):
    """Async checkpointer proxy built on first async use.

    ``AsyncPostgresSaver.__init__`` captures the running event loop, but this
    project assembles graphs at import time (no loop). Holding the pool and
    constructing the real saver inside the first awaited call keeps both worlds
    working; every async method below runs with a loop present.
    """

    def __init__(self, pool: AsyncConnectionPool) -> None:
        super().__init__()
        self._pool = pool
        self._saver: AsyncPostgresSaver | None = None

    def _target(self) -> AsyncPostgresSaver:
        if self._saver is None:
            self._saver = AsyncPostgresSaver(self._pool)
        return self._saver

    @property
    def conn(self) -> AsyncConnectionPool:
        return self._pool

    async def setup(self) -> None:
        await self._target().setup()

    async def aget_tuple(self, config: Any) -> Any:
        return await self._target().aget_tuple(config)

    async def alist(self, config: Any, **kwargs: Any) -> Any:
        async for item in self._target().alist(config, **kwargs):
            yield item

    async def aput(self, config: Any, checkpoint: Any, metadata: Any, new_versions: Any) -> Any:
        return await self._target().aput(config, checkpoint, metadata, new_versions)

    async def aput_writes(self, config: Any, writes: Any, task_id: str, **kwargs: Any) -> Any:
        return await self._target().aput_writes(config, writes, task_id, **kwargs)

    async def adelete_thread(self, thread_id: str) -> Any:
        return await self._target().adelete_thread(thread_id)


class PostgresResources:
    """Own the connection pools shared by LangGraph state and long-term memory.

    Graphs in this platform run through async entry points (AG-UI stream and
    the task worker's ``ainvoke``), so the checkpointer must be the async
    ``AsyncPostgresSaver`` backed by ``AsyncConnectionPool``; a sync saver
    raises ``NotImplementedError`` from ``aget_tuple``. The sync pool still
    serves the task queue and the long-term store tools.
    """

    def __init__(self, dsn: str):
        pool_kwargs = {"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row}
        self.pool = ConnectionPool(dsn, kwargs=pool_kwargs, min_size=1, max_size=10, open=False)
        self.async_pool = AsyncConnectionPool(
            dsn,
            kwargs=pool_kwargs,
            min_size=1,
            max_size=10,
            open=False,
        )
        self.checkpointer = LazyAsyncPostgresSaver(self.async_pool)
        self.store = PostgresStore(self.pool)
        self._is_setup = False
        self._pool_started = False
        self._is_async_setup = False
        self._async_pool_started = False

    def setup(self) -> None:
        if self._is_setup:
            return
        if self.pool.closed:
            if self._pool_started:
                raise RuntimeError("A closed PostgreSQL resource pool cannot be reopened.")
            self.pool.open(wait=True)
            self._pool_started = True
        self.store.setup()
        from compony_agents.platform.tasks.store import PostgresTaskStore

        PostgresTaskStore(self.pool).setup()
        self._is_setup = True

    async def setup_async(self) -> None:
        if self._is_async_setup:
            return
        if self.async_pool.closed:
            if self._async_pool_started:
                raise RuntimeError("A closed PostgreSQL resource pool cannot be reopened.")
            await self.async_pool.open(wait=True)
            self._async_pool_started = True
        await self.checkpointer.setup()
        self._is_async_setup = True

    async def aclose(self) -> None:
        if not self.async_pool.closed:
            await self.async_pool.close()
        self._is_async_setup = False
        self.close()

    def close(self) -> None:
        if not self.pool.closed:
            self.pool.close()
        self._is_setup = False


@lru_cache(maxsize=4)
def get_postgres_resources(dsn: str) -> PostgresResources:
    resources = PostgresResources(dsn)
    atexit.register(resources.close)
    return resources
