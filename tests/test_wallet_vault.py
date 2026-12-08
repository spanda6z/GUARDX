import base64
import secrets

import base58
import pytest
from solders.keypair import Keypair

from app.services.wallet_vault import EncryptedWallet, WalletVault


def make_vault() -> WalletVault:
    return WalletVault(base64.b64encode(secrets.token_bytes(32)).decode())


def test_generated_wallet_round_trip():
    vault = make_vault()
    encrypted = vault.generate("telegram-user-1")
    restored = vault.decrypt("telegram-user-1", encrypted)
    assert str(restored.pubkey()) == encrypted.address
    assert encrypted.ciphertext != bytes(restored)


def test_imported_wallet_round_trip():
    vault = make_vault()
    source = Keypair()
    encoded = base58.b58encode(bytes(source)).decode()
    encrypted = vault.import_base58("telegram-user-2", encoded)
    assert encrypted.source == "imported"
    assert str(vault.decrypt("telegram-user-2", encrypted).pubkey()) == str(source.pubkey())


def test_ciphertext_cannot_be_moved_to_another_user():
    vault = make_vault()
    encrypted = vault.generate("telegram-user-1")
    with pytest.raises(ValueError, match="authentication failed"):
        vault.decrypt("telegram-user-2", encrypted)


def test_tampering_is_rejected():
    vault = make_vault()
    encrypted = vault.generate("telegram-user-1")
    changed = EncryptedWallet(
        encrypted.address,
        encrypted.ciphertext[:-1] + bytes([encrypted.ciphertext[-1] ^ 1]),
        encrypted.nonce,
        encrypted.key_version,
        encrypted.source,
    )
    with pytest.raises(ValueError, match="authentication failed"):
        vault.decrypt("telegram-user-1", changed)


def test_bad_encryption_key_is_rejected():
    with pytest.raises(ValueError):
        WalletVault("not-base64")
    with pytest.raises(ValueError, match="32 bytes"):
        WalletVault(base64.b64encode(b"short").decode())


def test_import_rejects_invalid_secret():
    with pytest.raises(ValueError, match="Invalid Solana secret key"):
        make_vault().import_base58("telegram-user-3", "not-a-valid-solana-key")
