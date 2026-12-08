from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.models import Base
from app.db.position_repository import SqlPositionRepository
from app.db.wallet_repository import SqlWalletRepository
from app.providers.contracts import Wallet
from app.services.auto_protect_worker import AutoProtectExitWorker
from app.services.trading import TradeResult


class FakeTrader:
    def __init__(self):
        self.requests = []

    async def execute(self, request):
        self.requests.append(request)
        return TradeResult(signature="finalized-signature", confirmed=True, slot=123)


class FakeBalances:
    def __init__(self, balances):
        self.balances = iter(balances)
        self.lookups = []

    async def get_token_balance_raw(self, owner_address, token_mint):
        self.lookups.append((owner_address, token_mint))
        return next(self.balances)


@pytest.fixture
async def repositories():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    positions = SqlPositionRepository(sessions)
    wallets = SqlWalletRepository(sessions)
    yield positions, wallets
    await engine.dispose()


@pytest.mark.asyncio
async def test_worker_executes_persisted_partial_exit_and_settles_from_chain(repositories):
    positions, wallets = repositories
    await wallets.reserve_for_user("telegram-user")
    await wallets.attach_provider_wallet(
        "telegram-user",
        Wallet(address="OwnerAddress", provider_wallet_id="privy-wallet"),
    )
    await positions.create_position(
        position_key="worker-position",
        user_id="telegram-user",
        token_mint="TokenMint",
        token_amount_raw="10000",
        cost_basis_usd=Decimal(100),
    )
    await positions.set_auto_protect("worker-position", True)
    assert await positions.reserve_exit(
        "worker-position",
        "recover-action",
        action="recover_initials",
        sell_fraction=Decimal("0.5"),
    )

    trader = FakeTrader()
    balances = FakeBalances([10000, 5000])
    worker = AutoProtectExitWorker(
        positions=positions,
        wallets=wallets,
        trader=trader,
        balances=balances,
    )
    result = await worker.execute_reserved(
        position_key="worker-position",
        action_key="recover-action",
        slippage_bps=50,
    )

    assert result.sold_amount_raw == 5000
    assert result.remaining_amount_raw == 5000
    assert result.position_closed is False
    assert trader.requests[0].input_amount == 5000
    assert trader.requests[0].input_mint == "TokenMint"
    assert trader.requests[0].action_key == "recover-action"
    position = await positions.get("worker-position")
    assert position is not None
    assert position.token_amount_raw == "5000"
    assert position.initials_recovered is True
    assert position.pending_action_key is None
    assert position.pending_action is None
    assert position.pending_sell_fraction is None
    events = await positions.list_exit_events("worker-position")
    assert len(events) == 1
    assert events[0].action_key == "recover-action"
    assert events[0].action == "recover_initials"
    assert events[0].signature == "finalized-signature"
    assert events[0].sold_amount_raw == "5000"
    assert events[0].remaining_amount_raw == "5000"
    assert events[0].confirmed_slot == 123


@pytest.mark.asyncio
async def test_worker_refuses_unowned_reservation_without_submitting(repositories):
    positions, wallets = repositories
    await wallets.reserve_for_user("telegram-user")
    await wallets.attach_provider_wallet(
        "telegram-user",
        Wallet(address="OwnerAddress", provider_wallet_id="privy-wallet"),
    )
    await positions.create_position(
        position_key="unowned-position",
        user_id="telegram-user",
        token_mint="TokenMint",
        token_amount_raw="10000",
        cost_basis_usd=Decimal(100),
    )
    await positions.set_auto_protect("unowned-position", True)

    trader = FakeTrader()
    worker = AutoProtectExitWorker(
        positions=positions,
        wallets=wallets,
        trader=trader,
        balances=FakeBalances([10000, 5000]),
    )
    with pytest.raises(LookupError, match="reservation"):
        await worker.execute_reserved(
            position_key="unowned-position",
            action_key="not-reserved",
            slippage_bps=50,
        )
    assert trader.requests == []


@pytest.mark.asyncio
async def test_exit_settlement_requires_matching_pending_action(repositories):
    positions, _ = repositories
    await positions.create_position(
        position_key="settle-position",
        user_id="telegram-user",
        token_mint="TokenMint",
        token_amount_raw="100",
        cost_basis_usd=Decimal(10),
    )
    await positions.set_auto_protect("settle-position", True)
    assert await positions.reserve_exit(
        "settle-position",
        "correct-action",
        action="stop_loss",
        sell_fraction=Decimal(1),
    )

    with pytest.raises(LookupError, match="reservation"):
        await positions.settle_reserved_exit(
            "settle-position",
            "stale-action",
            remaining_amount_raw="50",
            closed=False,
            signature="stale-signature",
            sold_amount_raw="50",
        )
    position = await positions.get("settle-position")
    assert position is not None
    assert position.pending_action_key == "correct-action"
    assert position.token_amount_raw == "100"


@pytest.mark.asyncio
async def test_worker_keeps_lock_when_post_trade_balance_refresh_fails(repositories):
    positions, wallets = repositories
    await wallets.reserve_for_user("telegram-user")
    await wallets.attach_provider_wallet(
        "telegram-user",
        Wallet(address="OwnerAddress", provider_wallet_id="privy-wallet"),
    )
    await positions.create_position(
        position_key="ambiguous-position",
        user_id="telegram-user",
        token_mint="TokenMint",
        token_amount_raw="10000",
        cost_basis_usd=Decimal(100),
    )
    await positions.set_auto_protect("ambiguous-position", True)
    assert await positions.reserve_exit(
        "ambiguous-position",
        "ambiguous-action",
        action="stop_loss",
        sell_fraction=Decimal(1),
    )

    class FailingPostTradeBalances:
        def __init__(self):
            self.calls = 0

        async def get_token_balance_raw(self, owner_address, token_mint):
            self.calls += 1
            if self.calls == 1:
                return 10000
            raise RuntimeError("RPC unavailable after finalized trade")

    worker = AutoProtectExitWorker(
        positions=positions,
        wallets=wallets,
        trader=FakeTrader(),
        balances=FailingPostTradeBalances(),
    )
    with pytest.raises(RuntimeError, match="RPC unavailable"):
        await worker.execute_reserved(
            position_key="ambiguous-position",
            action_key="ambiguous-action",
            slippage_bps=50,
        )
    position = await positions.get("ambiguous-position")
    assert position is not None
    assert position.pending_action_key == "ambiguous-action"
    assert position.token_amount_raw == "10000"
