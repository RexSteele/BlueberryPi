"""Regression tests for the high-severity adversarial findings.

A3: a flood of spoofed addresses must not grow memory or redraw cost without bound.
A4: attacker-chosen names must not become spreadsheet formulas in CSV exports.
"""
import csv
import io
import random

import pytest
from rich.console import Console

from blueberrypi import cli, export
from blueberrypi.live import device_table, live_view, sort_records
from blueberrypi.models import DeviceRecord
from blueberrypi.session import DEFAULT_MAX_DEVICES, ScanSession
from blueberrypi.store import SessionStore
from conftest import T0, console_text, fake_scan_fn, make_obs


def addr(i: int) -> str:
    return "5A:00:00:%02X:%02X:%02X" % (i >> 16 & 255, i >> 8 & 255, i & 255)


@pytest.fixture
def store():
    with SessionStore(":memory:") as s:
        yield s


# -- A3: bounded memory ----------------------------------------------------

def test_default_cap():
    assert ScanSession().max_devices == DEFAULT_MAX_DEVICES


@pytest.mark.parametrize("bad", [0, -5])
def test_cap_must_be_positive(bad):
    with pytest.raises(ValueError):
        ScanSession(max_devices=bad)


def test_flood_is_capped_and_counted():
    session = ScanSession(max_devices=100)
    for i in range(10_000):
        session.handle(make_obs(addr(i), ts=T0 + i, rssi=-80))
    assert len(session.devices) == 100
    assert session.unique_devices == 10_000
    assert session.evicted_count == 9_900
    # the most recently heard devices are the ones kept
    assert set(session.devices) == {addr(i) for i in range(9_900, 10_000)}


def test_hearing_a_device_again_protects_it_from_eviction():
    session = ScanSession(max_devices=3)
    for i in range(3):
        session.handle(make_obs(addr(i), ts=T0 + i))
    session.handle(make_obs(addr(0), ts=T0 + 10))   # 0 is now the most recent
    session.handle(make_obs(addr(99), ts=T0 + 11))  # evicts 1, the least recent
    assert list(session.devices) == [addr(2), addr(0), addr(99)]


def test_evicted_device_is_written_and_reloaded_without_losing_history(store):
    sid = store.start_session(T0)
    found = []
    session = ScanSession(store, sid, max_devices=2, on_new_device=lambda r: found.append(r.address))
    session.handle(make_obs(addr(1), ts=T0, rssi=-40, name="Keep me"))
    session.handle(make_obs(addr(1), ts=T0 + 1, rssi=-60))
    session.handle(make_obs(addr(2), ts=T0 + 2))
    session.handle(make_obs(addr(3), ts=T0 + 3))      # evicts addr(1)
    assert addr(1) not in session.devices
    assert store.load_device(sid, addr(1)) is None    # written at the next flush, not in the callback
    session.flush()
    assert store.load_device(sid, addr(1)).seen_count == 2

    session.handle(make_obs(addr(1), ts=T0 + 4, rssi=-50))  # heard again: reloaded, not new
    rec = session.devices[addr(1)]
    assert rec.seen_count == 3
    assert rec.name == "Keep me"
    assert rec.first_seen == T0
    assert (rec.rssi_min, rec.rssi_max) == (-60, -40)
    assert found == [addr(1), addr(2), addr(3)]       # no second "FOUND" for addr(1)
    assert session.unique_devices == 3

    session.flush()
    assert {r.address for r in store.load_devices(sid)} == {addr(1), addr(2), addr(3)}


def test_without_store_evicted_devices_are_forgotten():
    session = ScanSession(max_devices=1)
    session.handle(make_obs(addr(1), ts=T0))
    session.handle(make_obs(addr(2), ts=T0 + 1))
    assert session.handle(make_obs(addr(1), ts=T0 + 2)) is True
    assert session.unique_devices == 3  # counted again: nothing to reload from


def test_unlimited_when_cap_is_none():
    session = ScanSession(max_devices=None)
    for i in range(500):
        session.handle(make_obs(addr(i), ts=T0 + i))
    assert len(session.devices) == 500
    assert session.evicted_count == 0


# -- A3: bounded redraw cost -----------------------------------------------

RECORDS = [DeviceRecord.from_observation(make_obs(addr(i), ts=T0 + random.Random(i).random() * 100,
                                                  rssi=-random.Random(i).randrange(30, 99),
                                                  name=f"dev{random.Random(i).randrange(1000)}"))
           for i in range(300)]


@pytest.mark.parametrize("key", ["rssi", "first", "last", "name", "address"])
@pytest.mark.parametrize("limit", [0, 1, 25, 300, 1000])
def test_sort_with_limit_matches_full_sort(key, limit):
    assert sort_records(RECORDS, key, limit) == sort_records(RECORDS, key)[:limit]


def test_device_table_shows_only_max_rows_with_caption():
    table = device_table(RECORDS, now=T0 + 100, max_rows=20)
    assert table.row_count == 20
    assert table.caption == "+280 more not shown (sorted by rssi)"
    strongest = sort_records(RECORDS, "rssi")[0]
    console = Console(file=io.StringIO(), width=200, color_system=None)
    console.print(table)
    assert strongest.address in console.file.getvalue()


def test_device_table_without_overflow_has_no_caption():
    table = device_table(RECORDS[:5], now=T0, max_rows=20)
    assert table.row_count == 5
    assert table.caption is None


def test_live_view_fits_the_terminal_height():
    console = Console(file=io.StringIO(), width=200, height=30, color_system=None)
    console.print(live_view(RECORDS, now=T0 + 100, elapsed=5, height=30, seen=12345))
    lines = console.file.getvalue().splitlines()
    assert len(lines) <= 30
    assert "12345 seen" in lines[0]
    assert "more not shown" in console.file.getvalue()


def test_cli_max_devices_option(tmp_path):
    console = Console(file=io.StringIO(), width=200, color_system=None)
    observations = [make_obs(addr(i), ts=T0 + i, rssi=-70) for i in range(50)]
    code = cli.main(["scan", "--db", str(tmp_path / "x.db"), "-t", "1", "--no-art", "--max-devices", "10"],
                    console=console, scan_fn=fake_scan_fn(observations))
    assert code == 0
    assert "50 devices found." in console_text(console)
    with SessionStore(str(tmp_path / "x.db")) as s:
        assert len(s.load_devices(1)) == 50   # evicted devices are all in the log


@pytest.mark.parametrize("value", ["0", "-1", "ten"])
def test_cli_rejects_bad_max_devices(value):
    with pytest.raises(SystemExit):
        cli.main(["scan", "--max-devices", value])


# -- A4: CSV formula injection ---------------------------------------------

@pytest.mark.parametrize("value", ["\t=1", "\r=1", ["=cmd", "b"], {"=k": "v"}])
def test_formula_guard_on_cells(value):
    assert export._csv_cell(value).startswith("'")


@pytest.mark.parametrize("name,expected", [
    ('=HYPERLINK("https://evil.example","Click")', '\'=HYPERLINK("https://evil.example","Click")'),
    ("+1+1", "'+1+1"),
    ("-2+3", "'-2+3"),
    ("@SUM(A1)", "'@SUM(A1)"),
    ("\t=1", "'?=1"),   # guarded first, then the control character is replaced
    ("\r=1", "'?=1"),
])
def test_formula_names_are_neutralised(name, expected):
    out = io.StringIO()
    export.write_csv([DeviceRecord.from_observation(make_obs(name=name, rssi=-50))], out)
    row = next(csv.DictReader(io.StringIO(out.getvalue())))
    assert row["name"] == expected
    assert row["rssi_last"] == "-50"  # numbers are untouched, even negative ones


def test_ordinary_names_are_untouched():
    out = io.StringIO()
    export.write_csv([DeviceRecord.from_observation(make_obs(name="Rex's Pixel = phone"))], out)
    row = next(csv.DictReader(io.StringIO(out.getvalue())))
    assert row["name"] == "Rex's Pixel = phone"
