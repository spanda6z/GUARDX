from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.services.auto_protect import (
    ProtectAction,
    ProtectPosition,
    evaluate_auto_protect,
)


NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def position(**overrides):
    values = {
        "cost_basis": Decimal("100"),
        "executable_value": Decimal("120"),
        "peak_executable_value": Decimal("120"),
        "opened_at": NOW - timedelta(minutes=5),
    }
    values.update(overrides)
    return ProtectPosition(**values)


def test_recovers_original_capital_at_two_x():
    decision = evaluate_auto_protect(
        position(executable_value=Decimal("200"), peak_executable_value=Decimal("200")),
        now=NOW,
    )
    assert decision.action == ProtectAction.RECOVER_INITIALS
    assert decision.sell_fraction == Decimal("0.5")


def test_recovery_fraction_only_sells_enough_to_return_cost_basis():
    decision = evaluate_auto_protect(
        position(executable_value=Decimal("250"), peak_executable_value=Decimal("250")),
        now=NOW,
    )
    assert decision.action == ProtectAction.RECOVER_INITIALS
    assert decision.sell_fraction == Decimal("0.4")


def test_pre_recovery_stop_loss_exits_full_position_at_35_percent_down():
    decision = evaluate_auto_protect(position(executable_value=Decimal("65")), now=NOW)
    assert decision.action == ProtectAction.STOP_LOSS
    assert decision.sell_fraction == Decimal("1")


def test_post_recovery_trailing_stop_uses_peak_executable_value():
    decision = evaluate_auto_protect(
        position(
            cost_basis=Decimal("100"),
            executable_value=Decimal("140"),
            peak_executable_value=Decimal("200"),
            initials_recovered=True,
        ),
        now=NOW,
    )
    assert decision.action == ProtectAction.TRAILING_STOP


def test_thirty_minute_exit_when_return_is_below_ten_percent():
    decision = evaluate_auto_protect(
        position(
            executable_value=Decimal("109"),
            peak_executable_value=Decimal("109"),
            opened_at=NOW - timedelta(minutes=30),
        ),
        now=NOW,
    )
    assert decision.action == ProtectAction.TIME_EXIT


def test_no_time_exit_at_exactly_ten_percent():
    decision = evaluate_auto_protect(
        position(
            executable_value=Decimal("110"),
            peak_executable_value=Decimal("110"),
            opened_at=NOW - timedelta(minutes=31),
        ),
        now=NOW,
    )
    assert decision.action == ProtectAction.HOLD


def test_developer_sell_trigger_has_highest_priority():
    decision = evaluate_auto_protect(position(developer_sell_detected=True), now=NOW)
    assert decision.action == ProtectAction.DEVELOPER_SELL
    assert decision.sell_fraction == Decimal("1")


def test_disabled_position_is_held():
    decision = evaluate_auto_protect(position(enabled=False), now=NOW)
    assert decision.action == ProtectAction.HOLD


def test_rejects_naive_timestamps():
    with pytest.raises(ValueError, match="timezone-aware"):
        evaluate_auto_protect(position(opened_at=datetime(2026, 1, 1, 11, 0)))
