"""Conservative reconciliation for trades whose submission outcome is uncertain.

This worker never resubmits. It only resolves a stored signature against the
chain; rows without a signature are escalated for manual review because the
process may have crashed during provider submission.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.providers.contracts import ChainProvider


class ReconcilableAction(Protocol):
    action_key: str
    status: str
    signature: str | None


class ReconciliationRepository(Protocol):
    async def list_reconcilable(self, limit: int = 100) -> list[ReconcilableAction]: ...
    async def mark_confirmed(
        self, action_key: str, signature: str, slot: int | None
    ) -> None: ...
    async def mark_failed(self, action_key: str, reason: str) -> None: ...
    async def mark_manual_review(self, action_key: str, reason: str) -> None: ...


@dataclass(frozen=True, slots=True)
class ReconciliationSummary:
    inspected: int = 0
    confirmed: int = 0
    failed: int = 0
    manual_review: int = 0
    still_pending: int = 0


class TradeReconciler:
    """Resolve persisted submissions without ever retrying a transaction."""

    def __init__(
        self, repository: ReconciliationRepository, chain: ChainProvider
    ) -> None:
        self._repository = repository
        self._chain = chain

    async def reconcile(self, limit: int = 100) -> ReconciliationSummary:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")

        actions = await self._repository.list_reconcilable(limit)
        confirmed = failed = manual_review = still_pending = 0

        for action in actions:
            if not action.signature:
                await self._repository.mark_manual_review(
                    action.action_key,
                    "No transaction signature was persisted; automatic retry is unsafe.",
                )
                manual_review += 1
                continue

            status = await self._chain.get_transaction_status(action.signature)
            if status.failed:
                await self._repository.mark_failed(
                    action.action_key, status.error or "Transaction failed on-chain"
                )
                failed += 1
            elif status.confirmed:
                await self._repository.mark_confirmed(
                    action.action_key, action.signature, status.slot
                )
                confirmed += 1
            else:
                still_pending += 1

        return ReconciliationSummary(
            inspected=len(actions),
            confirmed=confirmed,
            failed=failed,
            manual_review=manual_review,
            still_pending=still_pending,
        )
