from types import SimpleNamespace

import pytest

from app.services.reconciliation import TradeReconciler
from app.providers.contracts import TransactionStatus


class FakeRepository:
    def __init__(self, actions):
        self.actions = actions
        self.updates = []

    async def list_reconcilable(self, limit=100):
        return self.actions[:limit]

    async def mark_confirmed(self, key, signature, slot):
        self.updates.append((key, "confirmed", signature, slot))

    async def mark_failed(self, key, reason):
        self.updates.append((key, "failed", reason))

    async def mark_manual_review(self, key, reason):
        self.updates.append((key, "manual_review", reason))


class FakeChain:
    def __init__(self, statuses):
        self.statuses = statuses
        self.calls = []

    async def get_transaction_status(self, signature):
        self.calls.append(signature)
        result = self.statuses[signature]
        if isinstance(result, Exception):
            raise result
        return result


@pytest.mark.asyncio
async def test_reserved_without_signature_is_quarantined_not_resubmitted():
    repo = FakeRepository([SimpleNamespace(action_key="a1", status="reserved", signature=None)])
    chain = FakeChain({})
    report = await TradeReconciler(repo, chain).run_once()

    assert report.manual_review == 1
    assert chain.calls == []
    assert repo.updates[0][1] == "manual_review"


@pytest.mark.asyncio
async def test_submitted_signature_is_reconciled_to_confirmed():
    action = SimpleNamespace(action_key="a2", status="submitted", signature="sig-2")
    repo = FakeRepository([action])
    chain = FakeChain({"sig-2": TransactionStatus(True, False, slot=42)})
    report = await TradeReconciler(repo, chain).run_once()

    assert report.confirmed == 1
    assert repo.updates == [("a2", "confirmed", "sig-2", 42)]


@pytest.mark.asyncio
async def test_rpc_error_leaves_action_pending():
    action = SimpleNamespace(action_key="a3", status="submitted", signature="sig-3")
    repo = FakeRepository([action])
    chain = FakeChain({"sig-3": RuntimeError("RPC unavailable")})
    report = await TradeReconciler(repo, chain).run_once()

    assert report.still_pending == 1
    assert repo.updates == []
