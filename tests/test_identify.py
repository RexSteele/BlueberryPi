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
    assert identify.manufacturer(rec, OUI) == "Company 0x004C"


def test_manufacturer_unknown_public_address_uses_company_id():
    rec = record(address="00:00:00:00:00:01", manufacturer_data={0x0006: b""})
    assert identify.manufacturer(rec, OUI) == "Company 0x0006"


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
