from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import TradeAction


class SqlTradeRepository:
    """Durable idempotency and transaction state repository."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def reserve(self, action_key: str, user_id: str) -> bool:
        if not action_key or len(action_key) > 128:
            raise ValueError("action_key must contain 1–128 characters")
        if not user_id or len(user_id) > 128:
            raise ValueError("user_id must contain 1–128 characters")
        try:
            async with self._sessions() as session:  # noqa: SIM117
                async with session.begin():
                    session.add(
                        TradeAction(action_key=action_key, user_id=user_id, status="reserved")
                    )
                    await session.flush()
            return True
        except IntegrityError:
            return False

    async def mark_submitted(self, action_key: str, signature: str) -> None:
        await self._update(
            action_key, {"status": "submitted", "signature": signature, "error": None}
        )

    async def mark_confirmed(
        self, action_key: str, signature: str, slot: int | None
    ) -> None:
        await self._update(
            action_key,
            {"status": "confirmed", "signature": signature, "slot": slot, "error": None},
        )

    async def mark_failed(self, action_key: str, reason: str) -> None:
        await self._update(action_key, {"status": "failed", "error": reason[:1000]})

    async def mark_manual_review(self, action_key: str, reason: str) -> None:
        await self._update(
            action_key, {"status": "manual_review", "error": reason[:1000]}
        )

    async def _update(self, action_key: str, values: dict[str, object]) -> None:
        async with self._sessions() as session:  # noqa: SIM117
            async with session.begin():
                result = await session.execute(
                    update(TradeAction)
                    .where(TradeAction.action_key == action_key)
                    .values(**values)
                )
                if result.rowcount != 1:
                    raise LookupError(f"Unknown trade action key: {action_key}")

    async def get_action(self, action_key: str) -> TradeAction | None:
        async with self._sessions() as session:
            result = await session.execute(
                select(TradeAction).where(TradeAction.action_key == action_key)
            )
            return result.scalar_one_or_none()

    async def list_reconcilable(self, limit: int = 100) -> list[TradeAction]:
        """Return unresolved actions in oldest-first order for a single worker."""
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        async with self._sessions() as session:
            result = await session.execute(
                select(TradeAction)
                .where(TradeAction.status.in_(("reserved", "submitted")))
                .order_by(TradeAction.created_at.asc(), TradeAction.id.asc())
                .limit(limit)
            )
            return list(result.scalars().all())
