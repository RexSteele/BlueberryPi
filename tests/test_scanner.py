import asyncio

import pytest

from blueberrypi import scanner
from blueberrypi.scanner import ScannerError, observation_from_bleak
from conftest import T0, FakeScanner, fake_adv, fake_device

BLUEZ_PROPS = {
    "Address": "AA:BB:CC:DD:EE:01",
    "AddressType": "public",
    "Name": "Props Name",
    "Class": 0x5A020C,
    "Icon": "phone",
    "Appearance": 0x0040,
    "Paired": True,
    "Connected": False,
    "RSSI": -70,
    "TxPower": 8,
    "UUIDs": ["0000110A-0000-1000-8000-00805F9B34FB"],
    "ManufacturerData": {0x0075: b"\x01\x02"},
    "ServiceData": {"0000FEF3-0000-1000-8000-00805F9B34FB": b"\x03"},
}


def test_observation_prefers_advertisement_values():
    device = fake_device("aa:bb:cc:dd:ee:01", name="Device Name", props=BLUEZ_PROPS)
    adv = fake_adv(local_name="Adv Name", rssi=-42, tx_power=2,
                   manufacturer_data={0x004C: bytearray(b"\x10")},
                   service_uuids=["0000180F-0000-1000-8000-00805F9B34FB"],
                   service_data={"0000FE9F-0000-1000-8000-00805F9B34FB": b"\x04"})
    obs = observation_from_bleak(device, adv, T0)

    assert obs.address == "AA:BB:CC:DD:EE:01"
    assert obs.timestamp == T0
    assert obs.name == "Adv Name"
    assert obs.rssi == -42
    assert obs.tx_power == 2
    assert obs.manufacturer_data == {0x004C: b"\x10"}
    assert isinstance(obs.manufacturer_data[0x004C], bytes)
    assert obs.service_uuids == ("0000180f-0000-1000-8000-00805f9b34fb",)
    assert obs.service_data == {"0000fe9f-0000-1000-8000-00805f9b34fb": b"\x04"}
    # BlueZ-only properties come from the device details.
    assert obs.address_type == "public"
    assert obs.device_class == 0x5A020C
    assert obs.icon == "phone"
    assert obs.appearance == 0x0040
    assert obs.paired is True
    assert obs.connected is False


def test_observation_falls_back_to_bluez_props():
    obs = observation_from_bleak(fake_device("AA:BB:CC:DD:EE:01", props=BLUEZ_PROPS), fake_adv(), T0)
    assert obs.name == "Props Name"
    assert obs.rssi == -70
    assert obs.tx_power == 8
    assert obs.service_uuids == ("0000110a-0000-1000-8000-00805f9b34fb",)
    assert obs.manufacturer_data == {0x0075: b"\x01\x02"}
    assert obs.service_data == {"0000fef3-0000-1000-8000-00805f9b34fb": b"\x03"}


def test_observation_without_bluez_details():
    """On non-Linux backends there are no BlueZ props; fields are simply None/empty."""
    obs = observation_from_bleak(fake_device("AA:BB:CC:DD:EE:01", name="Dev"), fake_adv(rssi=-60), T0)
    assert obs.name == "Dev"
    assert obs.rssi == -60
    assert obs.device_class is None
    assert obs.address_type is None
    assert obs.manufacturer_data == {}
    assert obs.service_uuids == ()


def test_observation_treats_bleak_missing_rssi_as_unknown():
    obs = observation_from_bleak(fake_device("AA:BB:CC:DD:EE:01", props={}), fake_adv(rssi=-127), T0)
    assert obs.rssi is None


def test_observation_missing_adv_rssi_falls_back_to_props():
    obs = observation_from_bleak(fake_device("AA:BB:CC:DD:EE:01", props={"RSSI": -66}), fake_adv(rssi=-127), T0)
    assert obs.rssi == -66


def test_observation_keeps_zero_values():
    obs = observation_from_bleak(fake_device("AA:BB:CC:DD:EE:01", props={"TxPower": 8}), fake_adv(tx_power=0), T0)
    assert obs.tx_power == 0


def _factory(holder, **kwargs):
    def make(callback, adapter):
        holder["scanner"] = FakeScanner(callback, adapter, **kwargs)
        return holder["scanner"]
    return make


def test_scan_reports_observations_and_stops_after_duration():
    holder = {}
    seen = []
    emit = [(fake_device("AA:BB:CC:DD:EE:01"), fake_adv(rssi=-50)),
            (fake_device("AA:BB:CC:DD:EE:02"), fake_adv(rssi=-60))]

    asyncio.run(scanner.scan(seen.append, duration=0.01, adapter="hci1",
                             scanner_factory=_factory(holder, emit=emit), clock=lambda: T0))

    assert [o.address for o in seen] == ["AA:BB:CC:DD:EE:01", "AA:BB:CC:DD:EE:02"]
    assert all(o.timestamp == T0 for o in seen)
    assert holder["scanner"].adapter == "hci1"
    assert holder["scanner"].started and holder["scanner"].stopped


def test_scan_stops_when_event_is_set():
    holder = {}

    async def main():
        stop = asyncio.Event()
        task = asyncio.ensure_future(scanner.scan(lambda o: None, duration=None, stop_event=stop,
                                                  scanner_factory=_factory(holder)))
        await asyncio.sleep(0.01)
        assert not task.done()
        stop.set()
        await asyncio.wait_for(task, timeout=1)

    asyncio.run(main())
    assert holder["scanner"].stopped


def test_scan_stops_scanner_when_cancelled():
    holder = {}

    async def main():
        task = asyncio.ensure_future(scanner.scan(lambda o: None, duration=None, scanner_factory=_factory(holder)))
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
    assert holder["scanner"].stopped


def test_scan_wraps_start_errors():
    holder = {}
    with pytest.raises(ScannerError, match="Bluetooth adapter not found"):
        asyncio.run(scanner.scan(lambda o: None, duration=0.01,
                                 scanner_factory=_factory(holder, fail_start=OSError("Bluetooth adapter not found"))))


def test_scan_passes_scanner_errors_through():
    holder = {}
    with pytest.raises(ScannerError, match="bleak is not installed"):
        asyncio.run(scanner.scan(lambda o: None, duration=0.01,
                                 scanner_factory=_factory(holder, fail_start=ScannerError("bleak is not installed"))))


def test_bleak_scanner_factory_requests_classic_and_le(monkeypatch):
    bleak = pytest.importorskip("bleak")
    captured = {}

    class RecordingScanner:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(bleak, "BleakScanner", RecordingScanner)
    cb = lambda d, a: None  # noqa: E731
    scanner.bleak_scanner_factory(cb, "hci1")
    assert captured["detection_callback"] is cb
    assert captured["scanning_mode"] == "active"
    assert captured["bluez"] == {"filters": {"Transport": "auto"}, "adapter": "hci1"}

    captured.clear()
    scanner.bleak_scanner_factory(cb, None)
    assert captured["bluez"] == {"filters": {"Transport": "auto"}}


def test_bleak_scanner_factory_builds_a_real_scanner():
    """Constructing (not starting) a real BleakScanner validates our arguments on any OS."""
    pytest.importorskip("bleak")
    assert scanner.bleak_scanner_factory(lambda d, a: None, "hci1") is not None
