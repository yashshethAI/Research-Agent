from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Callable, TypeVar

from pgvector.psycopg import register_vector
from psycopg import Connection, connect
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from backend.app.core.config import settings

logger = logging.getLogger(__name__)

_SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
_T = TypeVar("_T")


def render_schema_sql(embedding_dim: int | None = None) -> str:
    """Loads schema.sql and injects the validated embedding vector dimension."""
    dim = int(embedding_dim if embedding_dim is not None else settings.EMBEDDING_DIMENSIONS)
    if dim < 1 or dim > 4096:
        raise ValueError(f"EMBEDDING_DIMENSIONS must be between 1 and 4096, got {dim}")
    raw = _SCHEMA_PATH.read_text(encoding="utf-8")
    return raw.replace("__EMBEDDING_DIM__", str(dim))


class KnowledgeDatabase:
    """Manages PostgreSQL + pgvector connections via thread-offloaded ConnectionPool.

    Using sync psycopg ConnectionPool via asyncio.to_thread avoids Windows
    ProactorEventLoop incompatibility with psycopg async while keeping Playwright working.
    """

    def __init__(self, dsn: str | None = None, embedding_dim: int | None = None) -> None:
        self._dsn = dsn
        self._embedding_dim = embedding_dim
        self._pool: ConnectionPool | None = None
        self._schema_ready = False

    @property
    def dsn(self) -> str:
        return (self._dsn or settings.DATABASE_URL or "").strip()

    @property
    def embedding_dim(self) -> int:
        return int(self._embedding_dim if self._embedding_dim is not None else settings.EMBEDDING_DIMENSIONS)

    @property
    def is_configured(self) -> bool:
        return bool(self.dsn and settings.ENABLE_LOCAL_HYBRID_CORPUS)

    @staticmethod
    def _configure_connection(conn: Connection) -> None:
        register_vector(conn)

    def _ensure_pool_sync(self) -> ConnectionPool:
        if not self.dsn:
            raise RuntimeError("PostgreSQL DATABASE_URL is not configured.")
        if not self._schema_ready:
            self._ensure_schema_sync()
        if self._pool is None:
            self._pool = ConnectionPool(
                conninfo=self.dsn,
                min_size=1,
                max_size=8,
                open=True,
                configure=self._configure_connection,
                kwargs={"row_factory": dict_row, "connect_timeout": 5},
            )
            self._pool.wait(timeout=10.0)
        return self._pool

    def _ensure_schema_sync(self) -> None:
        if not self.dsn:
            return
        sql = render_schema_sql(self.embedding_dim)
        with connect(self.dsn, autocommit=True, connect_timeout=5) as boot_conn:
            boot_conn.execute("CREATE EXTENSION IF NOT EXISTS vector;")
            boot_conn.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm;")
            for stmt in (s.strip() for s in sql.split(";") if s.strip()):
                boot_conn.execute(stmt)
        self._schema_ready = True
        logger.info("Verified PostgreSQL + pgvector schema (%s dims)", self.embedding_dim)

    def _close_sync(self) -> None:
        if self._pool is not None:
            self._pool.close()
            self._pool = None
        self._schema_ready = False

    def _health_check_sync(self) -> tuple[bool, str]:
        if not self.dsn:
            return False, "DATABASE_URL is not configured."
        try:
            with connect(self.dsn, connect_timeout=3) as conn:
                with conn.cursor(row_factory=dict_row) as cur:
                    cur.execute(
                        "SELECT extname, extversion FROM pg_extension WHERE extname IN ('vector', 'pg_trgm')"
                    )
                    rows = cur.fetchall()
            exts = {r["extname"]: r["extversion"] for r in rows}
            if "vector" not in exts:
                return False, "PostgreSQL reachable, but 'vector' extension is not enabled."
            return True, f"PostgreSQL reachable (pgvector {exts['vector']})"
        except Exception as exc:
            return False, f"PostgreSQL unavailable: {type(exc).__name__}: {exc}"

    async def open(self) -> None:
        if not self.dsn:
            return
        await asyncio.to_thread(self._ensure_pool_sync)

    async def close(self) -> None:
        await asyncio.to_thread(self._close_sync)

    async def ensure_schema(self) -> None:
        if not self.dsn:
            return
        await asyncio.to_thread(self._ensure_schema_sync)

    async def run(self, fn: Callable[[Connection], _T]) -> _T:
        """Executes a synchronous psycopg callback on a pooled connection in a worker thread."""
        def _exec() -> _T:
            pool = self._ensure_pool_sync()
            with pool.connection() as conn:
                return fn(conn)

        return await asyncio.to_thread(_exec)

    async def health_check(self) -> tuple[bool, str]:
        return await asyncio.to_thread(self._health_check_sync)


knowledge_db = KnowledgeDatabase()
