import csv
import io
import json

from blueberrypi import export
from blueberrypi.models import DeviceRecord
from blueberrypi.oui import OuiTable
from conftest import T0, make_obs

OUI = OuiTable({"001A7D": "cyber-blue(HK)Ltd"})


def sample_records():
    headset = DeviceRecord.from_observation(make_obs(
        "00:1A:7D:DA:71:13", name="Headset", rssi=-50, address_type="public", device_class=0x240404,
        icon="audio-headset", service_uuids=("0000110b-0000-1000-8000-00805f9b34fb",
                                             "0000110e-0000-1000-8000-00805f9b34fb"),
    ))
    headset.update(make_obs("00:1A:7D:DA:71:13", ts=T0 + 10, rssi=-61))
    tag = DeviceRecord.from_observation(make_obs(
        "5A:11:22:33:44:55", ts=T0 + 2, address_type="random", appearance=0x0200,
        manufacturer_data={0x004C: b"\x12\x19"}, service_data={"fd5a": b"\x01"},
    ))
    return [headset, tag]


def test_iso_time():
    assert export.iso_time(None) is None
    text = export.iso_time(T0)
    assert text.startswith("2023-11-1")  # date depends on local timezone
    assert "T" in text and ("+" in text or "-" in text[10:])


def test_device_dict():
    headset, tag = sample_records()
    d = export.device_dict(headset, OUI)
    assert d["manufacturer"] == "cyber-blue(HK)Ltd"
    assert d["device_type"] == "Headset"
    assert d["transport"] == "classic"
    assert d["device_class"] == "0x240404"
    assert d["rssi_avg"] == 55.5 * -1
    assert d["seen_count"] == 2

    t = export.device_dict(tag, OUI)
    assert t["manufacturer"] == "Apple, Inc."
    assert t["appearance"] == "0x0200"
    assert t["transport"] == "le"
    assert t["manufacturer_data"] == {"0x004C": "1219"}
    assert t["service_data"] == {"fd5a": "01"}
    assert t["rssi_avg"] is None


def test_write_csv():
    out = io.StringIO()
    assert export.write_csv(sample_records(), out, OUI) == 2

    rows = list(csv.DictReader(io.StringIO(out.getvalue())))
    assert list(rows[0].keys()) == export.CSV_COLUMNS
    assert rows[0]["address"] == "00:1A:7D:DA:71:13"
    assert rows[0]["manufacturer"] == "cyber-blue(HK)Ltd"
    assert rows[0]["service_uuids"] == ("0000110b-0000-1000-8000-00805f9b34fb;"
                                        "0000110e-0000-1000-8000-00805f9b34fb")
    assert rows[0]["paired"] == ""
    assert rows[1]["manufacturer_data"] == "0x004C=1219"
    assert rows[1]["name"] == ""


def test_decoded_fields():
    headset, tag = sample_records()
    d = export.device_dict(headset, OUI)
    assert d["class_of_device"] == "Audio/Video / Headset"
    assert d["device_services"] == ["Rendering", "Audio"]
    assert d["services"] == ["Audio Sink", "A/V Remote Control"]
    assert d["appearance_name"] is None
    assert d["companies"] == []

    t = export.device_dict(tag, OUI)
    assert t["class_of_device"] is None
    assert t["appearance_name"] == "Tag"
    assert t["companies"] == ["Apple, Inc."]
    assert t["services"] == ["Samsung Electronics Co., Ltd. service"]   # 0xFD5A is a member UUID


def test_decoded_fields_in_csv():
    out = io.StringIO()
    export.write_csv(sample_records(), out, OUI)
    rows = list(csv.DictReader(io.StringIO(out.getvalue())))
    assert export.CSV_COLUMNS[-5:] == ["class_of_device", "device_services", "appearance_name", "services", "companies"]
    assert rows[0]["class_of_device"] == "Audio/Video / Headset"
    assert rows[0]["services"] == "Audio Sink;A/V Remote Control"
    assert rows[1]["companies"] == "Apple, Inc."


def test_write_csv_empty():
    out = io.StringIO()
    assert export.write_csv([], out) == 0
    assert out.getvalue().strip() == ",".join(export.CSV_COLUMNS)


SESSION = {"id": 3, "started_at": T0, "ended_at": None, "adapter": None, "command": "live", "version": "0.2.0"}


def test_write_json_without_sightings():
    out = io.StringIO()
    export.write_json(SESSION, sample_records(), out, OUI)
    doc = json.loads(out.getvalue())

    assert doc["session"]["id"] == 3
    assert doc["session"]["ended_at"] is None
    assert doc["session"]["device_count"] == 2
    assert [d["address"] for d in doc["devices"]] == ["00:1A:7D:DA:71:13", "5A:11:22:33:44:55"]
    assert "sightings" not in doc["devices"][0]


def test_write_json_with_sightings():
    sightings = [("00:1A:7D:DA:71:13", T0, -50), ("00:1A:7D:DA:71:13", T0 + 10, -61)]
    out = io.StringIO()
    export.write_json(SESSION, sample_records(), out, OUI, sightings=sightings)
    doc = json.loads(out.getvalue())

    assert [s[1] for s in doc["devices"][0]["sightings"]] == [-50, -61]
    assert doc["devices"][1]["sightings"] == []
