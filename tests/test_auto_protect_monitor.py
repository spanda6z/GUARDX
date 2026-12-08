from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.models import Base
from app.db.position_repository import SqlPositionRepository
from app.db.wallet_repository import SqlWalletRepository
from app.providers.contracts import SwapQuote, Wallet
from app.services.auto_protect_coordinator import AutoProtectCoordinator
from app.services.auto_protect_monitor import AutoProtectMonitor
from app.services.auto_protect_worker import AutoProtectExitWorker
from app.services.trading import TradeResult
from app.services.auto_protect import ProtectAction


class FakeBalances:
    def __init__(self, values):
        self.values = iter(values)

    async def get_token_balance_raw(self, owner_address, token_mint):
        return next(self.values)


class FakeQuotes:
    def __init__(self):
        self.requests = []

    async def get_quote(self, input_mint, output_mint, amount, slippage_bps, taker_address):
        self.requests.append((input_mint, output_mint, amount, slippage_bps, taker_address))
        return SwapQuote(
            input_mint=input_mint,
            output_mint=output_mint,
            input_amount=amount,
            output_amount=200_000_000,
            price_impact_pct=Decimal("0.01"),
            route_payload={},
        )


class FakeSolPrice:
    async def get_sol_usd_price(self):
        return Decimal(1000)


class FakeTrader:
    def __init__(self):
        self.requests = []

    async def execute(self, request):
        self.requests.append(request)
        return TradeResult(signature="finalized", confirmed=True, slot=77)


@pytest.mark.asyncio
async def test_monitor_quotes_values_reserves_and_executes_initial_recovery():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    positions = SqlPositionRepository(sessions)
    wallets = SqlWalletRepository(sessions)
    await wallets.reserve_for_user("user-1")
    await wallets.attach_provider_wallet(
        "user-1", Wallet(address="Owner", provider_wallet_id="privy-1")
    )
    await positions.create_position(
        position_key="monitor-position",
        user_id="user-1",
        token_mint="TokenMint",
        token_amount_raw="10000",
        cost_basis_usd=Decimal(100),
    )
    await positions.set_auto_protect("monitor-position", True)

    balances = FakeBalances([10000, 10000, 5000])
    trader = FakeTrader()
    quotes = FakeQuotes()
    coordinator = AutoProtectCoordinator(positions)
    worker = AutoProtectExitWorker(
        positions=positions,
        wallets=wallets,
        trader=trader,
        balances=balances,
    )
    monitor = AutoProtectMonitor(
        positions=positions,
        wallets=wallets,
        balances=balances,
        quotes=quotes,
        sol_usd_price=FakeSolPrice(),
        coordinator=coordinator,
        worker=worker,
        slippage_bps=50,
    )

    report = await monitor.run_once()
    position = await positions.get("monitor-position")
    assert report.checked == 1
    assert report.reserved == 1
    assert report.executed == 1
    assert report.failures == ()
    assert quotes.requests[0][2] == 10000
    assert trader.requests[0].input_amount == 5000
    assert position is not None
    assert position.initials_recovered is True
    assert position.token_amount_raw == "5000"
    assert position.pending_action_key is None

    await engine.dispose()


@pytest.mark.asyncio
async def test_monitor_skips_positions_without_auto_protect():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    positions = SqlPositionRepository(sessions)
    wallets = SqlWalletRepository(sessions)
    await positions.create_position(
        position_key="disabled-position",
        user_id="user-2",
        token_mint="TokenMint",
        token_amount_raw="10000",
        cost_basis_usd=Decimal(100),
    )

    balances = FakeBalances([])
    trader = FakeTrader()
    monitor = AutoProtectMonitor(
        positions=positions,
        wallets=wallets,
        balances=balances,
        quotes=FakeQuotes(),
        sol_usd_price=FakeSolPrice(),
        coordinator=AutoProtectCoordinator(positions),
        worker=AutoProtectExitWorker(
            positions=positions,
            wallets=wallets,
            trader=trader,
            balances=balances,
        ),
        slippage_bps=50,
    )
    report = await monitor.run_once()
    assert report.checked == 1
    assert report.skipped == 1
    assert report.executed == 0
    assert trader.requests == []
    await engine.dispose()
