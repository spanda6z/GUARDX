from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class BuyCheck:
    allowed: bool
    reason: str | None = None


def validate_buy(*, amount_sol: Decimal, available_sol: Decimal, max_buy_sol: Decimal,
                 estimated_fees_sol: Decimal, trading_paused: bool) -> BuyCheck:
    """Deterministic pre-trade guard; not an execution guarantee."""
    if trading_paused:
        return BuyCheck(False, "Trading is paused")
    if amount_sol <= 0:
        return BuyCheck(False, "Buy amount must be greater than zero")
    if amount_sol > max_buy_sol:
        return BuyCheck(False, "Buy exceeds the operator maximum")
    if estimated_fees_sol < 0:
        return BuyCheck(False, "Fee estimate is invalid")
    if amount_sol + estimated_fees_sol > available_sol:
        return BuyCheck(False, "Insufficient SOL for amount and estimated fees")
    return BuyCheck(True)