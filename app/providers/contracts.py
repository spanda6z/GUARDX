"""Provider contracts. Concrete Privy/Jupiter/RPC adapters are intentionally separate.

No signing key material belongs in this application or its logs.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol


@dataclass(frozen=True)
class Wallet:
    address: str
    provider_wallet_id: str


@dataclass(frozen=True)
class SwapQuote:
    input_mint: str
    output_mint: str
    input_amount: int
    output_amount: int
    price_impact_pct: Decimal
    route_payload: dict[str, object]


@dataclass(frozen=True)
class SubmittedTransaction:
    signature: str


@dataclass(frozen=True)
class TransactionStatus:
    confirmed: bool
    failed: bool
    slot: int | None = None
    error: str | None = None


class WalletProvider(Protocol):
    async def create_wallet(self, user_id: str) -> Wallet: ...
    async def get_sol_balance_lamports(self, address: str) -> int: ...


class SwapProvider(Protocol):
    async def get_quote(
        self, input_mint: str, output_mint: str, amount: int, slippage_bps: int,
        taker_address: str,
    ) -> SwapQuote: ...
    async def submit_swap(
        self, wallet_id: str, quote: SwapQuote
    ) -> SubmittedTransaction: ...


class WalletTransactionSigner(Protocol):
    async def sign_transaction(self, wallet_id: str, transaction_base64: str) -> str: ...


class ChainProvider(Protocol):
    async def get_transaction_status(self, signature: str) -> TransactionStatus: ...
