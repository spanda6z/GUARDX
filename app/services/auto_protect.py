"""Deterministic Auto-Protect rule evaluation.

Inputs must be based on a fresh executable sell valuation, not a chart price.
This module only decides exit intent; a separate executor must reserve,
re-quote, sign, submit, reconcile, and persist each exit before any retry.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from enum import StrEnum


class ProtectAction(StrEnum):
    HOLD = "hold"
    RECOVER_INITIALS = "recover_initials"
    TRAILING_STOP = "trailing_stop"
    STOP_LOSS = "stop_loss"
    TIME_EXIT = "time_exit"
    DEVELOPER_SELL = "developer_sell"


@dataclass(frozen=True, slots=True)
class ProtectPosition:
    cost_basis: Decimal
    executable_value: Decimal
    peak_executable_value: Decimal
    opened_at: datetime
    initials_recovered: bool = False
    developer_sell_detected: bool = False
    enabled: bool = True


@dataclass(frozen=True, slots=True)
class ProtectDecision:
    action: ProtectAction
    sell_fraction: Decimal
    reason: str


_INITIALS_MULTIPLE = Decimal("2")
_TRAILING_DRAWDOWN = Decimal("0.30")
_PRE_RECOVERY_STOP = Decimal("0.35")
_TIME_EXIT_AFTER = timedelta(minutes=30)
_TIME_EXIT_MIN_RETURN = Decimal("0.10")
_ONE = Decimal("1")
_ZERO = Decimal("0")


def evaluate_auto_protect(
    position: ProtectPosition, *, now: datetime | None = None
) -> ProtectDecision:
    """Evaluate one position snapshot without performing a trade.

    executable_value and peak_executable_value must be quote-derived values
    for the remaining position, expressed in the same currency as cost_basis.
    """
    if position.cost_basis <= _ZERO:
        raise ValueError("cost_basis must be greater than zero")
    if position.executable_value < _ZERO or position.peak_executable_value < _ZERO:
        raise ValueError("position values cannot be negative")
    if position.opened_at.tzinfo is None or position.opened_at.utcoffset() is None:
        raise ValueError("opened_at must be timezone-aware")

    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if not position.enabled:
        return ProtectDecision(ProtectAction.HOLD, _ZERO, "Auto-Protect is disabled")

    value = position.executable_value
    cost = position.cost_basis

    if position.developer_sell_detected:
        return ProtectDecision(
            ProtectAction.DEVELOPER_SELL, _ONE, "Developer sell trigger detected"
        )

    if not position.initials_recovered:
        if value <= cost * (_ONE - _PRE_RECOVERY_STOP):
            return ProtectDecision(
                ProtectAction.STOP_LOSS, _ONE, "Position reached the -35% stop loss"
            )
        if value >= cost * _INITIALS_MULTIPLE:
            fraction = min(_ONE, cost / value)
            return ProtectDecision(
                ProtectAction.RECOVER_INITIALS,
                fraction,
                "Position reached 2x; recover the original capital",
            )
    else:
        peak = max(position.peak_executable_value, value)
        if peak > _ZERO and value <= peak * (_ONE - _TRAILING_DRAWDOWN):
            return ProtectDecision(
                ProtectAction.TRAILING_STOP,
                _ONE,
                "Executable value fell 30% from its post-recovery peak",
            )

    held_for = current_time - position.opened_at
    return_multiple = value / cost
    if held_for >= _TIME_EXIT_AFTER and return_multiple < (_ONE + _TIME_EXIT_MIN_RETURN):
        return ProtectDecision(
            ProtectAction.TIME_EXIT,
            _ONE,
            "Position has been open 30 minutes and return is below 10%",
        )

    return ProtectDecision(ProtectAction.HOLD, _ZERO, "No Auto-Protect rule was triggered")
