"""Lifecycle-managed periodic runner for the one-pass Auto-Protect monitor.

The application host must explicitly construct and start this runner with
configured providers. It is intentionally not started by the Telegram bot:
live execution remains opt-in and deployment wiring must supply alerting.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from app.services.auto_protect_monitor import AutoProtectMonitor, AutoProtectMonitorReport

logger = logging.getLogger(__name__)
ReportCallback = Callable[[AutoProtectMonitorReport], Awaitable[None]]
ErrorCallback = Callable[[Exception], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class MonitorRunnerConfig:
    interval_seconds: float = 15.0
    run_immediately: bool = True

    def __post_init__(self) -> None:
        if not 1 <= self.interval_seconds <= 3600:
            raise ValueError("interval_seconds must be between 1 and 3600")


class AutoProtectMonitorRunner:
    """Run monitor passes serially; never overlap passes or swallow cancellation."""

    def __init__(
        self,
        monitor: AutoProtectMonitor,
        *,
        config: MonitorRunnerConfig = MonitorRunnerConfig(),
        on_report: ReportCallback | None = None,
        on_error: ErrorCallback | None = None,
    ) -> None:
        self._monitor = monitor
        self._config = config
        self._on_report = on_report
        self._on_error = on_error
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        if self.running:
            raise RuntimeError("Auto-Protect monitor runner is already running")
        self._stop = asyncio.Event()
        self._task = asyncio.create_task(self._run(), name="guardx-auto-protect-monitor")

    async def stop(self) -> None:
        task = self._task
        if task is None:
            return
        self._stop.set()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        finally:
            self._task = None

    async def _run(self) -> None:
        if not self._config.run_immediately:
            try:
                await asyncio.wait_for(
                    self._stop.wait(), timeout=self._config.interval_seconds
                )
                return
            except TimeoutError:
                pass

        while not self._stop.is_set():
            try:
                report = await self._monitor.run_once()
                if self._on_report is not None:
                    await self._on_report(report)
                if report.failures:
                    logger.error(
                        "Auto-Protect pass completed with failures",
                        extra={"checked": report.checked, "failures": report.failures},
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - keep the scheduler alive after a bad pass.
                logger.exception("Auto-Protect monitor pass failed")
                if self._on_error is not None:
                    try:
                        await self._on_error(exc)
                    except asyncio.CancelledError:
                        raise
                    except Exception:  # noqa: BLE001 - alerting must not kill monitoring.
                        logger.exception("Auto-Protect error callback failed")

            try:
                await asyncio.wait_for(
                    self._stop.wait(), timeout=self._config.interval_seconds
                )
            except TimeoutError:
                continue
