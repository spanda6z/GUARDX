"""Authenticated encryption for GUARDX-managed Solana wallet secrets."""
from __future__ import annotations

import base64
import binascii
import secrets
from dataclasses import dataclass

import base58
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from solders.keypair import Keypair


@dataclass(frozen=True)
class EncryptedWallet:
    address: str
    ciphertext: bytes
    nonce: bytes
    key_version: int
    source: str


class WalletVault:
    """Generate/import Solana keypairs and protect them with AES-256-GCM."""

    KEY_VERSION = 1
    NONCE_BYTES = 12

    def __init__(self, encoded_key: str) -> None:
        if not encoded_key:
            raise ValueError("WALLET_ENCRYPTION_KEY is required")
        try:
            key = base64.b64decode(encoded_key, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("WALLET_ENCRYPTION_KEY must be valid base64") from exc
        if len(key) != 32:
            raise ValueError("WALLET_ENCRYPTION_KEY must decode to exactly 32 bytes")
        self._cipher = AESGCM(key)

    @staticmethod
    def _aad(user_id: str, address: str, version: int) -> bytes:
        if not user_id or len(user_id) > 128:
            raise ValueError("user_id must contain 1-128 characters")
        return f"GUARDX|wallet|{version}|{user_id}|{address}".encode()

    def _seal(self, user_id: str, keypair: Keypair, source: str) -> EncryptedWallet:
        address = str(keypair.pubkey())
        nonce = secrets.token_bytes(self.NONCE_BYTES)
        ciphertext = self._cipher.encrypt(
            nonce, bytes(keypair), self._aad(user_id, address, self.KEY_VERSION)
        )
        return EncryptedWallet(address, ciphertext, nonce, self.KEY_VERSION, source)

    def generate(self, user_id: str) -> EncryptedWallet:
        return self._seal(user_id, Keypair(), "generated")

    def import_base58(self, user_id: str, secret_key: str) -> EncryptedWallet:
        """Import a base58 64-byte Solana secret key from a trusted channel only."""
        if not secret_key or len(secret_key) > 256:
            raise ValueError("Invalid Solana secret key")
        try:
            raw = base58.b58decode(secret_key)
            if len(raw) != 64:
                raise ValueError("Invalid Solana secret key length")
            keypair = Keypair.from_bytes(raw)
        except (ValueError, TypeError) as exc:
            raise ValueError("Invalid Solana secret key") from exc
        return self._seal(user_id, keypair, "imported")

    def decrypt(self, user_id: str, wallet: EncryptedWallet) -> Keypair:
        if wallet.key_version != self.KEY_VERSION:
            raise ValueError("Unsupported wallet encryption version")
        try:
            plaintext = self._cipher.decrypt(
                wallet.nonce,
                wallet.ciphertext,
                self._aad(user_id, wallet.address, wallet.key_version),
            )
            keypair = Keypair.from_bytes(plaintext)
        except (InvalidTag, ValueError, TypeError) as exc:
            raise ValueError("Wallet secret authentication failed") from exc
        if str(keypair.pubkey()) != wallet.address:
            raise ValueError("Decrypted wallet address does not match stored address")
        return keypair
