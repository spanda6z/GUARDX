import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.models import Base
from app.db.wallet_repository import SqlWalletRepository
from app.providers.contracts import Wallet


@pytest.mark.asyncio
async def test_wallet_reservation_is_unique_per_user():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    repo = SqlWalletRepository(async_sessionmaker(engine, expire_on_commit=False))

    assert await repo.reserve_for_user("telegram-user-1") is True
    assert await repo.reserve_for_user("telegram-user-1") is False
    await repo.attach_provider_wallet(
        "telegram-user-1", Wallet(address="SolanaAddress", provider_wallet_id="privy-wallet-1")
    )
    wallet = await repo.get_for_user("telegram-user-1")
    assert wallet is not None
    assert wallet.status == "active"
    assert wallet.address == "SolanaAddress"
    by_provider_id = await repo.get_by_provider_wallet_id("privy-wallet-1")
    assert by_provider_id is not None
    assert by_provider_id.user_id == "telegram-user-1"

    await engine.dispose()


@pytest.mark.asyncio
async def test_wallet_provisioning_error_keeps_user_reservation():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    repo = SqlWalletRepository(async_sessionmaker(engine, expire_on_commit=False))

    assert await repo.reserve_for_user("telegram-user-2") is True
    await repo.mark_provisioning_error("telegram-user-2", "provider timeout")
    wallet = await repo.get_for_user("telegram-user-2")
    assert wallet is not None
    assert wallet.status == "manual_review"
    assert await repo.reserve_for_user("telegram-user-2") is False

    await engine.dispose()
