"""Regression tests for the low-severity adversarial findings.

A8: on Windows/macOS (no address type), an OUI match on a possibly-random address is not presented as fact.
A9: logged sessions can be deleted, and deleted addresses don't stay in the file.
"""
import io
import time

import pytest
from rich.console import Console

from blueberrypi import cli, identify
from blueberrypi.models import DeviceRecord
from blueberrypi.oui import OuiTable
from blueberrypi.store import SessionStore
from conftest import T0, console_text, make_obs

OUI = OuiTable({"001A7D": "cyber-blue(HK)Ltd", "4C5767": "Example Corp", "C0FFEE": "Coffee Inc"})


def record(**kwargs) -> DeviceRecord:
    return DeviceRecord.from_observation(make_obs(**kwargs))


# -- A8 ---------------------------------------------------------------------

@pytest.mark.parametrize("address,expected", [
    ("00:1A:7D:DA:71:13", False),   # top bits 00: public or non-resolvable, can't tell
    ("4C:57:67:00:00:01", True),    # 01: resolvable private pattern
    ("C0:FF:EE:00:00:01", True),    # 11: static random pattern
    ("80:00:00:00:00:01", False),   # 10: reserved, not a random pattern
])
def test_maybe_random_by_top_bits(address, expected):
    assert record(address=address).address_type_unknown_maybe_random is expected


def test_known_address_type_is_trusted():
    assert not record(address="C0:FF:EE:00:00:01", address_type="public").address_type_unknown_maybe_random


def test_classic_devices_are_never_random():
    assert not record(address="C0:FF:EE:00:00:01", device_class=0x5A020C).address_type_unknown_maybe_random


def test_unconfirmed_oui_is_marked():
    assert identify.manufacturer(record(address="C0:FF:EE:00:00:01"), OUI) == "Coffee Inc (unconfirmed)"


def test_company_id_preferred_over_unconfirmed_oui():
    rec = record(address="4C:57:67:00:00:01", manufacturer_data={0x004C: b""})
    assert identify.manufacturer(rec, OUI) == "Company 0x004C"


def test_public_address_on_linux_still_uses_oui():
    rec = record(address="C0:FF:EE:00:00:01", address_type="public", manufacturer_data={0x004C: b""})
    assert identify.manufacturer(rec, OUI) == "Coffee Inc"


def test_unknown_maybe_random_without_match_is_none():
    assert identify.manufacturer(record(address="C1:00:00:00:00:01"), OUI) is None


# -- A9 ---------------------------------------------------------------------

def make_db(path, ages_days):
    now = time.time()
    with SessionStore(str(path)) as store:
        for i, age in enumerate(ages_days):
            sid = store.start_session(now - age * 86400)
            store.upsert_device(sid, record(address=f"AA:BB:CC:DD:EE:{i:02X}", name=f"Secret phone {i}"))
            store.add_sighting(sid, f"AA:BB:CC:DD:EE:{i:02X}", now, -50)
            store.end_session(sid, now)


def run_cli(argv):
    console = Console(file=io.StringIO(), width=200, color_system=None)
    code = cli.main(argv, console=console)
    return code, console_text(console)


def test_delete_sessions_cascades(tmp_path):
    db = tmp_path / "log.db"
    make_db(db, [1, 2, 3])
    code, out = run_cli(["sessions", "--db", str(db), "--delete", "1", "3"])
    assert code == 0
    assert "Deleted 2 session(s): 1, 3" in out
    with SessionStore(str(db)) as store:
        assert [s["id"] for s in store.list_sessions()] == [2]
        assert store.load_devices(1) == []
        assert store.load_sightings(3) == []
        assert len(store.load_devices(2)) == 1


def test_delete_missing_session(tmp_path):
    db = tmp_path / "log.db"
    make_db(db, [1])
    code, out = run_cli(["sessions", "--db", str(db), "--delete", "9"])
    assert code == 1
    assert "No such session: 9" in out


def test_delete_older_than(tmp_path):
    db = tmp_path / "log.db"
    make_db(db, [40, 10, 0.1])
    code, out = run_cli(["sessions", "--db", str(db), "--older-than", "30"])
    assert code == 0
    assert "Deleted 1 session(s): 1" in out
    code, out = run_cli(["sessions", "--db", str(db), "--older-than", "30"])
    assert "No sessions to delete." in out


def test_deleted_names_do_not_linger_in_file(tmp_path):
    db = tmp_path / "log.db"
    make_db(db, [1, 1])
    run_cli(["sessions", "--db", str(db), "--delete", "1"])
    data = db.read_bytes()
    assert b"Secret phone 0" not in data
    assert b"Secret phone 1" in data


def test_deleted_names_do_not_linger_in_wal_while_open(tmp_path):
    db = tmp_path / "log.db"
    make_db(db, [1, 1])
    with SessionStore(str(db)) as store:            # held open, so the WAL isn't removed on close
        store.delete_sessions([1])
        store.compact()
        wal = tmp_path / "log.db-wal"
        leftovers = (wal.read_bytes() if wal.exists() else b"") + db.read_bytes()
        assert b"Secret phone 0" not in leftovers
        assert b"Secret phone 1" in leftovers


def test_delete_options_are_exclusive(tmp_path):
    with pytest.raises(SystemExit):
        cli.main(["sessions", "--delete", "1", "--older-than", "3"])
