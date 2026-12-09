"""Guarded trade orchestration; requires injected, independently tested providers."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, Protocol

from app.providers.contracts import ChainProvider, SwapProvider, SwapQuote


class TradeRejected(ValueError):
    """A trade failed a local safety or policy check."""


class TradeRepository(Protocol):
    async def reserve(self, action_key: str, user_id: str) -> bool:
        """Atomically reserve an action key; False means it was already used."""
        ...

    async def mark_submitted(self, action_key: str, signature: str) -> None: ...
    async def mark_confirmed(self, action_key: str, signature: str, slot: int | None) -> None: ...
    async def mark_failed(self, action_key: str, reason: str) -> None: ...


@dataclass(frozen=True)
class TradePolicy:
    trading_paused: bool = True
    mainnet_enabled: bool = False
    max_input_amount: int = 0
    max_slippage_bps: int = 100
    max_price_impact_pct: Decimal = Decimal(3)
    max_quote_deviation_pct: Decimal = Decimal("2")


@dataclass(frozen=True)
class TradeRequest:
    user_id: str
    wallet_id: str
    wallet_address: str
    input_mint: str
    output_mint: str
    input_amount: int
    slippage_bps: int
    action_key: str
    side: Literal["buy", "sell"] = "buy"
    quoted_output_amount: int | None = None
    user_confirmed: bool = False


@dataclass(frozen=True)
class TradeResult:
    signature: str
    confirmed: bool
    slot: int | None


class TradeExecutor:
    def __init__(
        self,
        swaps: SwapProvider,
        chain: ChainProvider,
        repository: TradeRepository,
        policy: TradePolicy,
    ) -> None:
        self._swaps = swaps
        self._chain = chain
        self._repository = repository
        self._policy = policy

    async def execute(self, request: TradeRequest) -> TradeResult:
        self._validate_request(request)
        if not await self._repository.reserve(request.action_key, request.user_id):
            raise TradeRejected("This action has already been processed.")

        submission_started = False
        try:
            quote = await self._swaps.get_quote(
                request.input_mint,
                request.output_mint,
                request.input_amount,
                request.slippage_bps,
                request.wallet_address,
            )
            self._validate_quote(quote, request)
            submission_started = True
            submitted = await self._swaps.submit_swap(request.wallet_id, quote)
            await self._repository.mark_submitted(request.action_key, submitted.signature)
            status = await self._chain.get_transaction_status(submitted.signature)
            if status.failed:
                await self._repository.mark_failed(
                    request.action_key, status.error or "On-chain transaction failed"
                )
                raise TradeRejected("The submitted transaction failed on-chain.")
            if not status.confirmed:
                # Keep the reservation: reconciliation must check this signature before retry.
                raise TradeRejected(
                    f"Transaction {submitted.signature} is pending confirmation; do not retry."
                )
            await self._repository.mark_confirmed(
                request.action_key, submitted.signature, status.slot
            )
            return TradeResult(submitted.signature, True, status.slot)
        except TradeRejected:
            if not submission_started:
                await self._repository.mark_failed(request.action_key, "Trade rejected before submission")
            raise
        except Exception:
            if not submission_started:
                await self._repository.mark_failed(request.action_key, "Trade preparation failed before submission")
            # Once submission starts, retain the reservation for reconciliation. The
            # provider result may be ambiguous and a blind retry could double-spend.
            raise

    def _validate_request(self, request: TradeRequest) -> None:
        if self._policy.trading_paused or not self._policy.mainnet_enabled:
            raise TradeRejected("Trading is disabled by the safety policy.")
        if not request.user_confirmed:
            raise TradeRejected("Explicit user confirmation is required.")
        if (
            not request.user_id
            or not request.wallet_id
            or not request.wallet_address
            or not request.action_key
        ):
            raise TradeRejected("Missing user, wallet, or idempotency identifier.")
        if request.side not in {"buy", "sell"}:
            raise TradeRejected("Unsupported trade side.")
        if request.input_amount <= 0:
            raise TradeRejected("Trade amount must be greater than zero.")
        if request.side == "buy" and request.input_amount > self._policy.max_input_amount:
            raise TradeRejected("Buy amount is outside the configured limit.")
        if not 1 <= request.slippage_bps <= self._policy.max_slippage_bps:
            raise TradeRejected("Slippage exceeds the configured limit.")
        if not Decimal(0) <= self._policy.max_quote_deviation_pct < Decimal(100):
            raise TradeRejected("Quote deviation policy is invalid.")
        if request.quoted_output_amount is not None and request.quoted_output_amount <= 0:
            raise TradeRejected("The reviewed quote output is invalid.")
        if not request.input_mint or not request.output_mint:
            raise TradeRejected("Both token mints are required.")
        if request.input_mint == request.output_mint:
            raise TradeRejected("Input and output tokens must differ.")

    def _validate_quote(self, quote: SwapQuote, request: TradeRequest) -> None:
        if (
            quote.input_mint != request.input_mint
            or quote.output_mint != request.output_mint
            or quote.input_amount != request.input_amount
            or quote.output_amount <= 0
        ):
            raise TradeRejected("Quote does not match the confirmed trade request.")
        if quote.price_impact_pct < 0 or quote.price_impact_pct > self._policy.max_price_impact_pct:
            raise TradeRejected("Quote price impact exceeds the configured limit.")
        if request.quoted_output_amount is not None:
            floor = Decimal(request.quoted_output_amount) * (
                Decimal(1) - self._policy.max_quote_deviation_pct / Decimal(100)
            )
            if Decimal(quote.output_amount) < floor:
                raise TradeRejected("Fresh quote is materially worse than the reviewed quote.")
