"""Coordinate quote-based Auto-Protect decisions with durable exit reservation.

This layer never signs or submits a transaction. A separate execution worker
must consume a successfully reserved decision through the guarded trade path.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from app.db.position_repository import SqlPositionRepository
from app.services.auto_protect import (
    ProtectAction,
    ProtectDecision,
    ProtectPosition,
    evaluate_auto_protect,
)


@dataclass(frozen=True, slots=True)
class ReservedProtectDecision:
    position_key: str
    decision: ProtectDecision
    reserved: bool


class AutoProtectCoordinator:
    def __init__(self, positions: SqlPositionRepository) -> None:
        self._positions = positions

    async def evaluate_and_reserve(
        self,
        position_key: str,
        *,
        executable_value_usd: Decimal,
        action_key: str,
        developer_sell_detected: bool = False,
        now: datetime | None = None,
    ) -> ReservedProtectDecision:
        if executable_value_usd < 0:
            raise ValueError("executable_value_usd cannot be negative")
        position = await self._positions.get(position_key)
        if position is None:
            raise LookupError(f"Unknown position: {position_key}")
        if position.status != "open":
            raise ValueError("Only open positions can be evaluated")
        if not position.auto_protect_enabled:
            decision = ProtectDecision(
                ProtectAction.HOLD, Decimal(0), "Auto-Protect is disabled"
            )
            return ReservedProtectDecision(position_key, decision, False)

        await self._positions.update_executable_peak(
            position_key, executable_value_usd
        )
        position = await self._positions.get(position_key)
        if position is None:
            raise LookupError(f"Position disappeared: {position_key}")

        opened_at = position.opened_at
        # SQLite does not preserve timezone metadata for DateTime columns.
        # The application stores position timestamps as UTC.
        if opened_at.tzinfo is None:
            opened_at = opened_at.replace(tzinfo=UTC)

        snapshot = ProtectPosition(
            cost_basis=position.cost_basis_usd,
            executable_value=executable_value_usd,
            peak_executable_value=position.peak_value_usd,
            opened_at=opened_at,
            initials_recovered=position.initials_recovered,
            developer_sell_detected=developer_sell_detected,
            enabled=position.auto_protect_enabled,
        )
        decision = evaluate_auto_protect(snapshot, now=now)
        if decision.action == ProtectAction.HOLD:
            return ReservedProtectDecision(position_key, decision, False)

        reserved = await self._positions.reserve_exit(
            position_key,
            action_key,
            action=decision.action.value,
            sell_fraction=decision.sell_fraction,
        )
        return ReservedProtectDecision(position_key, decision, reserved)
