"""A running scan session: keeps device records in memory and logs them to the store."""
from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from typing import Awaitable, Callable, Dict, Optional, Set

from blueberrypi import scanner
from blueberrypi.models import DeviceRecord, Observation
from blueberrypi.store import SessionStore

ScanFn = Callable[..., Awaitable[None]]


DEFAULT_MAX_DEVICES = 5000


class ScanSession:
    """Collects observations into per-device records.

    When a store is given, a sighting (timestamp + RSSI) is logged at most once every
    ``sighting_interval`` seconds per device, and device records are written on :meth:`flush`.

    At most ``max_devices`` records are kept in memory (None = unlimited). Past that, the
    device heard from least recently is written to the store and dropped from memory; if
    it is heard again its record is reloaded, so nothing is lost while logging. This keeps
    memory and redraw cost bounded when someone floods the area with spoofed addresses.
    Without a store, evicted devices are forgotten.
    """

    def __init__(
        self,
        store: Optional[SessionStore] = None,
        session_id: Optional[int] = None,
        sighting_interval: float = 1.0,
        on_new_device: Optional[Callable[[DeviceRecord], None]] = None,
        max_devices: Optional[int] = DEFAULT_MAX_DEVICES,
    ):
        if (store is None) != (session_id is None):
            raise ValueError("store and session_id must be given together")
        if max_devices is not None and max_devices < 1:
            raise ValueError("max_devices must be at least 1")
        self.store = store
        self.session_id = session_id
        self.sighting_interval = sighting_interval
        self.on_new_device = on_new_device
        self.max_devices = max_devices
        # Ordered least- to most-recently heard, so eviction pops from the front in O(1).
        self.devices: "OrderedDict[str, DeviceRecord]" = OrderedDict()
        self.observation_count = 0
        self.unique_devices = 0  # distinct devices this session, including evicted ones
        self.evicted_count = 0
        self._last_logged: Dict[str, float] = {}
        self._dirty: Set[str] = set()

    def handle(self, obs: Observation) -> bool:
        """Record an observation. Returns True if it was the first sighting of the device."""
        self.observation_count += 1
        address = obs.address.upper()
        record = self.devices.get(address)
        is_new = record is None
        if record is None:
            record = self._reload(address)
            if record is None:
                record = DeviceRecord.from_observation(obs)
            else:
                is_new = False
                record.update(obs)
            self.devices[address] = record
            self._evict_overflow()
        else:
            record.update(obs)
            self.devices.move_to_end(address)
        self._dirty.add(address)

        if self.store is not None and obs.rssi is not None:
            last = self._last_logged.get(address)
            if last is None or obs.timestamp - last >= self.sighting_interval:
                self.store.add_sighting(self.session_id, address, obs.timestamp, obs.rssi)
                self._last_logged[address] = obs.timestamp

        if is_new:
            self.unique_devices += 1
            if self.on_new_device is not None:
                self.on_new_device(record)
        return is_new

    def _reload(self, address: str) -> Optional[DeviceRecord]:
        """Fetch a previously evicted device's record from the store, if any."""
        if self.store is None or not self.evicted_count:
            return None
        return self.store.load_device(self.session_id, address)

    def _evict_overflow(self) -> None:
        if self.max_devices is None:
            return
        while len(self.devices) > self.max_devices:
            address, record = self.devices.popitem(last=False)
            if self.store is not None and address in self._dirty:
                self.store.upsert_device(self.session_id, record)
            self._dirty.discard(address)
            self._last_logged.pop(address, None)
            self.evicted_count += 1

    def flush(self) -> None:
        """Write changed device records to the store and commit."""
        if self.store is None:
            self._dirty.clear()
            return
        for address in sorted(self._dirty):
            self.store.upsert_device(self.session_id, self.devices[address])
        self._dirty.clear()
        self.store.commit()


async def run(
    session: ScanSession,
    duration: Optional[float],
    adapter: Optional[str] = None,
    on_tick: Optional[Callable[[], None]] = None,
    tick_seconds: float = 0.5,
    flush_seconds: float = 2.0,
    scan_fn: ScanFn = scanner.scan,
    clock: Callable[[], float] = time.monotonic,
) -> None:
    """Scan into ``session`` until ``duration`` passes (None = until cancelled).

    ``on_tick`` is called every ``tick_seconds`` (e.g. to redraw a live view) and the
    session is flushed to the store every ``flush_seconds`` and once more at the end.
    All callbacks run on the event loop thread, so no locking is needed.
    """
    stop = asyncio.Event()
    task = asyncio.ensure_future(scan_fn(session.handle, duration, adapter, stop_event=stop))
    last_flush = clock()
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=tick_seconds)
            if on_tick is not None:
                on_tick()
            if clock() - last_flush >= flush_seconds:
                session.flush()
                last_flush = clock()
        task.result()  # re-raise scanner errors
    finally:
        stop.set()
        if not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        session.flush()
