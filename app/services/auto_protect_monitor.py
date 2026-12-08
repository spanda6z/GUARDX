"""One-pass Auto-Protect monitor using executable Jupiter sell quotes.

A host scheduler may invoke run_once periodically. The monitor never uses chart
prices: it values the full remaining position from a sell quote to wrapped SOL
and an injected SOL/USD price source, then hands reserved exits to the worker.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Protocol
from uuid import uuid4

from app.db.position_repository import SqlPositionRepository
from app.db.wallet_repository import SqlWalletRepository
from app.providers.contracts import SwapProvider, SwapQuote
from app.services.auto_protect_coordinator import AutoProtectCoordinator
from app.services.auto_protect_worker import (
    WRAPPED_SOL_MINT,
    AutoProtectExitWorker,
    TokenBalanceReader,
)

LAMPORTS_PER_SOL = Decimal(1_000_000_000)


class SolUsdPriceProvider(Protocol):
    async def get_sol_usd_price(self) -> Decimal:
        """Return a current SOL/USD reference price."""
        ...


DeveloperSellCheck = Callable[[str], Awaitable[bool]]


@dataclass(frozen=True, slots=True)
class AutoProtectMonitorReport:
    checked: int
    reserved: int
    executed: int
    skipped: int
    failures: tuple[str, ...]


class AutoProtectMonitor:
    """Evaluate and execute eligible positions once; safe to call periodically."""

    def __init__(
        self,
        *,
        positions: SqlPositionRepository,
        wallets: SqlWalletRepository,
        balances: TokenBalanceReader,
        quotes: SwapProvider,
        sol_usd_price: SolUsdPriceProvider,
        coordinator: AutoProtectCoordinator,
        worker: AutoProtectExitWorker,
        slippage_bps: int,
        max_price_impact_pct: Decimal = Decimal(3),
        developer_sell_check: DeveloperSellCheck | None = None,
        max_positions: int = 100,
    ) -> None:
        if not 1 <= slippage_bps <= 10_000:
            raise ValueError("slippage_bps must be between 1 and 10000")
        if max_price_impact_pct <= 0:
            raise ValueError("max_price_impact_pct must be greater than zero")
        if not 1 <= max_positions <= 1000:
            raise ValueError("max_positions must be between 1 and 1000")
        self._positions = positions
        self._wallets = wallets
        self._balances = balances
        self._quotes = quotes
        self._sol_usd_price = sol_usd_price
        self._coordinator = coordinator
        self._worker = worker
        self._slippage_bps = slippage_bps
        self._max_price_impact_pct = max_price_impact_pct
        self._developer_sell_check = developer_sell_check
        self._max_positions = max_positions

    async def run_once(self, *, now: datetime | None = None) -> AutoProtectMonitorReport:
        positions = await self._positions.list_open(limit=self._max_positions)
        reserved = executed = skipped = 0
        failures: list[str] = []

        for position in positions:
            if not position.auto_protect_enabled or position.pending_action_key is not None:
                skipped += 1
                continue
            try:
                wallet = await self._wallets.get_for_user(position.user_id)
                if (
                    wallet is None
                    or wallet.status != "active"
                    or not wallet.address
                    or not wallet.provider_wallet_id
                ):
                    raise ValueError("No active wallet is attached to this position")

                chain_balance = await self._balances.get_token_balance_raw(
                    wallet.address, position.token_mint
                )
                if chain_balance <= 0:
                    raise ValueError("Finalized token balance is empty or invalid")
                amount = min(chain_balance, int(position.token_amount_raw))
                quote = await self._quotes.get_quote(
                    position.token_mint,
                    WRAPPED_SOL_MINT,
                    amount,
                    self._slippage_bps,
                    wallet.address,
                )
                self._validate_sell_quote(
                    quote, position.token_mint, amount, self._max_price_impact_pct
                )

                sol_price = await self._sol_usd_price.get_sol_usd_price()
                if sol_price <= 0:
                    raise ValueError("SOL/USD price must be greater than zero")
                executable_value_usd = (
                    Decimal(quote.output_amount) / LAMPORTS_PER_SOL
                ) * sol_price

                developer_sell_detected = False
                if self._developer_sell_check is not None:
                    developer_sell_detected = await self._developer_sell_check(
                        position.token_mint
                    )

                action_key = f"ap:{uuid4().hex}"
                decision = await self._coordinator.evaluate_and_reserve(
                    position.position_key,
                    executable_value_usd=executable_value_usd,
                    action_key=action_key,
                    developer_sell_detected=developer_sell_detected,
                    now=now,
                )
                if not decision.reserved:
                    skipped += 1
                    continue

                reserved += 1
                await self._worker.execute_reserved(
                    position_key=position.position_key,
                    action_key=action_key,
                    slippage_bps=self._slippage_bps,
                )
                executed += 1
            except Exception as exc:  # noqa: BLE001 - one bad position must not halt the pass.
                failures.append(f"{position.position_key}: {type(exc).__name__}: {exc}")

        return AutoProtectMonitorReport(
            checked=len(positions),
            reserved=reserved,
            executed=executed,
            skipped=skipped,
            failures=tuple(failures),
        )

    @staticmethod
    def _validate_sell_quote(
        quote: SwapQuote,
        token_mint: str,
        amount: int,
        max_price_impact_pct: Decimal,
    ) -> None:
        if (
            quote.input_mint != token_mint
            or quote.output_mint != WRAPPED_SOL_MINT
            or quote.input_amount != amount
            or quote.output_amount <= 0
            or quote.price_impact_pct < 0
            or quote.price_impact_pct > max_price_impact_pct
        ):
            raise ValueError("Jupiter returned an invalid executable sell quote")
