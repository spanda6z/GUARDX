from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings


def build_engine(database_url: str | None = None):
    url = database_url or settings.database_url
    if not url:
        raise RuntimeError("DATABASE_URL is required for persistent storage.")
    return create_async_engine(url, pool_pre_ping=True)


def build_session_factory(engine):
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def create_schema(engine) -> None:
    # Development bootstrap only. Production schema changes must use reviewed migrations.
    from app.db.models import Base

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
