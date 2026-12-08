from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.models import Base
from app.db.position_repository import SqlPositionRepository
from app.services.auto_protect import ProtectAction
from app.services.auto_protect_coordinator import AutoProtectCoordinator


@pytest.fixture
async def coordinator():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    repository = SqlPositionRepository(
        async_sessionmaker(engine, expire_on_commit=False)
    )
    yield AutoProtectCoordinator(repository), repository
    await engine.dispose()


@pytest.mark.asyncio
async def test_two_x_decision_is_durably_reserved_once(coordinator):
    service, repository = coordinator
    await repository.create_position(
        position_key="auto-1",
        user_id="user-1",
        token_mint="Mint111",
        token_amount_raw="1000000",
        cost_basis_usd=Decimal(100),
        opened_at=datetime(2026, 1, 1, 11, 0, tzinfo=UTC),
    )
    await repository.set_auto_protect("auto-1", True)

    result = await service.evaluate_and_reserve(
        "auto-1",
        executable_value_usd=Decimal(200),
        action_key="auto-1-recover-slot-1",
        now=datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
    )
    assert result.decision.action == ProtectAction.RECOVER_INITIALS
    assert result.decision.sell_fraction == Decimal("0.5")
    assert result.reserved is True
    reserved_position = await repository.get("auto-1")
    assert reserved_position is not None
    assert reserved_position.pending_action == ProtectAction.RECOVER_INITIALS.value
    assert reserved_position.pending_sell_fraction == Decimal("0.500000000000000000")

    duplicate = await service.evaluate_and_reserve(
        "auto-1",
        executable_value_usd=Decimal(200),
        action_key="auto-1-recover-slot-2",
        now=datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
    )
    assert duplicate.decision.action == ProtectAction.RECOVER_INITIALS
    assert duplicate.reserved is False


@pytest.mark.asyncio
async def test_time_exit_uses_persisted_open_time_and_reserves_exit(coordinator):
    service, repository = coordinator
    await repository.create_position(
        position_key="auto-2",
        user_id="user-2",
        token_mint="Mint222",
        token_amount_raw="2000",
        cost_basis_usd=Decimal(100),
        opened_at=datetime(2026, 1, 1, 11, 0, tzinfo=UTC),
    )
    await repository.set_auto_protect("auto-2", True)

    result = await service.evaluate_and_reserve(
        "auto-2",
        executable_value_usd=Decimal(109),
        action_key="auto-2-time-exit",
        now=datetime(2026, 1, 1, 11, 30, tzinfo=UTC),
    )
    assert result.decision.action == ProtectAction.TIME_EXIT
    assert result.reserved is True


@pytest.mark.asyncio
async def test_disabled_protection_never_reserves_exit(coordinator):
    service, repository = coordinator
    await repository.create_position(
        position_key="auto-3",
        user_id="user-3",
        token_mint="Mint333",
        token_amount_raw="3000",
        cost_basis_usd=Decimal(100),
        opened_at=datetime.now(UTC) - timedelta(hours=1),
    )

    result = await service.evaluate_and_reserve(
        "auto-3",
        executable_value_usd=Decimal(50),
        action_key="auto-3-stop",
    )
    assert result.decision.action == ProtectAction.HOLD
    assert result.reserved is False
