import asyncio

import pytest

from app.services.auto_protect_monitor_runner import (
    AutoProtectMonitorRunner,
    MonitorRunnerConfig,
)


class FakeMonitor:
    def __init__(self):
        self.calls = 0
        self.fail = False

    async def run_once(self):
        self.calls += 1
        if self.fail:
            raise RuntimeError("provider unavailable")
        return type("Report", (), {"failures": (), "checked": 0})()


@pytest.mark.asyncio
async def test_runner_executes_serial_passes_and_stops_cleanly():
    monitor = FakeMonitor()
    reports = []
    runner = AutoProtectMonitorRunner(
        monitor,
        config=MonitorRunnerConfig(interval_seconds=1, run_immediately=True),
        on_report=lambda report: _append(reports, report),
    )
    runner.start()
    await asyncio.sleep(0.05)
    assert runner.running
    assert monitor.calls == 1
    assert len(reports) == 1
    await runner.stop()
    assert not runner.running


@pytest.mark.asyncio
async def test_runner_survives_pass_failure_and_reports_it():
    monitor = FakeMonitor()
    monitor.fail = True
    errors = []
    runner = AutoProtectMonitorRunner(
        monitor,
        config=MonitorRunnerConfig(interval_seconds=1),
        on_error=lambda error: _append(errors, error),
    )
    runner.start()
    await asyncio.sleep(0.05)
    await runner.stop()
    assert monitor.calls == 1
    assert len(errors) == 1
    assert str(errors[0]) == "provider unavailable"


async def _append(target, value):
    target.append(value)


def test_runner_rejects_unsafe_intervals():
    with pytest.raises(ValueError):
        MonitorRunnerConfig(interval_seconds=0)
