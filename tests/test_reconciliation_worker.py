import asyncio

import pytest

from app.services.reconciliation_worker import run_reconciliation_worker


class FakeReconciler:
    def __init__(self):
        self.calls = 0

    async def reconcile(self, limit=100):
        self.calls += 1
        raise RuntimeError("temporary RPC outage")


@pytest.mark.asyncio
async def test_worker_survives_cycle_errors_and_can_be_cancelled(monkeypatch):
    reconciler = FakeReconciler()
    sleeps = 0
    event = asyncio.Event()

    async def fake_sleep(_seconds):
        nonlocal sleeps
        sleeps += 1
        if sleeps == 1:
            event.set()
        else:
            raise asyncio.CancelledError

    monkeypatch.setattr("app.services.reconciliation_worker.asyncio.sleep", fake_sleep)
    task = asyncio.create_task(
        run_reconciliation_worker(reconciler, interval_seconds=5)
    )
    await asyncio.wait_for(event.wait(), timeout=1)
    with pytest.raises(asyncio.CancelledError):
        await task
    assert reconciler.calls == 1


@pytest.mark.asyncio
async def test_worker_rejects_unsafe_intervals():
    with pytest.raises(ValueError, match="at least 5"):
        await run_reconciliation_worker(FakeReconciler(), interval_seconds=1)
