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
