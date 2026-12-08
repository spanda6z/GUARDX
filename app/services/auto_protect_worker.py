"""Execute a reserved Auto-Protect exit through the guarded trade path.

The worker deliberately requires a live token-balance reader and only settles
position state after TradeExecutor reports finalized confirmation and a
post-trade on-chain balance refresh succeeds.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal
from typing import Protocol

from app.db.position_repository import SqlPositionRepository
from app.db.wallet_repository import SqlWalletRepository
from app.services.auto_protect import ProtectAction
from app.services.trading import TradeExecutor, TradeRequest, TradeResult

WRAPPED_SOL_MINT = "So11111111111111111111111111111111111111112"


class TokenBalanceReader(Protocol):
    async def get_token_balance_raw(self, owner_address: str, token_mint: str) -> int:
        """Return the finalized raw SPL token balance for this owner and mint."""
        ...


@dataclass(frozen=True, slots=True)
class AutoProtectExecutionResult:
    trade: TradeResult
    sold_amount_raw: int
    remaining_amount_raw: int
    position_closed: bool


class AutoProtectExitWorker:
    """Consume one durable reservation; never retries ambiguous submissions."""

    def __init__(
        self,
        *,
        positions: SqlPositionRepository,
        wallets: SqlWalletRepository,
        trader: TradeExecutor,
        balances: TokenBalanceReader,
        wrapped_sol_mint: str = WRAPPED_SOL_MINT,
    ) -> None:
        self._positions = positions
        self._wallets = wallets
        self._trader = trader
        self._balances = balances
        self._wrapped_sol_mint = wrapped_sol_mint

    async def execute_reserved(
        self,
        *,
        position_key: str,
        action_key: str,
        slippage_bps: int,
    ) -> AutoProtectExecutionResult:
        position = await self._positions.get(position_key)
        if position is None or position.status != "open":
            raise LookupError("Open position not found")
        if position.pending_action_key != action_key:
            raise LookupError("This worker does not own the position exit reservation")
        if not position.auto_protect_enabled:
            raise ValueError("Auto-Protect is not enabled for this position")
        if position.pending_action is None or position.pending_sell_fraction is None:
            raise LookupError("Reserved Auto-Protect decision is missing")
        try:
            action = ProtectAction(position.pending_action)
        except ValueError as exc:
            raise ValueError("Reserved Auto-Protect action is invalid") from exc
        sell_fraction = position.pending_sell_fraction
        if not Decimal(0) < sell_fraction <= Decimal(1):
            raise ValueError("Reserved Auto-Protect sell fraction is invalid")

        wallet = await self._wallets.get_for_user(position.user_id)
        if wallet is None or wallet.status != "active" or not wallet.provider_wallet_id or not wallet.address:
            raise ValueError("Position does not have an active provider wallet")

        chain_balance = await self._balances.get_token_balance_raw(
            wallet.address, position.token_mint
        )
        if chain_balance < 0:
            raise ValueError("Token balance reader returned a negative balance")
        if chain_balance == 0:
            raise ValueError("On-chain token balance is empty; reconcile the position manually")

        # Never sell more than either the finalized chain balance or the
        # quantity recorded from the last verified fill.
        available = min(chain_balance, int(position.token_amount_raw))
        amount = int(
            (Decimal(available) * sell_fraction).to_integral_value(rounding=ROUND_DOWN)
        )
        if amount <= 0:
            raise ValueError("Sell fraction rounds to zero raw token units")

        trade = await self._trader.execute(
            TradeRequest(
                user_id=position.user_id,
                wallet_id=wallet.provider_wallet_id,
                wallet_address=wallet.address,
                input_mint=position.token_mint,
                output_mint=self._wrapped_sol_mint,
                input_amount=amount,
                slippage_bps=slippage_bps,
                action_key=action_key,
                # Auto-Protect is only enabled after explicit user opt-in.
                user_confirmed=True,
            )
        )
        if not trade.confirmed:
            raise RuntimeError("Trade executor did not confirm finalized settlement")

        # If this read fails, deliberately leave the durable reservation in
        # place. Reconciliation/manual review must happen before another exit.
        remaining = await self._balances.get_token_balance_raw(
            wallet.address, position.token_mint
        )
        if remaining < 0:
            raise ValueError("Token balance reader returned a negative balance")
        closed = remaining == 0
        await self._positions.settle_reserved_exit(
            position_key,
            action_key,
            remaining_amount_raw=str(remaining),
            closed=closed,
            initials_recovered=action == ProtectAction.RECOVER_INITIALS,
            signature=trade.signature,
            sold_amount_raw=str(amount),
            confirmed_slot=trade.slot,
        )
        return AutoProtectExecutionResult(
            trade=trade,
            sold_amount_raw=amount,
            remaining_amount_raw=remaining,
            position_closed=closed,
        )
