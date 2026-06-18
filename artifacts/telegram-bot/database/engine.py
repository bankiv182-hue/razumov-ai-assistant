import logging

from sqlalchemy import event
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from config import DATABASE_URL, IS_POSTGRES
from database.models import Base

logger = logging.getLogger(__name__)


if IS_POSTGRES:
    engine = create_async_engine(
        DATABASE_URL,
        echo=False,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
        connect_args={"server_settings": {"jit": "off"}},
    )
else:
    engine = create_async_engine(
        DATABASE_URL,
        echo=False,
        connect_args={"timeout": 30},
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.close()


AsyncSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


def _sqlite_path() -> str | None:
    if IS_POSTGRES:
        return None
    import os
    _, _, tail = DATABASE_URL.partition(":///")
    return os.path.abspath(tail) if tail else None


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        from database.migration import run_migrations
        await run_migrations(engine, db_path=_sqlite_path())
    except Exception as e:
        logger.exception("Multi-tenant migration failed: %s", e)
        raise


async def get_session() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        yield session
