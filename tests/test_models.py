import pytest

from blueberrypi.models import CLASSIC, DUAL, LE, UNKNOWN, DeviceRecord
from conftest import T0, make_obs


def test_from_observation_copies_fields_and_uppercases_address():
    rec = DeviceRecord.from_observation(make_obs("aa:bb:cc:dd:ee:01", name="Phone", rssi=-50, icon="phone"))
    assert rec.address == "AA:BB:CC:DD:EE:01"
    assert rec.first_seen == rec.last_seen == T0
    assert rec.seen_count == 1
    assert rec.name == "Phone"
    assert rec.icon == "phone"
    assert (rec.rssi_last, rec.rssi_min, rec.rssi_max) == (-50, -50, -50)


def test_update_tracks_rssi_statistics():
    rec = DeviceRecord.from_observation(make_obs(rssi=-60))
    rec.update(make_obs(ts=T0 + 1, rssi=-40))
    rec.update(make_obs(ts=T0 + 2, rssi=-80))
    assert rec.rssi_last == -80
    assert rec.rssi_min == -80
    assert rec.rssi_max == -40
    assert rec.rssi_avg == pytest.approx(-60)
    assert rec.seen_count == 3
    assert rec.last_seen == T0 + 2


def test_update_without_rssi_keeps_previous_values():
    rec = DeviceRecord.from_observation(make_obs(rssi=-60))
    rec.update(make_obs(ts=T0 + 1))
    assert rec.rssi_last == -60
    assert rec.rssi_samples == 1
    assert rec.seen_count == 2


def test_update_never_forgets_known_values():
    rec = DeviceRecord.from_observation(make_obs(name="Watch", tx_power=4, device_class=0x240404))
    rec.update(make_obs(ts=T0 + 1, name=None, tx_power=None))
    rec.update(make_obs(ts=T0 + 2, name=""))
    assert rec.name == "Watch"
    assert rec.tx_power == 4
    assert rec.device_class == 0x240404


def test_update_replaces_with_newer_values():
    rec = DeviceRecord.from_observation(make_obs(name="Old", paired=False))
    rec.update(make_obs(ts=T0 + 1, name="New", paired=True))
    assert rec.name == "New"
    assert rec.paired is True


def test_update_merges_uuids_and_data():
    rec = DeviceRecord.from_observation(make_obs(
        service_uuids=("0000180F-0000-1000-8000-00805F9B34FB",),
        manufacturer_data={0x004C: b"\x01"},
        service_data={"0000FE9F-0000-1000-8000-00805F9B34FB": b"\x02"},
    ))
    rec.update(make_obs(
        ts=T0 + 1,
        service_uuids=("0000180a-0000-1000-8000-00805f9b34fb", "0000180f-0000-1000-8000-00805f9b34fb"),
        manufacturer_data={0x004C: b"\x03", 0x0006: b"\x04"},
    ))
    assert rec.sorted_uuids() == [
        "0000180a-0000-1000-8000-00805f9b34fb",
        "0000180f-0000-1000-8000-00805f9b34fb",
    ]
    assert rec.manufacturer_data == {0x004C: b"\x03", 0x0006: b"\x04"}
    assert rec.service_data == {"0000fe9f-0000-1000-8000-00805f9b34fb": b"\x02"}


def test_out_of_order_observation_extends_first_seen():
    rec = DeviceRecord.from_observation(make_obs(ts=T0 + 10))
    rec.update(make_obs(ts=T0))
    assert rec.first_seen == T0
    assert rec.last_seen == T0 + 10


def test_update_rejects_other_address():
    rec = DeviceRecord.from_observation(make_obs("AA:BB:CC:DD:EE:01"))
    with pytest.raises(ValueError):
        rec.update(make_obs("AA:BB:CC:DD:EE:02"))


def test_rssi_avg_is_none_without_samples():
    assert DeviceRecord.from_observation(make_obs()).rssi_avg is None


@pytest.mark.parametrize("address, address_type, expected", [
    ("00:1A:7D:DA:71:13", "public", False),
    ("00:1A:7D:DA:71:13", None, False),
    ("00:1A:7D:DA:71:13", "random", True),
    ("DA:A1:19:00:00:01", None, True),   # locally administered bit set (0xDA & 0x02)
    ("not-a-mac", None, False),
])
def test_is_private_address(address, address_type, expected):
    rec = DeviceRecord.from_observation(make_obs(address, address_type=address_type))
    assert rec.is_private_address is expected


@pytest.mark.parametrize("kwargs, expected", [
    ({"device_class": 0x5A020C}, CLASSIC),
    ({"address_type": "random"}, LE),
    ({"appearance": 0x00C1}, LE),
    ({"manufacturer_data": {0x004C: b""}}, LE),
    ({"service_data": {"fe9f": b""}}, LE),
    ({"tx_power": 0}, LE),
    ({"device_class": 0x5A020C, "manufacturer_data": {6: b""}}, DUAL),
    ({}, UNKNOWN),
])
def test_transport(kwargs, expected):
    assert DeviceRecord.from_observation(make_obs(**kwargs)).transport == expected
