"""Privy transaction-signing bridge backed by Solana Keychain.

The Privy SDK signer is resolved per provider wallet ID. This keeps wallet
selection explicit and lets deployments supply the correct authorization
context without placing P-256 keys in GUARDX's general configuration.
"""
from __future__ import annotations

import base64
import binascii
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any


class PrivySigningError(RuntimeError):
    """A Privy wallet could not safely sign the requested transaction."""


@dataclass(frozen=True)
class PrivySignerConfiguration:
    """Validated inputs passed to the configured Privy signer constructor."""

    app_id: str
    app_secret: str = field(repr=False)
    wallet_id: str = ""
    authorization_context: Any = field(default=None, repr=False)


SignerResolver = Callable[[str], Awaitable[Any]]
AddressResolver = Callable[[str], Awaitable[str]]
SignerCreator = Callable[[PrivySignerConfiguration], Awaitable[Any]]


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
        except Exception as exc:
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
        except Exception as exc:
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


AuthorizationContextResolver = Callable[[str], Any]
class SqlPrivySignerFactory:
    """Resolve a Privy signer only for an active wallet persisted by GUARDX.

    Authorization context is injected by the deployment (for example, a
    hardware-backed sign function); it is never loaded from ordinary app config.
    """

    def __init__(
        self,
        wallet_repository: Any,
        app_id: str,
        app_secret: str,
        *,
        authorization_context_resolver: AuthorizationContextResolver | None = None,
        signer_creator: SignerCreator | None = None,
    ) -> None:
        if not app_id or not app_secret:
            raise ValueError("Privy app credentials are required")
        self._wallet_repository = wallet_repository
        self._app_id = app_id
        self._app_secret = app_secret
        self._authorization_context_resolver = authorization_context_resolver
        self._signer_creator = signer_creator or self._create_keychain_signer

    async def _get_active_wallet(self, wallet_id: str) -> Any:
        if not wallet_id:
            raise ValueError("wallet_id is required")
        wallet = await self._wallet_repository.get_by_provider_wallet_id(wallet_id)
        if wallet is None or wallet.status != "active":
            raise PrivySigningError("Privy wallet is not an active persisted GUARDX wallet")
        if wallet.provider_wallet_id != wallet_id or not wallet.address:
            raise PrivySigningError("Persisted wallet identity is incomplete or inconsistent")
        return wallet

    async def resolve_address(self, wallet_id: str) -> str:
        wallet = await self._get_active_wallet(wallet_id)
        return wallet.address

    async def resolve_signer(self, wallet_id: str) -> Any:
        await self._get_active_wallet(wallet_id)
        authorization_context = (
            self._authorization_context_resolver(wallet_id)
            if self._authorization_context_resolver is not None
            else None
        )
        config = PrivySignerConfiguration(
            app_id=self._app_id,
            app_secret=self._app_secret,
            wallet_id=wallet_id,
            authorization_context=authorization_context,
        )
        try:
            return await self._signer_creator(config)
        except Exception as exc:
            raise PrivySigningError("Could not initialize the configured Privy signer") from exc

    def build_transaction_signer(self) -> PrivyKeychainTransactionSigner:
        """Return the signing protocol adapter used by Jupiter execution."""
        return PrivyKeychainTransactionSigner(
            signer_resolver=self.resolve_signer,
            address_resolver=self.resolve_address,
        )

    @staticmethod
    async def _create_keychain_signer(config: PrivySignerConfiguration) -> Any:
        from solana_keychain.privy import PrivySignerConfig, create_privy_signer

        keychain_config = PrivySignerConfig(
            app_id=config.app_id,
            app_secret=config.app_secret,
            wallet_id=config.wallet_id,
            authorization_context=config.authorization_context,
        )
        return await create_privy_signer(keychain_config)
