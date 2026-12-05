from collections.abc import AsyncIterator
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings


def _database_engine():
    raw = settings.database_url.strip()
    if raw.startswith("postgres://"):
        raw = "postgresql+asyncpg://" + raw[len("postgres://"):]
    elif raw.startswith("postgresql://"):
        raw = "postgresql+asyncpg://" + raw[len("postgresql://"):]

    url = make_url(raw)
    query = dict(url.query)
    sslmode = query.pop("sslmode", None)
    query.pop("channel_binding", None)
    url = url.set(query=query)

    connect_args = {}
    if sslmode in {"require", "verify-ca", "verify-full"}:
        connect_args["ssl"] = sslmode
    elif sslmode:
        connect_args["ssl"] = "require"

    return create_async_engine(
        url, pool_pre_ping=True, pool_size=2, max_overflow=0,
        connect_args=connect_args,
    )


engine = _database_engine()
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session
