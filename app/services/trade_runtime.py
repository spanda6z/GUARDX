"""Composition root for the guarded Jupiter/Privy trade path.

Constructing this runtime does not enable trading. The supplied policy is
checked by TradeExecutor on every request; its default remains paused.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.trade_repository import SqlTradeRepository
from app.db.wallet_repository import SqlWalletRepository
from app.providers.contracts import ChainProvider
from app.providers.jupiter_swap import JupiterV2SwapProvider
from app.providers.privy_signer import SignerCreator, SqlPrivySignerFactory
from app.providers.solana_rpc import SolanaRpcProvider
from app.services.trading import TradeExecutor, TradePolicy


AuthorizationContextResolver = Callable[[str], Any]


@dataclass
class TradeRuntime:
    """Ready-to-inject trade services with an explicit resource lifecycle."""

    executor: TradeExecutor
    swaps: JupiterV2SwapProvider
    signer_factory: SqlPrivySignerFactory

    async def close(self) -> None:
        await self.swaps.close()


def build_trade_runtime(
    sessions: async_sessionmaker[AsyncSession],
    *,
    privy_app_id: str,
    privy_app_secret: str,
    rpc_url: str,
    policy: TradePolicy | None = None,
    jupiter_api_key: str = "",
    authorization_context_resolver: AuthorizationContextResolver | None = None,
    chain_provider: ChainProvider | None = None,
    jupiter_http_client: httpx.AsyncClient | None = None,
    signer_creator: SignerCreator | None = None,
) -> TradeRuntime:
    """Wire SQL persistence, persisted-wallet Privy signing, Jupiter and Solana RPC.

    Callers must deliberately supply live-enabling policy values. The default
    TradePolicy keeps trading paused and mainnet execution disabled.
    """
    wallet_repository = SqlWalletRepository(sessions)
    signer_factory = SqlPrivySignerFactory(
        wallet_repository,
        privy_app_id,
        privy_app_secret,
        authorization_context_resolver=authorization_context_resolver,
        signer_creator=signer_creator,
    )
    swaps = JupiterV2SwapProvider(
        signer=signer_factory.build_transaction_signer(),
        api_key=jupiter_api_key,
        client=jupiter_http_client,
    )
    chain = chain_provider or SolanaRpcProvider(rpc_url)
    repository = SqlTradeRepository(sessions)
    executor = TradeExecutor(
        swaps=swaps,
        chain=chain,
        repository=repository,
        policy=policy or TradePolicy(),
    )
    return TradeRuntime(
        executor=executor,
        swaps=swaps,
        signer_factory=signer_factory,
    )
