from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import WalletAccount
from app.providers.contracts import Wallet
from app.services.wallet_vault import EncryptedWallet


class SqlWalletRepository:
    """Enforces one wallet reservation per Telegram user."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def reserve_for_user(self, user_id: str) -> bool:
        if not user_id or len(user_id) > 128:
            raise ValueError("user_id must contain 1-128 characters")
        try:
            async with self._sessions() as session:
                async with session.begin():
                    session.add(WalletAccount(user_id=user_id, status="provisioning"))
                    await session.flush()
            return True
        except IntegrityError:
            return False

    async def attach_provider_wallet(self, user_id: str, wallet: Wallet) -> None:
        async with self._sessions() as session:
            async with session.begin():
                result = await session.execute(
                    update(WalletAccount)
                    .where(WalletAccount.user_id == user_id, WalletAccount.status == "provisioning")
                    .values(
                        provider_wallet_id=wallet.provider_wallet_id,
                        address=wallet.address,
                        status="active",
                        error=None,
                    )
                )
                if result.rowcount != 1:
                    raise LookupError("No provisioning wallet reservation for user")

    async def attach_encrypted_wallet(self, user_id: str, wallet: EncryptedWallet) -> None:
        if wallet.source not in {"generated", "imported"}:
            raise ValueError("Unsupported wallet source")
        async with self._sessions() as session:
            async with session.begin():
                result = await session.execute(
                    update(WalletAccount)
                    .where(WalletAccount.user_id == user_id, WalletAccount.status == "provisioning")
                    .values(
                        provider_wallet_id=None,
                        address=wallet.address,
                        encrypted_private_key=wallet.ciphertext,
                        encryption_nonce=wallet.nonce,
                        key_version=wallet.key_version,
                        wallet_source=wallet.source,
                        status="active",
                        error=None,
                    )
                )
                if result.rowcount != 1:
                    raise LookupError("No provisioning wallet reservation for user")

    async def mark_provisioning_error(self, user_id: str, reason: str) -> None:
        async with self._sessions() as session:
            async with session.begin():
                result = await session.execute(
                    update(WalletAccount)
                    .where(WalletAccount.user_id == user_id)
                    .values(status="manual_review", error=reason[:1000])
                )
                if result.rowcount != 1:
                    raise LookupError("No wallet reservation for user")

    async def get_for_user(self, user_id: str) -> WalletAccount | None:
        async with self._sessions() as session:
            result = await session.execute(
                select(WalletAccount).where(WalletAccount.user_id == user_id)
            )
            return result.scalar_one_or_none()

    async def get_by_provider_wallet_id(self, wallet_id: str) -> WalletAccount | None:
        async with self._sessions() as session:
            result = await session.execute(
                select(WalletAccount).where(WalletAccount.provider_wallet_id == wallet_id)
            )
            return result.scalar_one_or_none()
