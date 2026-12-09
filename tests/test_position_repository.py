from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.models import Base
from app.db.position_repository import SqlPositionRepository


@pytest.fixture
async def repository():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    repo = SqlPositionRepository(async_sessionmaker(engine, expire_on_commit=False))
    yield repo
    await engine.dispose()


@pytest.mark.asyncio
async def test_create_and_list_position(repository):
    assert await repository.create_position(
        position_key="pos-1",
        user_id="telegram-1",
        token_mint="Mint111",
        token_amount_raw="1000000",
        cost_basis_usd=Decimal("25.50"),
    )
    assert not await repository.create_position(
        position_key="pos-1",
        user_id="telegram-1",
        token_mint="Mint111",
        token_amount_raw="1000000",
        cost_basis_usd=Decimal("25.50"),
    )
    position = await repository.get("pos-1")
    assert position is not None
    assert position.token_amount_raw == "1000000"
    assert position.cost_basis_usd == Decimal("25.500000000000000000")
    assert position.auto_protect_enabled is False
    assert [item.position_key for item in await repository.list_open(user_id="telegram-1")] == ["pos-1"]


@pytest.mark.asyncio
async def test_peak_value_only_moves_up_and_exit_reservation_is_exclusive(repository):
    await repository.create_position(
        position_key="pos-2",
        user_id="telegram-2",
        token_mint="Mint222",
        token_amount_raw="900",
        cost_basis_usd=Decimal(10),
    )
    await repository.set_auto_protect("pos-2", True)
    assert await repository.reserve_exit(
        "pos-2", "exit-1", action="stop_loss", sell_fraction=Decimal(1)
    ) is True
    assert await repository.reserve_exit(
        "pos-2", "exit-2", action="stop_loss", sell_fraction=Decimal(1)
    ) is False
    await repository.update_executable_peak("pos-2", Decimal(30))
    await repository.update_executable_peak("pos-2", Decimal(20))
    position = await repository.get("pos-2")
    assert position is not None
    assert position.pending_action_key == "exit-1"
    assert position.peak_value_usd == Decimal("30.000000000000000000")


@pytest.mark.asyncio
async def test_verified_initial_recovery_and_partial_exit_clear_pending(repository):
    await repository.create_position(
        position_key="pos-3",
        user_id="telegram-3",
        token_mint="Mint333",
        token_amount_raw="5000",
        cost_basis_usd=Decimal(50),
    )
    await repository.set_auto_protect("pos-3", True)
    assert await repository.reserve_exit(
        "pos-3", "recover-1", action="recover_initials", sell_fraction=Decimal("0.5")
    )
    await repository.settle_reserved_exit(
        "pos-3",
        "recover-1",
        remaining_amount_raw="2500",
        closed=False,
        initials_recovered=True,
        signature="verified-signature",
        sold_amount_raw="2500",
        confirmed_slot=42,
    )
    position = await repository.get("pos-3")
    assert position is not None
    assert position.initials_recovered is True
    assert position.pending_action_key is None
    position = await repository.get("pos-3")
    assert position is not None
    assert position.token_amount_raw == "2500"
    assert position.status == "open"
    events = await repository.list_exit_events("pos-3")
    assert len(events) == 1
    assert events[0].action_key == "recover-1"
    assert events[0].action == "recover_initials"
    assert events[0].signature == "verified-signature"
    assert events[0].sold_amount_raw == "2500"
    assert events[0].remaining_amount_raw == "2500"
    assert events[0].confirmed_slot == 42


@pytest.mark.asyncio
async def test_manual_full_exit_closes_position_and_disables_listing(repository):
    await repository.create_position(
        position_key="pos-4",
        user_id="telegram-4",
        token_mint="Mint444",
        token_amount_raw="100",
        cost_basis_usd=Decimal(1),
    )
    await repository.clear_pending_for_manual_trade(
        "pos-4", remaining_amount_raw="0", closed=True
    )
    position = await repository.get("pos-4")
    assert position is not None
    assert position.status == "closed"
    assert await repository.list_open(user_id="telegram-4") == []


@pytest.mark.asyncio
async def test_invalid_position_inputs_are_rejected(repository):
    with pytest.raises(ValueError):
        await repository.create_position(
            position_key="bad",
            user_id="telegram-5",
            token_mint="Mint555",
            token_amount_raw="1.2",
            cost_basis_usd=Decimal(1),
        )
    with pytest.raises(LookupError, match="Unknown position"):
        await repository.update_executable_peak("missing", Decimal(1))

@pytest.mark.asyncio
async def test_manual_trade_cannot_clear_an_active_auto_protect_reservation(repository):
    await repository.create_position(
        position_key="manual-race",
        user_id="telegram-race",
        token_mint="MintRace",
        token_amount_raw="1000",
        cost_basis_usd=Decimal(10),
    )
    await repository.set_auto_protect("manual-race", True)
    assert await repository.reserve_exit(
        "manual-race",
        "pending-auto-exit",
        action="stop_loss",
        sell_fraction=Decimal(1),
    )

    with pytest.raises(RuntimeError, match="reconcile the reserved action"):
        await repository.clear_pending_for_manual_trade(
            "manual-race", remaining_amount_raw="0", closed=True
        )

    position = await repository.get("manual-race")
    assert position is not None
    assert position.status == "open"
    assert position.token_amount_raw == "1000"
    assert position.pending_action_key == "pending-auto-exit"


@pytest.mark.asyncio
async def test_manual_trade_balance_must_match_closed_flag(repository):
    await repository.create_position(
        position_key="manual-invalid",
        user_id="telegram-invalid",
        token_mint="MintInvalid",
        token_amount_raw="1000",
        cost_basis_usd=Decimal(10),
    )
    with pytest.raises(ValueError, match="closed must match"):
        await repository.clear_pending_for_manual_trade(
            "manual-invalid", remaining_amount_raw="100", closed=True
        )


@pytest.mark.asyncio
async def test_failed_auto_protect_exit_releases_only_its_own_reservation(repository):
    await repository.create_position(
        position_key="failed-exit",
        user_id="telegram-failed",
        token_mint="MintFailed",
        token_amount_raw="700",
        cost_basis_usd=Decimal(7),
    )
    await repository.set_auto_protect("failed-exit", True)
    assert await repository.reserve_exit(
        "failed-exit",
        "failed-action",
        action="stop_loss",
        sell_fraction=Decimal(1),
    )

    with pytest.raises(RuntimeError, match="does not own it"):
        await repository.release_failed_exit("failed-exit", "different-action")

    position = await repository.get("failed-exit")
    assert position is not None
    assert position.pending_action_key == "failed-action"
    assert position.token_amount_raw == "700"

    await repository.release_failed_exit("failed-exit", "failed-action")
    position = await repository.get("failed-exit")
    assert position is not None
    assert position.pending_action_key is None
    assert position.pending_action is None
    assert position.pending_sell_fraction is None
    assert position.token_amount_raw == "700"


@pytest.mark.asyncio
async def test_failed_exit_release_rejects_unknown_position(repository):
    with pytest.raises(LookupError, match="Unknown position"):
        await repository.release_failed_exit("missing-position", "action-1")


@pytest.mark.asyncio
async def test_settlement_rejects_non_conserving_token_amounts(repository):
    await repository.create_position(
        position_key="conservation",
        user_id="telegram-conservation",
        token_mint="MintConservation",
        token_amount_raw="1000",
        cost_basis_usd=Decimal(10),
    )
    await repository.set_auto_protect("conservation", True)
    assert await repository.reserve_exit(
        "conservation", "conservation-action", action="stop_loss", sell_fraction=Decimal(1)
    )

    with pytest.raises(ValueError, match="conserve"):
        await repository.settle_reserved_exit(
            "conservation",
            "conservation-action",
            remaining_amount_raw="200",
            closed=False,
            signature="confirmed-signature",
            sold_amount_raw="700",
            confirmed_slot=99,
        )

    position = await repository.get("conservation")
    assert position is not None
    assert position.token_amount_raw == "1000"
    assert position.pending_action_key == "conservation-action"
    assert await repository.list_exit_events("conservation") == []
