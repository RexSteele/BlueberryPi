"""Bluetooth SIG lookups: company IDs, UUIDs, appearance and Class of Device decoding."""
import pytest

from blueberrypi import assigned
from blueberrypi.assigned import AssignedNumbers, short_name, uuid16


@pytest.fixture
def sig():
    return assigned.default()


# -- UUID forms --------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("0000180f-0000-1000-8000-00805f9b34fb", 0x180F),
    ("0000180F-0000-1000-8000-00805F9B34FB", 0x180F),
    ("180f", 0x180F),
    ("0x110B", 0x110B),
    ("0000fe2c-0000-1000-8000-00805f9b34fb", 0xFE2C),
    ("6e400001-b5a3-f393-e0a9-e50e24dcca9e", None),   # custom 128-bit (Nordic UART)
    ("0001180f-0000-1000-8000-00805f9b34fb", None),   # 32-bit, not in the 16-bit tables
    ("", None),
    ("not a uuid", None),
])
def test_uuid16(text, expected):
    assert uuid16(text) == expected


# -- the bundled tables --------------------------------------------------------

def test_fixture_tables_loaded(sig):
    # conftest builds these from tests/fixtures/sig_sources
    assert len(sig.companies) == 4
    assert len(sig.uuids) == 11
    assert len(sig.cod["major"]) == 10


@pytest.mark.parametrize("cid,name", [(0x004C, "Apple, Inc."), (0x0006, "Microsoft"), (0x00E0, "Google")])
def test_company(sig, cid, name):
    assert sig.company(cid) == name


def test_unknown_company(sig):
    assert sig.company(0xFFFF) is None
    assert AssignedNumbers().company(0x004C) is None


@pytest.mark.parametrize("uuid,name", [
    ("0000180f-0000-1000-8000-00805f9b34fb", "Battery"),
    ("0000180a-0000-1000-8000-00805f9b34fb", "Device Information"),
    ("0000110b-0000-1000-8000-00805f9b34fb", "Audio Sink"),       # classic profile
    ("0000111e-0000-1000-8000-00805f9b34fb", "Hands-Free"),
    ("00001124-0000-1000-8000-00805f9b34fb", "HID"),
    ("0000fe2c-0000-1000-8000-00805f9b34fb", "Google LLC"),       # member UUID
])
def test_uuid_names(sig, uuid, name):
    assert sig.uuid_name(uuid) == name


def test_uuid_member(sig):
    assert sig.uuid_member("0000fe2c-0000-1000-8000-00805f9b34fb") == "Google LLC"
    assert sig.uuid_member("0000180f-0000-1000-8000-00805f9b34fb") is None   # a GATT service, not a member
    assert sig.uuid_member("6e400001-b5a3-f393-e0a9-e50e24dcca9e") is None


@pytest.mark.parametrize("value,name", [
    (0x00C2, "Smartwatch"),        # Watch / Smartwatch
    (0x00C0, "Watch"),             # category only
    (0x03C1, "Keyboard"),          # HID / Keyboard
    (0x0941, "Earbud"),            # Wearable audio device / Earbud
    (0x0040, "Phone"),
    (0x0000, None),                # Unknown
    (0x00FF, "Watch"),             # unassigned subcategory falls back to the category
])
def test_appearance(sig, value, name):
    assert sig.appearance(value) == name


@pytest.mark.parametrize("value", [-1, 0x10000, None])
def test_appearance_out_of_range(sig, value):
    assert sig.appearance(value) is None


# -- Class of Device -------------------------------------------------------------

@pytest.mark.parametrize("value,major,minor,services", [
    (0x5A020C, "Phone", "Smartphone", ("Networking", "Capturing", "Object Transfer", "Telephony")),
    (0x240404, "Audio/Video", "Headset", ("Rendering", "Audio")),
    (0x200418, "Audio/Video", "Headphones", ("Audio",)),
    (0x0C010C, "Computer", "Laptop", ("Rendering", "Capturing")),
    (0x002540, "Peripheral", "Keyboard", ("Limited Discoverable Mode",)),    # split minor field
    (0x002580, "Peripheral", "Mouse/pointer", ("Limited Discoverable Mode",)),
    (0x000508, "Peripheral", "Gamepad", ()),                                 # sub-minor only
    (0x0005C0, "Peripheral", "Keyboard + mouse", ()),
    (0x000680, "Imaging", "Printer", ()),                                    # minor bit flags
    (0x0006C0, "Imaging", "Scanner, Printer", ()),
    (0x000300, "LAN/Network Access Point", "Fully available", ()),
    (0x000704, "Wearable", "Wristwatch", ()),
    (0x00090C, "Health", "Weighing Scale", ()),
    (0x001F00, "Uncategorized", None, ()),
    (0x000100, "Computer", None, ()),                                        # uncategorized minor
])
def test_class_of_device(sig, value, major, minor, services):
    cod = sig.class_of_device(value)
    assert (cod.major, cod.minor, cod.services) == (major, minor, services)
    assert cod.label == (minor or major)


def test_class_of_device_description(sig):
    assert sig.class_of_device(0x5A020C).description == "Phone / Smartphone"
    assert sig.class_of_device(0x001F00).description == "Uncategorized"


@pytest.mark.parametrize("value", [None, -1, 0x1000000, 0x5A020D, 0x001A00])
def test_class_of_device_invalid(sig, value):
    # out of range, wrong format bits (bits 0-1 must be 00), or an unassigned major class
    assert sig.class_of_device(value) is None


def test_short_name():
    assert short_name("Phone (cellular, cordless, pay phone, modem, ...)") == "Phone"
    assert short_name("Wearable Headset Device") == "Headset"
    assert short_name("Audio") == "Audio"


def test_missing_data_dir_gives_empty_tables(tmp_path):
    empty = AssignedNumbers.load(str(tmp_path))
    assert empty.company(0x004C) is None
    assert empty.uuid_name("180f") is None
    assert empty.appearance(0x00C2) is None
    assert empty.class_of_device(0x5A020C) is None


def test_load_ignores_bad_rows(tmp_path):
    (tmp_path / "sig_company_ids.csv").write_text("id,name\n0x004C,Apple\nnot-hex,Bad\n0x0006,\n", encoding="utf-8")
    (tmp_path / "sig_class_of_device.json").write_text("{not json", encoding="utf-8")
    sig = AssignedNumbers.load(str(tmp_path))
    assert sig.companies == {0x004C: "Apple"}
    assert sig.class_of_device(0x5A020C) is None
