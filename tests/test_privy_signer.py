import base64
import sys
import types
from types import SimpleNamespace

import pytest

from app.providers.privy_signer import PrivyKeychainTransactionSigner, PrivySigningError


class FakePrivySigner:
    pubkey = "WalletPubKey"

    def __init__(self, complete=True):
        self.complete = complete
        self.calls = []

    async def is_available(self):
        return True

    async def sign_transaction(self, transaction):
        self.calls.append(transaction)
        return SimpleNamespace(
            is_complete=self.complete,
            encoded_transaction=base64.b64encode(b"signed-tx").decode(),
        )


@pytest.fixture
def solders_stub(monkeypatch):
    class FakeVersionedTransaction:
        @classmethod
        def from_bytes(cls, raw):
            if raw != b"unsigned-tx":
                raise ValueError("bad transaction")
            return {"raw": raw}

    package = types.ModuleType("solders")
    transaction_module = types.ModuleType("solders.transaction")
    transaction_module.VersionedTransaction = FakeVersionedTransaction
    package.transaction = transaction_module
    monkeypatch.setitem(sys.modules, "solders", package)
    monkeypatch.setitem(sys.modules, "solders.transaction", transaction_module)


@pytest.mark.asyncio
async def test_privy_bridge_checks_wallet_and_returns_complete_signed_transaction(solders_stub):
    signer = FakePrivySigner()
    bridge = PrivyKeychainTransactionSigner(
        signer_resolver=lambda wallet_id: _return(signer),
        address_resolver=lambda wallet_id: _return("WalletPubKey"),
    )
    encoded = base64.b64encode(b"unsigned-tx").decode()

    signed = await bridge.sign_transaction("privy-wallet-1", encoded)

    assert signed == base64.b64encode(b"signed-tx").decode()
    assert signer.calls == [{"raw": b"unsigned-tx"}]


@pytest.mark.asyncio
async def test_privy_bridge_rejects_signer_for_different_wallet(solders_stub):
    signer = FakePrivySigner()
    signer.pubkey = "WrongWallet"
    bridge = PrivyKeychainTransactionSigner(
        signer_resolver=lambda wallet_id: _return(signer),
        address_resolver=lambda wallet_id: _return("WalletPubKey"),
    )

    with pytest.raises(PrivySigningError, match="does not match"):
        await bridge.sign_transaction("privy-wallet-1", base64.b64encode(b"unsigned-tx").decode())


@pytest.mark.asyncio
async def test_privy_bridge_rejects_partial_signatures(solders_stub):
    signer = FakePrivySigner(complete=False)
    bridge = PrivyKeychainTransactionSigner(
        signer_resolver=lambda wallet_id: _return(signer),
        address_resolver=lambda wallet_id: _return("WalletPubKey"),
    )

    with pytest.raises(PrivySigningError, match="missing signatures"):
        await bridge.sign_transaction("privy-wallet-1", base64.b64encode(b"unsigned-tx").decode())


@pytest.mark.asyncio
async def test_privy_bridge_rejects_invalid_transaction_bytes(solders_stub):
    bridge = PrivyKeychainTransactionSigner(
        signer_resolver=lambda wallet_id: _return(FakePrivySigner()),
        address_resolver=lambda wallet_id: _return("WalletPubKey"),
    )

    with pytest.raises(PrivySigningError, match="decode Solana"):
        await bridge.sign_transaction("privy-wallet-1", base64.b64encode(b"bad").decode())


async def _return(value):
    return value


@pytest.mark.asyncio
async def test_sql_factory_builds_keychain_signer_from_active_persisted_wallet(monkeypatch):
    from app.providers.privy_signer import SqlPrivySignerFactory

    auth_context = object()
    wallet = SimpleNamespace(
        provider_wallet_id="privy-wallet-1", address="WalletPubKey", status="active"
    )

    class WalletRepository:
        async def get_by_provider_wallet_id(self, wallet_id):
            assert wallet_id == "privy-wallet-1"
            return wallet

    class FakeConfig:
        def __init__(self, **kwargs):
            self.values = kwargs

    privy_module = types.ModuleType("solana_keychain.privy")
    privy_module.PrivySignerConfig = FakeConfig
    package = types.ModuleType("solana_keychain")
    package.privy = privy_module
    monkeypatch.setitem(sys.modules, "solana_keychain", package)
    monkeypatch.setitem(sys.modules, "solana_keychain.privy", privy_module)

    received = []

    async def create_signer(config):
        received.append(config)
        return FakePrivySigner()

    privy_module.create_privy_signer = create_signer

    factory = SqlPrivySignerFactory(
        WalletRepository(),
        "app-id",
        "app-secret",
        authorization_context_resolver=lambda wallet_id: auth_context,
    )

    bridge = factory.build_transaction_signer()
    signer = await factory.resolve_signer("privy-wallet-1")

    assert signer.pubkey == "WalletPubKey"
    assert await factory.resolve_address("privy-wallet-1") == "WalletPubKey"
    assert received[0].values == {
        "app_id": "app-id",
        "app_secret": "app-secret",
        "wallet_id": "privy-wallet-1",
        "authorization_context": auth_context,
    }
    assert isinstance(bridge, PrivyKeychainTransactionSigner)


@pytest.mark.asyncio
async def test_sql_factory_refuses_wallet_not_active_in_database():
    from app.providers.privy_signer import SqlPrivySignerFactory

    class WalletRepository:
        async def get_by_provider_wallet_id(self, wallet_id):
            return SimpleNamespace(
                provider_wallet_id=wallet_id, address="WalletPubKey", status="manual_review"
            )

    factory = SqlPrivySignerFactory(
        WalletRepository(),
        "app-id",
        "app-secret",
        signer_creator=lambda config: _return(FakePrivySigner()),
    )

    with pytest.raises(PrivySigningError, match="not an active persisted"):
        await factory.resolve_signer("privy-wallet-1")
