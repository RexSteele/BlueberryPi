"""Turn raw device data into human-readable descriptions.

Phase 1 keeps this small: manufacturer from the OUI table (or the BLE company ID for
private addresses) and device type from BlueZ's icon hint. Phase 2 adds the Bluetooth SIG
lookup tables (company IDs, service UUIDs, appearance, Class of Device).
"""
from __future__ import annotations

from typing import Optional

from blueberrypi.models import DeviceRecord
from blueberrypi.oui import OuiTable, default_table

# BlueZ derives an icon name from the Class of Device / Appearance. Map it to friendlier text.
_ICON_LABELS = {
    "audio-card": "Audio device",
    "audio-headphones": "Headphones",
    "audio-headset": "Headset",
    "camera-photo": "Camera",
    "camera-video": "Video camera",
    "computer": "Computer",
    "input-gaming": "Game controller",
    "input-keyboard": "Keyboard",
    "input-mouse": "Mouse",
    "input-tablet": "Tablet / pen",
    "modem": "Modem",
    "multimedia-player": "Media player",
    "network-wireless": "Network device",
    "phone": "Phone",
    "printer": "Printer",
    "scanner": "Scanner",
    "video-display": "Display / TV",
}


UNCONFIRMED_SUFFIX = " (unconfirmed)"


def manufacturer(record: DeviceRecord, oui: Optional[OuiTable] = None) -> Optional[str]:
    """Best guess at who made the device, or None if nothing is known.

    When the address type is unknown and the address may be random (common on Windows
    and macOS), the advertised company ID is preferred, and an OUI match is marked as
    unconfirmed rather than presented as fact.
    """
    company = f"Company 0x{min(record.manufacturer_data):04X}" if record.manufacturer_data else None
    if record.is_private_address:
        return company
    org = (oui or default_table()).lookup(record.address)
    if record.address_type_unknown_maybe_random:
        if company:
            return company
        return org + UNCONFIRMED_SUFFIX if org else None
    return org or company


def device_type(record: DeviceRecord) -> Optional[str]:
    """Best guess at what kind of device this is, or None if unknown."""
    if record.icon:
        return _ICON_LABELS.get(record.icon, record.icon.replace("-", " ").capitalize())
    return None
