from datetime import datetime
from decimal import Decimal

from sqlalchemy import case, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import AutoProtectExitEvent, Position


class SqlPositionRepository:
    """Durable position and Auto-Protect state storage."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def create_position(
        self,
        *,
        position_key: str,
        user_id: str,
        token_mint: str,
        token_amount_raw: str,
        cost_basis_usd: Decimal,
        opened_at: datetime | None = None,
    ) -> bool:
        if not position_key or len(position_key) > 128:
            raise ValueError("position_key must contain 1–128 characters")
        if not user_id or len(user_id) > 128:
            raise ValueError("user_id must contain 1–128 characters")
        if not token_mint or len(token_mint) > 64:
            raise ValueError("token_mint must contain 1–64 characters")
        if not token_amount_raw.isdigit() or int(token_amount_raw) <= 0:
            raise ValueError("token_amount_raw must be a positive integer string")
        if cost_basis_usd <= 0:
            raise ValueError("cost_basis_usd must be greater than zero")
        try:
            async with self._sessions() as session, session.begin():
                values = {
                    "position_key": position_key,
                    "user_id": user_id,
                    "token_mint": token_mint,
                    "token_amount_raw": token_amount_raw,
                    "cost_basis_usd": cost_basis_usd,
                    "peak_value_usd": Decimal(0),
                    "status": "open",
                }
                if opened_at is not None:
                    values["opened_at"] = opened_at
                session.add(Position(**values))
                await session.flush()
            return True
        except IntegrityError:
            return False

    async def get(self, position_key: str) -> Position | None:
        async with self._sessions() as session:
            result = await session.execute(
                select(Position).where(Position.position_key == position_key)
            )
            return result.scalar_one_or_none()

    async def list_open(
        self, *, user_id: str | None = None, limit: int = 100
    ) -> list[Position]:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        statement = select(Position).where(Position.status == "open")
        if user_id is not None:
            statement = statement.where(Position.user_id == user_id)
        statement = statement.order_by(
            Position.opened_at.asc(), Position.id.asc()
        ).limit(limit)
        async with self._sessions() as session:
            result = await session.execute(statement)
            return list(result.scalars().all())

    async def set_auto_protect(self, position_key: str, enabled: bool) -> None:
        await self._update(position_key, {"auto_protect_enabled": enabled})

    async def update_executable_peak(
        self, position_key: str, value_usd: Decimal
    ) -> None:
        if value_usd < 0:
            raise ValueError("value_usd cannot be negative")
        await self._update(
            position_key,
            {
                "peak_value_usd": case(
                    (Position.peak_value_usd < value_usd, value_usd),
                    else_=Position.peak_value_usd,
                )
            },
        )

    async def reserve_exit(
        self,
        position_key: str,
        action_key: str,
        *,
        action: str,
        sell_fraction: Decimal,
    ) -> bool:
        if not action_key or len(action_key) > 128:
            raise ValueError("action_key must contain 1–128 characters")
        if not action or len(action) > 32:
            raise ValueError("action must contain 1–32 characters")
        if not Decimal(0) < sell_fraction <= Decimal(1):
            raise ValueError("sell_fraction must be greater than zero and at most one")
        async with self._sessions() as session, session.begin():
            result = await session.execute(
                update(Position)
                .where(
                    Position.position_key == position_key,
                    Position.status == "open",
                    Position.pending_action_key.is_(None),
                    Position.auto_protect_enabled.is_(True),
                )
                .values(
                    pending_action_key=action_key,
                    pending_action=action,
                    pending_sell_fraction=sell_fraction,
                )
            )
            return result.rowcount == 1

    async def release_failed_exit(self, position_key: str, action_key: str) -> None:
        """Release a position lock only after the owning transaction is confirmed failed.

        This deliberately does not change token amounts, cost basis, or peak value.
        A pending/unknown transaction must remain locked for reconciliation.
        """
        if not action_key or len(action_key) > 128:
            raise ValueError("action_key must contain 1–128 characters")
        async with self._sessions() as session, session.begin():
            result = await session.execute(
                update(Position)
                .where(
                    Position.position_key == position_key,
                    Position.status == "open",
                    Position.pending_action_key == action_key,
                )
                .values(
                    pending_action_key=None,
                    pending_action=None,
                    pending_sell_fraction=None,
                )
            )
            if result.rowcount != 1:
                exists = await session.scalar(
                    select(Position.id).where(Position.position_key == position_key)
                )
                if exists is None:
                    raise LookupError(f"Unknown position: {position_key}")
                raise RuntimeError(
                    "Cannot release Auto-Protect reservation: action key does not own it"
                )

    async def settle_reserved_exit(
        self,
        position_key: str,
        action_key: str,
        *,
        remaining_amount_raw: str,
        closed: bool,
        initials_recovered: bool = False,
        signature: str,
        sold_amount_raw: str,
        confirmed_slot: int | None = None,
    ) -> None:
        """Atomically settle a reserved exit and append its immutable audit event."""
        if not action_key or len(action_key) > 128:
            raise ValueError("action_key must contain 1–128 characters")
        if not remaining_amount_raw.isdigit():
            raise ValueError("remaining_amount_raw must be a non-negative integer string")
        if not sold_amount_raw.isdigit() or int(sold_amount_raw) <= 0:
            raise ValueError("sold_amount_raw must be a positive integer string")
        if not signature or len(signature) > 128:
            raise ValueError("signature must contain 1–128 characters")
        if confirmed_slot is not None and confirmed_slot < 0:
            raise ValueError("confirmed_slot cannot be negative")
        values: dict[str, object] = {
            "token_amount_raw": remaining_amount_raw,
            "peak_value_usd": Decimal(0),
            "status": "closed" if closed else "open",
            "pending_action_key": None,
            "pending_action": None,
            "pending_sell_fraction": None,
        }
        if initials_recovered:
            values["initials_recovered"] = True
        async with self._sessions() as session, session.begin():
            position = await session.scalar(
                select(Position).where(
                    Position.position_key == position_key,
                    Position.status == "open",
                    Position.pending_action_key == action_key,
                )
            )
            if (
                position is None
                or position.pending_action is None
                or position.pending_sell_fraction is None
            ):
                raise LookupError("Position exit reservation is missing or no longer owned")
            reserved_action = position.pending_action
            reserved_fraction = position.pending_sell_fraction
            if closed != (int(remaining_amount_raw) == 0):
                raise ValueError("closed must match whether the remaining token balance is zero")
            original_amount = int(position.token_amount_raw)
            if int(sold_amount_raw) + int(remaining_amount_raw) != original_amount:
                raise ValueError(
                    "sold and remaining token amounts must conserve the pre-exit position balance"
                )
            if initials_recovered and reserved_action != "recover_initials":
                raise ValueError(
                    "initials_recovered can only be set by a recover_initials exit"
                )
            result = await session.execute(
                update(Position)
                .where(
                    Position.position_key == position_key,
                    Position.status == "open",
                    Position.pending_action_key == action_key,
                )
                .values(**values)
            )
            if result.rowcount != 1:
                raise LookupError("Position exit reservation is missing or no longer owned")
            session.add(
                AutoProtectExitEvent(
                    action_key=action_key,
                    position_key=position_key,
                    user_id=position.user_id,
                    action=reserved_action,
                    sell_fraction=reserved_fraction,
                    signature=signature,
                    sold_amount_raw=sold_amount_raw,
                    remaining_amount_raw=remaining_amount_raw,
                    confirmed_slot=confirmed_slot,
                )
            )

    async def list_exit_events(self, position_key: str) -> list[AutoProtectExitEvent]:
        async with self._sessions() as session:
            result = await session.execute(
                select(AutoProtectExitEvent)
                .where(AutoProtectExitEvent.position_key == position_key)
                .order_by(AutoProtectExitEvent.created_at.asc(), AutoProtectExitEvent.id.asc())
            )
            return list(result.scalars().all())

    async def clear_pending_for_manual_trade(
        self, position_key: str, *, remaining_amount_raw: str, closed: bool
    ) -> None:
        """Apply a verified manual-trade balance only when no automated exit owns the position.

        A manual sell must never erase an in-flight Auto-Protect reservation:
        doing so could allow a second worker to submit against a stale snapshot.
        Callers must reconcile the pending action before applying manual state.
        """
        if not remaining_amount_raw.isdigit():
            raise ValueError("remaining_amount_raw must be a non-negative integer string")
        if closed != (int(remaining_amount_raw) == 0):
            raise ValueError("closed must match whether the remaining token balance is zero")
        async with self._sessions() as session, session.begin():
            result = await session.execute(
                update(Position)
                .where(
                    Position.position_key == position_key,
                    Position.pending_action_key.is_(None),
                )
                .values(
                    token_amount_raw=remaining_amount_raw,
                    peak_value_usd=Decimal(0),
                    status="closed" if closed else "open",
                    pending_action=None,
                    pending_sell_fraction=None,
                )
            )
            if result.rowcount != 1:
                exists = await session.scalar(
                    select(Position.id).where(Position.position_key == position_key)
                )
                if exists is None:
                    raise LookupError(f"Unknown position: {position_key}")
                raise RuntimeError(
                    "Cannot apply manual trade while an Auto-Protect exit is pending; "
                    "reconcile the reserved action first"
                )

    async def _update(self, position_key: str, values: dict[str, object]) -> None:
        async with self._sessions() as session, session.begin():
            result = await session.execute(
                update(Position)
                .where(Position.position_key == position_key)
                .values(**values)
            )
            if result.rowcount != 1:
                raise LookupError(f"Unknown position: {position_key}")
