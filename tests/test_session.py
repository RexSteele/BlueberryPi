import asyncio

import pytest

from blueberrypi.scanner import ScannerError
from blueberrypi.session import ScanSession, run
from blueberrypi.store import SessionStore
from conftest import T0, fake_scan_fn, make_obs


@pytest.fixture
def store():
    with SessionStore(":memory:") as s:
        yield s


def test_handle_creates_then_updates_records():
    session = ScanSession()
    assert session.handle(make_obs("aa:bb:cc:dd:ee:01", rssi=-50)) is True
    assert session.handle(make_obs("AA:BB:CC:DD:EE:01", ts=T0 + 1, rssi=-40)) is False
    assert session.handle(make_obs("AA:BB:CC:DD:EE:02")) is True

    assert set(session.devices) == {"AA:BB:CC:DD:EE:01", "AA:BB:CC:DD:EE:02"}
    assert session.devices["AA:BB:CC:DD:EE:01"].seen_count == 2
    assert session.observation_count == 3


def test_on_new_device_called_once_per_device():
    found = []
    session = ScanSession(on_new_device=lambda rec: found.append(rec.address))
    session.handle(make_obs("AA:BB:CC:DD:EE:01"))
    session.handle(make_obs("AA:BB:CC:DD:EE:01", ts=T0 + 1))
    session.handle(make_obs("AA:BB:CC:DD:EE:02"))
    assert found == ["AA:BB:CC:DD:EE:01", "AA:BB:CC:DD:EE:02"]


def test_store_and_session_id_must_come_together(store):
    with pytest.raises(ValueError):
        ScanSession(store=store)
    with pytest.raises(ValueError):
        ScanSession(session_id=1)


def test_sightings_are_throttled_per_device(store):
    sid = store.start_session(T0)
    session = ScanSession(store, sid, sighting_interval=1.0)
    for offset, rssi in [(0, -50), (0.5, -51), (1.0, -52), (1.2, -53), (2.5, -54)]:
        session.handle(make_obs("AA:BB:CC:DD:EE:01", ts=T0 + offset, rssi=rssi))
    session.handle(make_obs("AA:BB:CC:DD:EE:02", ts=T0 + 0.1, rssi=-80))
    session.handle(make_obs("AA:BB:CC:DD:EE:02", ts=T0 + 5, rssi=None))  # no RSSI: no sighting
    session.flush()

    assert store.load_sightings(sid, "AA:BB:CC:DD:EE:01") == [
        ("AA:BB:CC:DD:EE:01", T0, -50),
        ("AA:BB:CC:DD:EE:01", T0 + 1.0, -52),
        ("AA:BB:CC:DD:EE:01", T0 + 2.5, -54),
    ]
    assert store.load_sightings(sid, "AA:BB:CC:DD:EE:02") == [("AA:BB:CC:DD:EE:02", T0 + 0.1, -80)]


def test_flush_writes_records(store):
    sid = store.start_session(T0)
    session = ScanSession(store, sid)
    session.handle(make_obs("AA:BB:CC:DD:EE:01", rssi=-50, name="A"))
    assert store.load_devices(sid) == []
    session.flush()
    [rec] = store.load_devices(sid)
    assert rec.name == "A"

    session.handle(make_obs("AA:BB:CC:DD:EE:01", ts=T0 + 1, name="B"))
    session.flush()
    [rec] = store.load_devices(sid)
    assert rec.name == "B"
    assert rec.seen_count == 2


def test_flush_without_store_is_harmless():
    session = ScanSession()
    session.handle(make_obs())
    session.flush()


def test_run_feeds_session_ticks_and_flushes(store):
    sid = store.start_session(T0)
    session = ScanSession(store, sid)
    ticks = []
    scan = fake_scan_fn([make_obs("AA:BB:CC:DD:EE:01", rssi=-50), make_obs("AA:BB:CC:DD:EE:02", rssi=-60)])

    asyncio.run(run(session, duration=5, adapter="hci2", on_tick=lambda: ticks.append(1),
                    tick_seconds=0.01, scan_fn=scan))

    assert scan.calls == [{"duration": 5, "adapter": "hci2"}]
    assert ticks, "on_tick should run at least once"
    assert len(store.load_devices(sid)) == 2


def test_run_flushes_periodically(store):
    sid = store.start_session(T0)
    session = ScanSession(store, sid)
    flushed_during_scan = []

    async def slow_scan(on_observation, duration, adapter=None, stop_event=None):
        on_observation(make_obs(rssi=-50))
        await asyncio.sleep(0.1)
        flushed_during_scan.append(len(store.load_devices(sid)))

    asyncio.run(run(session, duration=1, tick_seconds=0.01, flush_seconds=0.02, scan_fn=slow_scan))
    assert flushed_during_scan == [1]


def test_run_reraises_scanner_errors_after_flushing(store):
    sid = store.start_session(T0)
    session = ScanSession(store, sid)
    scan = fake_scan_fn([make_obs(rssi=-50)], error=ScannerError("adapter vanished"))

    with pytest.raises(ScannerError, match="adapter vanished"):
        asyncio.run(run(session, duration=5, tick_seconds=0.01, scan_fn=scan))
    assert len(store.load_devices(sid)) == 1


def test_run_cancellation_stops_scan_and_flushes(store):
    sid = store.start_session(T0)
    session = ScanSession(store, sid)
    stopped = []

    async def endless(on_observation, duration, adapter=None, stop_event=None):
        on_observation(make_obs(rssi=-50))
        try:
            await stop_event.wait()
        finally:
            stopped.append(True)

    async def main():
        task = asyncio.ensure_future(run(session, duration=None, tick_seconds=0.01, scan_fn=endless))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
    assert stopped == [True]
    assert len(store.load_devices(sid)) == 1
