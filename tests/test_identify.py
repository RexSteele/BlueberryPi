import pytest

from blueberrypi import identify
from blueberrypi.models import DeviceRecord
from blueberrypi.oui import OuiTable
from conftest import make_obs

OUI = OuiTable({"001A7D": "cyber-blue(HK)Ltd"})


def record(**kwargs):
    return DeviceRecord.from_observation(make_obs(**kwargs))


def test_manufacturer_from_oui_for_public_address():
    assert identify.manufacturer(record(address="00:1A:7D:DA:71:13"), OUI) == "cyber-blue(HK)Ltd"


def test_manufacturer_ignores_oui_for_random_address():
    rec = record(address="00:1A:7D:DA:71:13", address_type="random")
    assert identify.manufacturer(rec, OUI) is None


def test_manufacturer_falls_back_to_company_id():
    rec = record(address="5A:00:00:00:00:01", address_type="random", manufacturer_data={0x004C: b"", 0x0075: b""})
    assert identify.manufacturer(rec, OUI) == "Apple, Inc."


def test_manufacturer_unknown_public_address_uses_company_id():
    rec = record(address="00:00:00:00:00:01", manufacturer_data={0x0006: b""})
    assert identify.manufacturer(rec, OUI) == "Microsoft"


def test_manufacturer_none_when_nothing_known():
    assert identify.manufacturer(record(address="00:00:00:00:00:01"), OUI) is None


@pytest.mark.parametrize("icon, expected", [
    ("phone", "Phone"),
    ("audio-headset", "Headset"),
    ("input-keyboard", "Keyboard"),
    ("some-new-icon", "Some new icon"),
    (None, None),
])
def test_device_type_from_icon(icon, expected):
    assert identify.device_type(record(icon=icon)) == expected


# -- phase 2: SIG tables ------------------------------------------------------

def test_unknown_company_id_is_shown_as_hex():
    rec = record(address="5A:00:00:00:00:01", address_type="random", manufacturer_data={0xFFFE: b""})
    assert identify.manufacturer(rec, OUI).startswith(("Company 0xFFFE", identify.company_name(0xFFFE)))
    assert identify.company_name(0x7FFF, identify.AssignedNumbers()) == "Company 0x7FFF"


def test_known_company_id_preferred_over_unknown_one():
    rec = record(address="5A:00:00:00:00:01", address_type="random",
                 manufacturer_data={0x0001: b"", 0x004C: b""})
    sig = identify.AssignedNumbers(companies={0x004C: "Apple, Inc."})
    assert identify.manufacturer(rec, OUI, sig) == "Apple, Inc."


def test_manufacturer_from_member_service_uuid():
    # e.g. Google Fast Pair advertises service data for member UUID 0xFE2C, without manufacturer data
    rec = record(address="5A:00:00:00:00:01", address_type="random",
                 service_data={"0000fe2c-0000-1000-8000-00805f9b34fb": b"\x00"})
    assert identify.manufacturer(rec, OUI) == "Google LLC"


def test_oui_still_wins_for_public_addresses():
    rec = record(address="00:1A:7D:DA:71:13", address_type="public", manufacturer_data={0x004C: b""})
    assert identify.manufacturer(rec, OUI) == "cyber-blue(HK)Ltd"


@pytest.mark.parametrize("kwargs, expected", [
    (dict(device_class=0x5A020C, icon="phone"), "Smartphone"),           # CoD beats the icon
    (dict(device_class=0x240404, icon="audio-headset"), "Headset"),
    (dict(appearance=0x00C2), "Smartwatch"),                               # LE appearance
    (dict(appearance=0x0941, icon="audio-headset"), "Earbud"),
    (dict(device_class=0x001F00, appearance=0x03C1), "Keyboard"),          # uncategorized CoD -> appearance
    (dict(device_class=0x001F00, icon="computer"), "Computer"),            # -> icon
    (dict(appearance=0x0000, icon="phone"), "Phone"),                      # unknown appearance -> icon
])
def test_device_type_precedence(kwargs, expected):
    assert identify.device_type(record(**kwargs)) == expected


def test_service_names():
    rec = record(service_uuids=("0000180f-0000-1000-8000-00805f9b34fb", "0000110b-0000-1000-8000-00805f9b34fb",
                                "6e400001-b5a3-f393-e0a9-e50e24dcca9e"),
                 service_data={"0000fe2c-0000-1000-8000-00805f9b34fb": b"\x00",
                               "0000180f-0000-1000-8000-00805f9b34fb": b"\x50"})
    assert identify.service_names(rec) == ["Audio Sink", "Battery", "Google LLC service"]


def test_service_names_empty():
    assert identify.service_names(record()) == []
