"""Conservative reconciliation for transactions left unresolved by a crash."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.db.models import TradeAction
from app.providers.contracts import ChainProvider


class ReconciliationRepository(Protocol):
    async def list_reconcilable(self, limit: int = 100) -> list[TradeAction]: ...
    async def mark_confirmed(
        self, action_key: str, signature: str, slot: int | None
    ) -> None: ...
    async def mark_failed(self, action_key: str, reason: str) -> None: ...
    async def mark_manual_review(self, action_key: str, reason: str) -> None: ...


@dataclass(frozen=True)
class ReconciliationReport:
    checked: int
    confirmed: int
    failed: int
    manual_review: int
    still_pending: int


class TradeReconciler:
    """Never resubmits. It only queries a known signature or quarantines ambiguity."""

    def __init__(
        self, repository: ReconciliationRepository, chain: ChainProvider
    ) -> None:
        self._repository = repository
        self._chain = chain

    async def run_once(self, limit: int = 100) -> ReconciliationReport:
        actions = await self._repository.list_reconcilable(limit)
        confirmed = failed = manual_review = still_pending = 0

        for action in actions:
            if action.status == "reserved" and not action.signature:
                # A crash may have happened after provider submission but before
                # the signature was persisted. Retrying could create a duplicate.
                await self._repository.mark_manual_review(
                    action.action_key,
                    "Submission outcome is ambiguous; inspect provider and chain before any retry.",
                )
                manual_review += 1
                continue

            if not action.signature:
                await self._repository.mark_manual_review(
                    action.action_key, "Unresolved action has no transaction signature."
                )
                manual_review += 1
                continue

            try:
                status = await self._chain.get_transaction_status(action.signature)
            except Exception:  # noqa: BLE001 - RPC outages must leave the action unresolved.
                # RPC failure is not evidence of transaction failure.
                still_pending += 1
                continue

            if status.failed:
                await self._repository.mark_failed(
                    action.action_key, status.error or "On-chain transaction failed"
                )
                failed += 1
            elif status.confirmed:
                await self._repository.mark_confirmed(
                    action.action_key, action.signature, status.slot
                )
                confirmed += 1
            else:
                still_pending += 1

        return ReconciliationReport(
            checked=len(actions),
            confirmed=confirmed,
            failed=failed,
            manual_review=manual_review,
            still_pending=still_pending,
        )
