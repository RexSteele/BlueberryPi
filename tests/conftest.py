"""Shared test helpers. No test needs real Bluetooth hardware."""
from __future__ import annotations

import asyncio
import io
from types import SimpleNamespace
from typing import Any, Callable, List, Optional

import pytest
from rich.console import Console

from blueberrypi.models import Observation

T0 = 1_700_000_000.0  # fixed base timestamp


def make_obs(address: str = "AA:BB:CC:DD:EE:01", ts: float = T0, **kwargs: Any) -> Observation:
    return Observation(address=address, timestamp=ts, **kwargs)


def fake_device(address: str, name: Optional[str] = None, props: Optional[dict] = None) -> SimpleNamespace:
    details = {"path": "/org/bluez/hci0/dev_x", "props": props} if props is not None else None
    return SimpleNamespace(address=address, name=name, details=details)


def fake_adv(**kwargs: Any) -> SimpleNamespace:
    fields = dict(local_name=None, rssi=None, tx_power=None, manufacturer_data={}, service_data={},
                  service_uuids=[])
    fields.update(kwargs)
    return SimpleNamespace(**fields)


class FakeScanner:
    """Stands in for BleakScanner: records start/stop and can emit advertisements."""

    def __init__(self, callback: Callable[[Any, Any], None], adapter: Optional[str],
                 emit: Optional[List[tuple]] = None, fail_start: Optional[Exception] = None):
        self.callback = callback
        self.adapter = adapter
        self.emit = emit or []
        self.fail_start = fail_start
        self.started = False
        self.stopped = False

    async def start(self) -> None:
        if self.fail_start:
            raise self.fail_start
        self.started = True
        for device, adv in self.emit:
            self.callback(device, adv)

    async def stop(self) -> None:
        self.stopped = True


def fake_scan_fn(observations: List[Observation], error: Optional[Exception] = None):
    """A replacement for scanner.scan that feeds fixed observations, then returns (or raises)."""
    calls = []

    async def scan(on_observation, duration, adapter=None, stop_event=None):
        calls.append({"duration": duration, "adapter": adapter})
        for obs in observations:
            on_observation(obs)
            await asyncio.sleep(0)
        if error is not None:
            raise error

    scan.calls = calls
    return scan


@pytest.fixture
def console() -> Console:
    return Console(file=io.StringIO(), width=220, color_system=None, force_terminal=False)


def console_text(console: Console) -> str:
    return console.file.getvalue()
