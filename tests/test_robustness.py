"""Regression tests for the medium-severity adversarial findings.

A5: one device must not be able to grow its record without bound.
A6: database errors (locked, unwritable) must not crash or silently stop a scan.
A7: an obviously wrong or jumping system clock (Pi without RTC) must be reported.
"""
import io
import sqlite3

import pytest
from rich.console import Console

from blueberrypi import cli
from blueberrypi.clock import EARLIEST_PLAUSIBLE, ClockWatch, implausible_clock_warning
from blueberrypi.live import live_view
from blueberrypi.models import (MAX_MANUFACTURER_IDS, MAX_PAYLOAD_BYTES, MAX_SERVICE_DATA, MAX_SERVICE_UUIDS,
                                DeviceRecord)
from blueberrypi.session import ScanSession, run
from blueberrypi.store import SessionStore
from conftest import T0, console_text, fake_scan_fn, make_obs

import asyncio


# -- A5: bounded per-device data -------------------------------------------

def test_service_uuids_are_capped():
    rec = DeviceRecord.from_observation(make_obs())
    for i in range(1000):
        rec.update(make_obs(ts=T0 + i, service_uuids=(f"{i:08x}-0000-1000-8000-00805f9b34fb",)))
    assert len(rec.service_uuids) == MAX_SERVICE_UUIDS


def test_manufacturer_ids_are_capped_but_known_ones_still_update():
    rec = DeviceRecord.from_observation(make_obs(manufacturer_data={0x004C: b"old"}))
    for company in range(1, 1000):
        rec.update(make_obs(ts=T0 + company, manufacturer_data={company: b"x"}))
    assert len(rec.manufacturer_data) == MAX_MANUFACTURER_IDS
    rec.update(make_obs(ts=T0 + 2000, manufacturer_data={0x004C: b"new"}))
    assert rec.manufacturer_data[0x004C] == b"new"


def test_service_data_is_capped():
    rec = DeviceRecord.from_observation(make_obs())
    for i in range(100):
        rec.update(make_obs(ts=T0 + i, service_data={f"{i:04x}": b"x"}))
    assert len(rec.service_data) == MAX_SERVICE_DATA


def test_payloads_are_truncated():
    rec = DeviceRecord.from_observation(make_obs(manufacturer_data={6: b"A" * 5000},
                                                 service_data={"fe9f": b"B" * 5000}))
    assert len(rec.manufacturer_data[6]) == MAX_PAYLOAD_BYTES
    assert len(rec.service_data["fe9f"]) == MAX_PAYLOAD_BYTES


# -- A6: store robustness ---------------------------------------------------

def test_file_database_uses_wal(tmp_path):
    with SessionStore(str(tmp_path / "x.db")) as store:
        mode = store._conn.execute("PRAGMA journal_mode").fetchone()[0]
        sync = store._conn.execute("PRAGMA synchronous").fetchone()[0]
    assert mode == "wal"
    assert sync == 1  # NORMAL


def test_add_sightings_batch():
    with SessionStore(":memory:") as store:
        sid = store.start_session(T0)
        store.add_sightings(sid, [("aa:bb:cc:dd:ee:01", T0, -50), ("AA:BB:CC:DD:EE:02", T0 + 1, None)])
        assert store.load_sightings(sid) == [("AA:BB:CC:DD:EE:01", T0, -50), ("AA:BB:CC:DD:EE:02", T0 + 1, None)]


def test_sightings_are_buffered_until_flush():
    with SessionStore(":memory:") as store:
        sid = store.start_session(T0)
        session = ScanSession(store, sid)
        session.handle(make_obs(rssi=-50))
        assert store.load_sightings(sid) == []      # nothing written from the Bluetooth callback
        assert session.flush() is True
        assert len(store.load_sightings(sid)) == 1


@pytest.fixture
def locked_db(tmp_path):
    """A log file plus a second connection that can hold the write lock."""
    path = str(tmp_path / "locked.db")
    store = SessionStore(path, busy_timeout=0.05)
    blocker = sqlite3.connect(path, timeout=0, isolation_level=None)
    yield store, blocker
    blocker.close()
    store.close()


def test_locked_database_does_not_crash_and_data_is_retried(locked_db):
    store, blocker = locked_db
    sid = store.start_session(T0)
    session = ScanSession(store, sid)

    blocker.execute("BEGIN IMMEDIATE")              # another process holds the write lock
    session.handle(make_obs("AA:BB:CC:DD:EE:01", rssi=-50))
    session.handle(make_obs("AA:BB:CC:DD:EE:02", ts=T0 + 1, rssi=-60))
    assert session.flush() is False
    assert session.store_failures == 1
    assert "locked" in session.last_store_error

    blocker.execute("ROLLBACK")                     # lock released: everything is written
    assert session.flush() is True
    assert session.last_store_error is None
    assert len(store.load_devices(sid)) == 2
    assert len(store.load_sightings(sid)) == 2


def test_eviction_never_touches_a_locked_database(locked_db):
    store, blocker = locked_db
    sid = store.start_session(T0)
    session = ScanSession(store, sid, max_devices=2)
    blocker.execute("BEGIN IMMEDIATE")
    for i in range(5):                              # evicts 3 devices while the log is locked
        session.handle(make_obs(f"AA:BB:CC:DD:EE:{i:02X}", ts=T0 + i, rssi=-50))
    assert session.flush() is False
    blocker.execute("ROLLBACK")
    assert session.flush() is True
    assert len(store.load_devices(sid)) == 5


def test_evicted_device_is_reloaded_from_buffer_before_flush():
    with SessionStore(":memory:") as store:
        sid = store.start_session(T0)
        session = ScanSession(store, sid, max_devices=1)
        session.handle(make_obs("AA:BB:CC:DD:EE:01", ts=T0, name="first"))
        session.handle(make_obs("AA:BB:CC:DD:EE:02", ts=T0 + 1))
        assert session.handle(make_obs("AA:BB:CC:DD:EE:01", ts=T0 + 2)) is False
        assert session.devices["AA:BB:CC:DD:EE:01"].seen_count == 2
        assert session.unique_devices == 2


def test_evicted_buffer_is_bounded(locked_db):
    store, blocker = locked_db
    sid = store.start_session(T0)
    session = ScanSession(store, sid, max_devices=2, max_evicted_pending=2)
    blocker.execute("BEGIN IMMEDIATE")
    for i in range(10):
        session.handle(make_obs(f"AA:BB:CC:DD:EE:{i:02X}", ts=T0 + i))
    assert len(session._evicted_pending) == 2
    assert session.dropped_devices == 6
    blocker.execute("ROLLBACK")


def test_live_view_rows_shrink_for_warnings():
    records = [DeviceRecord.from_observation(make_obs(f"AA:BB:CC:DD:EE:{i:02X}", rssi=-50)) for i in range(100)]
    console = Console(file=io.StringIO(), width=200, height=20, color_system=None)
    console.print(live_view(records, now=T0, elapsed=1, height=20, warnings=["one", "two", "three"]))
    assert len(console.file.getvalue().splitlines()) <= 20


def test_pending_sightings_are_bounded():
    with SessionStore(":memory:") as store:
        sid = store.start_session(T0)
        session = ScanSession(store, sid, sighting_interval=0.001, max_pending_sightings=10)
        for i in range(25):
            session.handle(make_obs(ts=T0 + i, rssi=-50))
        assert session.dropped_sightings == 15
        session.flush()
        assert [ts for _, ts, _ in store.load_sightings(sid)] == [T0 + i for i in range(15, 25)]


def test_run_survives_failing_flushes(locked_db):
    store, blocker = locked_db
    sid = store.start_session(T0)
    session = ScanSession(store, sid)
    blocker.execute("BEGIN IMMEDIATE")
    asyncio.run(run(session, duration=1, tick_seconds=0.01, flush_seconds=0.01,
                    scan_fn=fake_scan_fn([make_obs(rssi=-50)])))
    assert session.store_failures >= 1
    blocker.execute("ROLLBACK")


def test_cli_reports_unopenable_log(tmp_path):
    console = Console(file=io.StringIO(), width=200, color_system=None)
    bad_db = tmp_path / "a-directory.db"
    bad_db.mkdir()                                  # a directory can't be opened as a database
    code = cli.main(["scan", "--db", str(bad_db), "-t", "1", "--no-art"], console=console,
                    scan_fn=fake_scan_fn([make_obs(rssi=-50)]))
    assert code == 1
    out = console_text(console)
    assert "can't open the log" in out
    assert "--no-log" in out
    assert "Traceback" not in out


def test_cli_warns_when_log_writes_fail(tmp_path, monkeypatch):
    console = Console(file=io.StringIO(), width=300, color_system=None)

    def failing_flush(self):
        self.store_failures += 1
        self.last_store_error = "database or disk is full"
        return False

    monkeypatch.setattr(ScanSession, "flush", failing_flush)
    code = cli.main(["scan", "--db", str(tmp_path / "x.db"), "-t", "1", "--no-art"], console=console,
                    scan_fn=fake_scan_fn([make_obs(rssi=-50)]))
    assert code == 0
    assert "Writing the log is failing (database or disk is full)" in console_text(console)


# -- A7: clock --------------------------------------------------------------

def test_plausible_clock_has_no_warning():
    assert implausible_clock_warning(EARLIEST_PLAUSIBLE + 1) is None


@pytest.mark.parametrize("now", [0, 86400 * 365, EARLIEST_PLAUSIBLE - 1])
def test_implausible_clock_warning(now):
    warning = implausible_clock_warning(now)
    assert warning and "timedatectl" in warning


def test_clock_watch_detects_jumps():
    wall, mono = [1000.0], [50.0]
    watch = ClockWatch(wall=lambda: wall[0], monotonic=lambda: mono[0])
    wall[0] += 30; mono[0] += 30                    # normal time passing
    assert watch.jump() == 0 and watch.warning() is None
    wall[0] += 3600                                  # NTP sets the clock forward an hour
    assert watch.jump() == 3600
    assert "jumped forward 3600s" in watch.warning()
    wall[0] -= 7200
    assert "jumped back 3600s" in watch.warning()


def test_cli_shows_clock_warning(tmp_path, monkeypatch):
    console = Console(file=io.StringIO(), width=300, color_system=None)
    monkeypatch.setattr(cli, "implausible_clock_warning", lambda: "System clock reads 1970-01-01")
    cli.main(["scan", "--db", str(tmp_path / "x.db"), "-t", "1", "--no-art"], console=console,
             scan_fn=fake_scan_fn([]))
    assert "Warning: System clock reads 1970-01-01" in console_text(console)


def test_live_view_shows_warnings():
    console = Console(file=io.StringIO(), width=200, color_system=None)
    console.print(live_view([], now=T0, elapsed=1, warnings=["Writing the log is failing (locked)"]))
    assert "Warning: Writing the log is failing (locked)" in console.file.getvalue()
