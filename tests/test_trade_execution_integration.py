import base64
import sys
import types
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.models import Base
from app.db.trade_repository import SqlTradeRepository
from app.db.wallet_repository import SqlWalletRepository
from app.providers.contracts import TransactionStatus, Wallet
from app.services.trade_runtime import build_trade_runtime
from app.services.trading import TradePolicy, TradeRejected, TradeRequest

UNSIGNED = base64.b64encode(b"unsigned-transaction").decode()
SIGNED = base64.b64encode(b"signed-transaction").decode()


class FakePrivySigner:
    pubkey = "WalletPubKey"

    def __init__(self):
        self.signed = []

    async def is_available(self):
        return True

    async def sign_transaction(self, transaction):
        self.signed.append(transaction)
        return SimpleNamespace(is_complete=True, encoded_transaction=SIGNED)


class FinalizedChain:
    async def get_transaction_status(self, signature):
        assert signature == "mainnet-signature-mock"
        return TransactionStatus(confirmed=True, failed=False, slot=987)


@pytest.fixture
def solders_stub(monkeypatch):
    class FakeVersionedTransaction:
        @classmethod
        def from_bytes(cls, raw):
            if raw != b"unsigned-transaction":
                raise ValueError("invalid test transaction")
            return {"raw": raw}

    package = types.ModuleType("solders")
    transaction_module = types.ModuleType("solders.transaction")
    transaction_module.VersionedTransaction = FakeVersionedTransaction
    package.transaction = transaction_module
    monkeypatch.setitem(sys.modules, "solders", package)
    monkeypatch.setitem(sys.modules, "solders.transaction", transaction_module)


@pytest.mark.asyncio
async def test_persisted_privy_wallet_jupiter_execution_and_finalized_settlement(
    solders_stub,
):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    wallets = SqlWalletRepository(sessions)
    assert await wallets.reserve_for_user("telegram-user-1")
    await wallets.attach_provider_wallet(
        "telegram-user-1",
        Wallet(address="WalletPubKey", provider_wallet_id="privy-wallet-1"),
    )

    calls = []

    async def jupiter_handler(request):
        calls.append(request)
        if request.method == "GET":
            assert request.url.path == "/swap/v2/order"
            assert request.url.params["taker"] == "WalletPubKey"
            return httpx.Response(
                200,
                json={
                    "inAmount": "1000",
                    "outAmount": "950",
                    "priceImpactPct": "0.01",
                    "transaction": UNSIGNED,
                    "requestId": "mock-order-123",
                },
            )
        assert request.url.path == "/swap/v2/execute"
        assert request.read()
        return httpx.Response(
            200,
            json={"status": "Success", "signature": "mainnet-signature-mock"},
        )

    http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(jupiter_handler)
    )
    fake_signer = FakePrivySigner()
    signer_configs = []

    async def signer_creator(config):
        signer_configs.append(config)
        return fake_signer

    runtime = build_trade_runtime(
        sessions,
        privy_app_id="test-app-id",
        privy_app_secret="test-app-secret",
        rpc_url="https://rpc.invalid",
        policy=TradePolicy(
            trading_paused=False,
            mainnet_enabled=True,
            max_input_amount=2000,
            max_slippage_bps=100,
            max_price_impact_pct=Decimal(3),
        ),
        chain_provider=FinalizedChain(),
        jupiter_http_client=http_client,
        signer_creator=signer_creator,
    )

    request = TradeRequest(
        user_id="telegram-user-1",
        wallet_id="privy-wallet-1",
        wallet_address="WalletPubKey",
        input_mint="So11111111111111111111111111111111111111112",
        output_mint="TokenMint",
        input_amount=1000,
        slippage_bps=50,
        action_key="telegram-user-1:callback-123",
        user_confirmed=True,
    )

    try:
        result = await runtime.executor.execute(request)
        action = await SqlTradeRepository(sessions).get_action(request.action_key)

        assert result.confirmed is True
        assert result.signature == "mainnet-signature-mock"
        assert len(calls) == 2
        assert signer_configs[0].wallet_id == "privy-wallet-1"
        assert fake_signer.signed == [{"raw": b"unsigned-transaction"}]
        assert action is not None
        assert action.status == "confirmed"
        assert action.signature == "mainnet-signature-mock"
        assert action.slot == 987
    finally:
        await runtime.close()
        await http_client.aclose()
        await engine.dispose()



@pytest.mark.asyncio
async def test_trade_runtime_defaults_to_paused_without_requesting_a_quote():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    calls = []

    async def handler(request):
        calls.append(request)
        return httpx.Response(500)

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    runtime = build_trade_runtime(
        sessions,
        privy_app_id="test-app-id",
        privy_app_secret="test-app-secret",
        rpc_url="https://rpc.invalid",
        chain_provider=FinalizedChain(),
        jupiter_http_client=http_client,
    )
    request = TradeRequest(
        user_id="telegram-user-1",
        wallet_id="privy-wallet-1",
        wallet_address="WalletPubKey",
        input_mint="So11111111111111111111111111111111111111112",
        output_mint="TokenMint",
        input_amount=1000,
        slippage_bps=50,
        action_key="paused-default-action",
        user_confirmed=True,
    )

    try:
        with pytest.raises(TradeRejected, match="disabled"):
            await runtime.executor.execute(request)
        assert calls == []
    finally:
        await runtime.close()
        await http_client.aclose()
        await engine.dispose()
