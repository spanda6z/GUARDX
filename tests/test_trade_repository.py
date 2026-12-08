import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.models import Base, TradeAction
from app.db.trade_repository import SqlTradeRepository


@pytest.mark.asyncio
async def test_sql_repository_reserves_once_and_tracks_confirmation():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    repository = SqlTradeRepository(sessions)

    assert await repository.reserve("action-1", "telegram-1") is True
    assert await repository.reserve("action-1", "telegram-1") is False
    await repository.mark_submitted("action-1", "signature-1")
    await repository.mark_confirmed("action-1", "signature-1", 123)

    async with sessions() as session:
        action = (await session.execute(
            select(TradeAction).where(TradeAction.action_key == "action-1")
        )).scalar_one()
        assert action.status == "confirmed"
        assert action.signature == "signature-1"
        assert action.slot == 123

    await engine.dispose()


@pytest.mark.asyncio
async def test_repository_does_not_allow_updates_for_unknown_action():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    repository = SqlTradeRepository(async_sessionmaker(engine, expire_on_commit=False))
    with pytest.raises(LookupError):
        await repository.mark_failed("missing", "no transaction")
    await engine.dispose()
