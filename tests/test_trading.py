from decimal import Decimal

import pytest

from app.providers.contracts import SwapQuote
from app.services.trading import (
    TradeExecutor,
    TradePolicy,
    TradeRejected,
    TradeRequest,
)


class FakeRepository:
    def __init__(self):
        self.keys = set()
        self.status = {}

    async def reserve(self, action_key, user_id):
        if action_key in self.keys:
            return False
        self.keys.add(action_key)
        return True

    async def mark_submitted(self, action_key, signature):
        self.status[action_key] = ("submitted", signature)

    async def mark_confirmed(self, action_key, signature, slot):
        self.status[action_key] = ("confirmed", signature, slot)

    async def mark_failed(self, action_key, reason):
        self.status[action_key] = ("failed", reason)


class FakeSwaps:
    async def get_quote(self, input_mint, output_mint, amount, slippage_bps, taker_address):
        return SwapQuote(input_mint, output_mint, amount, amount - 1, Decimal("0.5"), {})

    async def submit_swap(self, wallet_id, quote):
        from app.providers.contracts import SubmittedTransaction
        return SubmittedTransaction("test-signature")


class FakeChain:
    async def get_transaction_status(self, signature):
        from app.providers.contracts import TransactionStatus
        return TransactionStatus(confirmed=True, failed=False, slot=42)


def request(**overrides):
    values = {
        "user_id": "tg-user-1",
        "wallet_id": "wallet-1",
        "wallet_address": "WalletPubKey1111111111111111111111111111111",
        "input_mint": "So11111111111111111111111111111111111111112",
        "output_mint": "TokenMint",
        "input_amount": 100,
        "slippage_bps": 50,
        "action_key": "unique-action",
        "user_confirmed": True,
    }
    values.update(overrides)
    return TradeRequest(**values)


@pytest.mark.asyncio
async def test_trading_disabled_by_default():
    executor = TradeExecutor(
        FakeSwaps(), FakeChain(), FakeRepository(), TradePolicy()
    )
    with pytest.raises(TradeRejected, match="disabled"):
        await executor.execute(request())


@pytest.mark.asyncio
async def test_confirmed_trade_is_reconciled_and_recorded():
    repo = FakeRepository()
    policy = TradePolicy(
        trading_paused=False,
        mainnet_enabled=True,
        max_input_amount=1000,
    )
    executor = TradeExecutor(FakeSwaps(), FakeChain(), repo, policy)
    result = await executor.execute(request())
    assert result.confirmed is True
    assert repo.status["unique-action"] == ("confirmed", "test-signature", 42)


@pytest.mark.asyncio
async def test_duplicate_action_is_rejected():
    repo = FakeRepository()
    policy = TradePolicy(trading_paused=False, mainnet_enabled=True, max_input_amount=1000)
    executor = TradeExecutor(FakeSwaps(), FakeChain(), repo, policy)
    await executor.execute(request())
    with pytest.raises(TradeRejected, match="already"):
        await executor.execute(request())


@pytest.mark.asyncio
async def test_fresh_quote_materially_worse_than_reviewed_quote_is_rejected():
    repo = FakeRepository()
    policy = TradePolicy(
        trading_paused=False,
        mainnet_enabled=True,
        max_input_amount=1000,
        max_quote_deviation_pct=Decimal("0.05"),
    )
    executor = TradeExecutor(FakeSwaps(), FakeChain(), repo, policy)
    with pytest.raises(TradeRejected, match="materially worse"):
        await executor.execute(request(quoted_output_amount=1000))


@pytest.mark.asyncio
async def test_manual_sell_is_not_limited_by_buy_amount_cap():
    repo = FakeRepository()
    policy = TradePolicy(
        trading_paused=False,
        mainnet_enabled=True,
        max_input_amount=100,
    )
    executor = TradeExecutor(FakeSwaps(), FakeChain(), repo, policy)
    result = await executor.execute(
        request(side="sell", input_amount=10_000, input_mint="TokenMint", output_mint="So11111111111111111111111111111111111111112")
    )
    assert result.confirmed is True
