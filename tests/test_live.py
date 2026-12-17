import io

import pytest
from rich.console import Console

from blueberrypi.live import device_table, format_age, live_view, sort_records
from blueberrypi.models import DeviceRecord
from blueberrypi.oui import OuiTable
from conftest import T0, make_obs


def render(renderable) -> str:
    console = Console(file=io.StringIO(), width=220, color_system=None)
    console.print(renderable)
    return console.file.getvalue()


def rec(address, ts=T0, **kwargs):
    return DeviceRecord.from_observation(make_obs(address, ts=ts, **kwargs))


@pytest.mark.parametrize("seconds, expected", [
    (0, "0s"), (-3, "0s"), (59.9, "59s"), (60, "1m00s"), (192, "3m12s"), (3600, "1h00m"), (7500, "2h05m"),
])
def test_format_age(seconds, expected):
    assert format_age(seconds) == expected


RECORDS = [
    rec("AA:00:00:00:00:03", ts=T0 + 2, name="charlie", rssi=-70),
    rec("AA:00:00:00:00:01", ts=T0 + 1, name="Alpha", rssi=-40),
    rec("AA:00:00:00:00:02", ts=T0 + 3),
]


@pytest.mark.parametrize("key, expected", [
    ("rssi", ["01", "03", "02"]),   # strongest first, unknown RSSI last
    ("first", ["01", "03", "02"]),
    ("last", ["02", "03", "01"]),
    ("name", ["01", "03", "02"]),   # case-insensitive, unnamed last
    ("address", ["01", "02", "03"]),
])
def test_sort_records(key, expected):
    assert [r.address[-2:] for r in sort_records(RECORDS, key)] == expected


def test_sort_records_rejects_unknown_key():
    with pytest.raises(ValueError):
        sort_records(RECORDS, "colour")


def test_device_table_contents():
    oui = OuiTable({"001A7D": "cyber-blue(HK)Ltd"})
    headset = rec("00:1A:7D:DA:71:13", name="Headset", rssi=-50, device_class=0x240404, icon="audio-headset")
    text = render(device_table([headset], now=T0 + 75, oui=oui, stale_after=1000))
    for expected in ("00:1A:7D:DA:71:13", "Headset", "cyber-blue(HK)Ltd", "classic", "-50", "1m15s"):
        assert expected in text


def test_device_table_stays_readable_at_80_columns():
    long = rec("AA:00:00:00:00:01", name="A Very Long Bluetooth Device Name Indeed", rssi=-40,
               icon="audio-headset", manufacturer_data={0x004C: b""})
    console = Console(file=io.StringIO(), width=80, color_system=None)
    console.print(device_table([long], now=T0 + 5, width=80))
    text = console.file.getvalue()
    assert all(len(line.rstrip()) <= 80 for line in text.splitlines())
    header = [line for line in text.splitlines() if "Address" in line][0]
    for column in ("Name", "Type", "Manufacturer", "RSSI", "Seen", "Last"):
        assert column in header
    for dropped in ("Avg", "First", "Link"):
        assert dropped not in header
    row = [line for line in text.splitlines() if "AA:00:00:00:00:01" in line]
    assert len(row) == 1, "each device should stay on one line"
    assert "A Very" in row[0]
    assert "Headset" in row[0]
    assert "Company" in row[0]
    assert "-40" in row[0]


def test_device_table_full_layout_when_wide():
    text = render(device_table([rec("AA:00:00:00:00:01", rssi=-40)], now=T0, width=200))
    header = [line for line in text.splitlines() if "Address" in line][0]
    for column in ("Link", "Avg", "First"):
        assert column in header


def test_device_table_dims_stale_devices():
    fresh = rec("AA:00:00:00:00:01", ts=T0 + 50)
    stale = rec("AA:00:00:00:00:02", ts=T0)
    table = device_table([fresh, stale], now=T0 + 60, stale_after=30, sort="address")
    assert [row.style for row in table.rows] == [None, "dim"]


def test_device_table_placeholders_for_unknowns():
    text = render(device_table([rec("AA:00:00:00:00:01")], now=T0))
    row = [line for line in text.splitlines() if "AA:00:00:00:00:01" in line][0]
    assert row.count(" - ") >= 4


def test_live_view_status_line():
    records = [rec("AA:00:00:00:00:01", ts=T0 + 50), rec("AA:00:00:00:00:02", ts=T0)]
    text = render(live_view(records, now=T0 + 60, elapsed=125, stale_after=30, logging_to="/tmp/x.db"))
    assert "1 in range, 2 seen" in text
    assert "running 2m05s" in text
    assert "logging to /tmp/x.db" in text

    assert "not logging" in render(live_view([], now=T0, elapsed=0))
