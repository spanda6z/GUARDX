"""Signs Jupiter transactions using a GUARDX-encrypted per-user Solana key."""
from __future__ import annotations

import base64
import binascii

from solders.message import to_bytes_versioned
from solders.transaction import VersionedTransaction

from app.db.wallet_repository import SqlWalletRepository
from app.services.wallet_vault import EncryptedWallet, WalletVault


class WalletSigningError(RuntimeError):
    """A wallet could not safely authorize the requested transaction."""


class LocalWalletTransactionSigner:
    """Decrypt only inside this signing call; never return or log secret material."""

    def __init__(self, repository: SqlWalletRepository, vault: WalletVault) -> None:
        self._repository = repository
        self._vault = vault

    async def sign_transaction(self, wallet_id: str, transaction_base64: str) -> str:
        if not wallet_id or not transaction_base64:
            raise ValueError("wallet_id and transaction are required")
        record = await self._repository.get_for_user(wallet_id)
        if (
            record is None
            or record.status != "active"
            or not record.address
            or not record.encrypted_private_key
            or not record.encryption_nonce
            or record.key_version is None
        ):
            raise WalletSigningError("Active encrypted GUARDX wallet not found")

        encrypted = EncryptedWallet(
            address=record.address,
            ciphertext=record.encrypted_private_key,
            nonce=record.encryption_nonce,
            key_version=record.key_version,
            source=record.wallet_source or "generated",
        )
        keypair = self._vault.decrypt(wallet_id, encrypted)
        try:
            raw = base64.b64decode(transaction_base64, validate=True)
            transaction = VersionedTransaction.from_bytes(raw)
            message = transaction.message
            signer_count = message.header.num_required_signatures
            signer_keys = list(message.account_keys[:signer_count])
            if keypair.pubkey() not in signer_keys:
                raise WalletSigningError("GUARDX wallet is not a required transaction signer")
            signatures = list(transaction.signatures)
            signer_index = signer_keys.index(keypair.pubkey())
            signatures[signer_index] = keypair.sign_message(to_bytes_versioned(message))
            signed = VersionedTransaction.populate(message, signatures)
            return base64.b64encode(bytes(signed)).decode("ascii")
        except WalletSigningError:
            raise
        except (binascii.Error, ValueError, TypeError, IndexError) as exc:
            raise WalletSigningError("Transaction could not be safely decoded or signed") from exc
