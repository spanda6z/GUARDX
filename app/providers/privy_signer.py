"""Privy transaction-signing bridge backed by Solana Keychain.

The Privy SDK signer is resolved per provider wallet ID. This keeps wallet
selection explicit and lets deployments supply the correct authorization
context without placing P-256 keys in GUARDX's general configuration.
"""
from __future__ import annotations

import base64
import binascii
from collections.abc import Awaitable, Callable
from typing import Any

from app.providers.jupiter_swap import JupiterApiError


class PrivySigningError(RuntimeError):
    """A Privy wallet could not safely sign the requested transaction."""


SignerResolver = Callable[[str], Awaitable[Any]]
AddressResolver = Callable[[str], Awaitable[str]]


class PrivyKeychainTransactionSigner:
    """Adapt Solana Keychain's Privy signer to GUARDX's signing protocol."""

    def __init__(
        self,
        signer_resolver: SignerResolver,
        address_resolver: AddressResolver,
    ) -> None:
        self._signer_resolver = signer_resolver
        self._address_resolver = address_resolver

    async def sign_transaction(self, wallet_id: str, transaction_base64: str) -> str:
        if not wallet_id:
            raise ValueError("wallet_id is required")
        try:
            raw_transaction = base64.b64decode(transaction_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise PrivySigningError("Unsigned transaction is not valid base64") from exc
        if not raw_transaction:
            raise PrivySigningError("Unsigned transaction is empty")

        try:
            from solders.transaction import VersionedTransaction

            transaction = VersionedTransaction.from_bytes(raw_transaction)
        except (ImportError, ValueError, TypeError) as exc:
            raise PrivySigningError("Could not decode Solana versioned transaction") from exc

        signer = await self._signer_resolver(wallet_id)
        expected_address = await self._address_resolver(wallet_id)
        if not expected_address:
            raise PrivySigningError("Wallet address is not configured")
        signer_address = str(getattr(signer, "pubkey", ""))
        if signer_address != expected_address:
            raise PrivySigningError("Privy signer public key does not match the reserved wallet")

        is_available = getattr(signer, "is_available", None)
        if callable(is_available) and not await is_available():
            raise PrivySigningError("Privy signer is not available")

        try:
            signed = await signer.sign_transaction(transaction)
        except Exception as exc:  # noqa: BLE001 - provider errors must not expose secrets upstream.
            raise PrivySigningError("Privy transaction signing failed") from exc

        if not getattr(signed, "is_complete", False):
            raise PrivySigningError("Privy returned a transaction with missing signatures")
        encoded = getattr(signed, "encoded_transaction", None)
        if not isinstance(encoded, str) or not encoded:
            raise PrivySigningError("Privy signer returned no encoded transaction")
        try:
            if not base64.b64decode(encoded, validate=True):
                raise ValueError("empty signed transaction")
        except (binascii.Error, ValueError) as exc:
            raise PrivySigningError("Privy signer returned invalid transaction encoding") from exc
        return encoded
