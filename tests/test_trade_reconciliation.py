from dataclasses import dataclass

import pytest

from app.providers.contracts import TransactionStatus
from app.services.trade_reconciliation import TradeReconciler


@dataclass
class Action:
    action_key: str
    status: str = "submitted"
    signature: str | None = "sig"


class FakeRepository:
    def __init__(self, actions):
        self.actions = actions
        self.updates = []

    async def list_reconcilable(self, limit=100):
        return self.actions[:limit]

    async def mark_confirmed(self, action_key, signature, slot):
        self.updates.append(("confirmed", action_key, signature, slot))

    async def mark_failed(self, action_key, reason):
        self.updates.append(("failed", action_key, reason))

    async def mark_manual_review(self, action_key, reason):
        self.updates.append(("manual_review", action_key, reason))


class FakeChain:
    def __init__(self, statuses):
        self.statuses = statuses
        self.queried = []

    async def get_transaction_status(self, signature):
        self.queried.append(signature)
        return self.statuses[signature]


@pytest.mark.asyncio
async def test_reconciles_confirmed_and_failed_signatures_without_resubmitting():
    repo = FakeRepository([Action("a", signature="sig-a"), Action("b", signature="sig-b")])
    chain = FakeChain({
        "sig-a": TransactionStatus(confirmed=True, failed=False, slot=42),
        "sig-b": TransactionStatus(confirmed=False, failed=True, error="slippage"),
    })

    summary = await TradeReconciler(repo, chain).reconcile()

    assert summary.inspected == 2
    assert summary.confirmed == 1
    assert summary.failed == 1
    assert repo.updates == [
        ("confirmed", "a", "sig-a", 42),
        ("failed", "b", "slippage"),
    ]
    assert chain.queried == ["sig-a", "sig-b"]


@pytest.mark.asyncio
async def test_missing_signature_is_escalated_without_chain_call_or_retry():
    repo = FakeRepository([Action("ambiguous", status="reserved", signature=None)])
    chain = FakeChain({})

    summary = await TradeReconciler(repo, chain).reconcile()

    assert summary.manual_review == 1
    assert chain.queried == []
    assert repo.updates[0][0:2] == ("manual_review", "ambiguous")


@pytest.mark.asyncio
async def test_unknown_signature_status_stays_pending():
    repo = FakeRepository([Action("pending", signature="sig-pending")])
    chain = FakeChain({
        "sig-pending": TransactionStatus(confirmed=False, failed=False),
    })

    summary = await TradeReconciler(repo, chain).reconcile()

    assert summary.still_pending == 1
    assert repo.updates == []


@pytest.mark.asyncio
async def test_rejects_invalid_batch_size():
    with pytest.raises(ValueError, match="between 1 and 1000"):
        await TradeReconciler(FakeRepository([]), FakeChain({})).reconcile(0)
