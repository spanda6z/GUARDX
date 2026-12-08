from decimal import Decimal

from app.services.risk import validate_buy


def test_paused_trading_blocks_buys() -> None:
    result = validate_buy(
        amount_sol=Decimal("0.05"), available_sol=Decimal("1"),
        max_buy_sol=Decimal("0.5"), estimated_fees_sol=Decimal("0.001"),
        trading_paused=True,
    )
    assert not result.allowed
    assert result.reason == "Trading is paused"


def test_buy_within_limits_is_allowed() -> None:
    result = validate_buy(
        amount_sol=Decimal("0.05"), available_sol=Decimal("1"),
        max_buy_sol=Decimal("0.5"), estimated_fees_sol=Decimal("0.001"),
        trading_paused=False,
    )
    assert result.allowed
    assert result.reason is None