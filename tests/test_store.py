import os
import sqlite3

import pytest

from blueberrypi import __version__
from blueberrypi.models import DeviceRecord
from blueberrypi.store import SCHEMA_VERSION, SessionStore, default_db_path
from conftest import T0, make_obs


@pytest.fixture
def store():
    with SessionStore(":memory:") as s:
        yield s


def full_record():
    rec = DeviceRecord.from_observation(make_obs(
        "AA:BB:CC:DD:EE:01", name="Headset", rssi=-55, tx_power=4, address_type="public",
        device_class=0x240404, appearance=0x0941, icon="audio-headset", paired=True, connected=False,
        service_uuids=("0000110b-0000-1000-8000-00805f9b34fb",),
        manufacturer_data={0x004C: b"\x01\x02"}, service_data={"fe9f": b"\xff"},
    ))
    rec.update(make_obs("AA:BB:CC:DD:EE:01", ts=T0 + 5, rssi=-65))
    return rec


def test_device_round_trip(store):
    sid = store.start_session(T0, adapter="hci0", command="scan")
    original = full_record()
    store.upsert_device(sid, original)
    store.commit()

    [loaded] = store.load_devices(sid)
    assert loaded == original


def test_round_trip_with_unknown_values(store):
    sid = store.start_session(T0)
    original = DeviceRecord.from_observation(make_obs())
    store.upsert_device(sid, original)
    [loaded] = store.load_devices(sid)
    assert loaded == original
    assert loaded.paired is None


def test_upsert_updates_existing_device(store):
    sid = store.start_session(T0)
    rec = DeviceRecord.from_observation(make_obs(rssi=-50))
    store.upsert_device(sid, rec)
    rec.update(make_obs(ts=T0 + 1, rssi=-40, name="Later"))
    store.upsert_device(sid, rec)

    [loaded] = store.load_devices(sid)
    assert loaded.name == "Later"
    assert loaded.seen_count == 2


def test_devices_are_kept_per_session(store):
    first = store.start_session(T0)
    second = store.start_session(T0 + 100)
    store.upsert_device(first, DeviceRecord.from_observation(make_obs("AA:BB:CC:DD:EE:01")))
    store.upsert_device(second, DeviceRecord.from_observation(make_obs("AA:BB:CC:DD:EE:01", ts=T0 + 100)))
    store.upsert_device(second, DeviceRecord.from_observation(make_obs("AA:BB:CC:DD:EE:02", ts=T0 + 101)))

    assert [d.address for d in store.load_devices(first)] == ["AA:BB:CC:DD:EE:01"]
    assert [d.address for d in store.load_devices(second)] == ["AA:BB:CC:DD:EE:01", "AA:BB:CC:DD:EE:02"]


def test_sessions_listing(store):
    sid = store.start_session(T0, adapter="hci1", command="live")
    store.upsert_device(sid, DeviceRecord.from_observation(make_obs()))
    store.end_session(sid, T0 + 60)

    [session] = store.list_sessions()
    assert session["id"] == sid
    assert session["started_at"] == T0
    assert session["ended_at"] == T0 + 60
    assert session["adapter"] == "hci1"
    assert session["command"] == "live"
    assert session["version"] == __version__
    assert session["device_count"] == 1


def test_resolve_session(store):
    assert store.resolve_session("last") is None
    first = store.start_session(T0)
    second = store.start_session(T0 + 1)
    assert store.resolve_session("last") == second
    assert store.resolve_session("LAST") == second
    assert store.resolve_session(str(first)) == first
    assert store.resolve_session(first) == first
    assert store.resolve_session("999") is None
    assert store.resolve_session("abc") is None


def test_sightings(store):
    sid = store.start_session(T0)
    store.add_sighting(sid, "aa:bb:cc:dd:ee:02", T0 + 2, -70)
    store.add_sighting(sid, "AA:BB:CC:DD:EE:01", T0 + 1, -60)
    store.add_sighting(sid, "AA:BB:CC:DD:EE:01", T0 + 3, None)

    assert store.load_sightings(sid) == [
        ("AA:BB:CC:DD:EE:01", T0 + 1, -60),
        ("AA:BB:CC:DD:EE:02", T0 + 2, -70),
        ("AA:BB:CC:DD:EE:01", T0 + 3, None),
    ]
    assert store.load_sightings(sid, "aa:bb:cc:dd:ee:02") == [("AA:BB:CC:DD:EE:02", T0 + 2, -70)]


def test_file_database_creates_directory_and_persists(tmp_path):
    path = tmp_path / "nested" / "dir" / "log.db"
    with SessionStore(str(path)) as s:
        sid = s.start_session(T0)
        s.upsert_device(sid, DeviceRecord.from_observation(make_obs()))
    assert path.exists()

    with SessionStore(str(path)) as s:
        assert len(s.load_devices(sid)) == 1

    conn = sqlite3.connect(str(path))
    assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    conn.close()


def test_default_db_path(monkeypatch, tmp_path):
    monkeypatch.setenv("BLUEBERRYPI_DB", str(tmp_path / "x.db"))
    assert default_db_path() == str(tmp_path / "x.db")

    monkeypatch.delenv("BLUEBERRYPI_DB")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert default_db_path() == os.path.join(str(tmp_path), "blueberrypi", "blueberrypi.db")

    monkeypatch.delenv("XDG_DATA_HOME")
    assert default_db_path().endswith(os.path.join(".local", "share", "blueberrypi", "blueberrypi.db"))
