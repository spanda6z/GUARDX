import base64
import secrets
from types import SimpleNamespace

import base58
from solders.hash import Hash
from solders.keypair import Keypair
from solders.message import Message
from solders.signature import Signature
from solders.transaction import VersionedTransaction

from app.services.local_wallet_signer import LocalWalletTransactionSigner
from app.services.wallet_vault import WalletVault


class FakeWalletRepository:
    def __init__(self, record):
        self.record = record

    async def get_for_user(self, user_id):
        return self.record


def make_vault():
    import base64 as b64
    return WalletVault(b64.b64encode(secrets.token_bytes(32)).decode())


async def test_signer_signs_only_with_wallet_bound_to_telegram_user():
    vault = make_vault()
    encrypted = vault.generate("telegram-123")
    record = SimpleNamespace(
        status="active",
        address=encrypted.address,
        encrypted_private_key=encrypted.ciphertext,
        encryption_nonce=encrypted.nonce,
        key_version=encrypted.key_version,
        wallet_source=encrypted.source,
    )
    signer = LocalWalletTransactionSigner(FakeWalletRepository(record), vault)

    keypair = vault.decrypt("telegram-123", encrypted)
    message = Message.new_with_blockhash([], keypair.pubkey(), Hash.default())
    unsigned = VersionedTransaction.populate(message, [Signature.default()])
    encoded = base64.b64encode(bytes(unsigned)).decode("ascii")

    signed_encoded = await signer.sign_transaction("telegram-123", encoded)
    signed = VersionedTransaction.from_bytes(base64.b64decode(signed_encoded))

    assert signed.message == message
    assert signed.signatures[0] != Signature.default()


async def test_signer_rejects_wallet_not_required_by_transaction():
    vault = make_vault()
    encrypted = vault.generate("telegram-456")
    record = SimpleNamespace(
        status="active",
        address=encrypted.address,
        encrypted_private_key=encrypted.ciphertext,
        encryption_nonce=encrypted.nonce,
        key_version=encrypted.key_version,
        wallet_source=encrypted.source,
    )
    signer = LocalWalletTransactionSigner(FakeWalletRepository(record), vault)

    unrelated = Keypair()
    message = Message.new_with_blockhash([], unrelated.pubkey(), Hash.default())
    unsigned = VersionedTransaction.populate(message, [Signature.default()])
    encoded = base64.b64encode(bytes(unsigned)).decode("ascii")

    try:
        await signer.sign_transaction("telegram-456", encoded)
    except Exception as exc:
        assert "not a required transaction signer" in str(exc)
    else:
        raise AssertionError("signer accepted an unrelated transaction")
