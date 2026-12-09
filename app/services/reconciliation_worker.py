"""Periodic, conservative reconciliation of ambiguous submitted trades."""
from __future__ import annotations

import asyncio
import logging

from app.services.trade_reconciliation import TradeReconciler

logger = logging.getLogger(__name__)


async def run_reconciliation_worker(
    reconciler: TradeReconciler,
    *,
    interval_seconds: float = 30.0,
    batch_size: int = 100,
) -> None:
    """Reconcile signatures forever; never resubmit or infer a missing signature."""
    if interval_seconds < 5:
        raise ValueError("interval_seconds must be at least 5")
    if not 1 <= batch_size <= 1000:
        raise ValueError("batch_size must be between 1 and 1000")

    while True:
        try:
            summary = await reconciler.reconcile(limit=batch_size)
            if summary.inspected:
                logger.info(
                    "Trade reconciliation completed: inspected=%d confirmed=%d "
                    "failed=%d manual_review=%d pending=%d",
                    summary.inspected,
                    summary.confirmed,
                    summary.failed,
                    summary.manual_review,
                    summary.still_pending,
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            # A transient RPC/DB failure must not kill the background worker.
            logger.exception("Trade reconciliation cycle failed")
        await asyncio.sleep(interval_seconds)
