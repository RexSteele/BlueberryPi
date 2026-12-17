"""Turn raw device data into human-readable descriptions.

Sources, most specific first:
- manufacturer: the IEEE OUI of a public address, the Bluetooth SIG company ID in the
  advertised manufacturer data, or the member company a 16-bit service UUID belongs to;
- device type: the Class of Device (classic), the GAP Appearance (LE), then BlueZ's icon;
- services: names of the advertised 16-bit service and profile UUIDs.
"""
from __future__ import annotations

from typing import List, Optional

from blueberrypi import assigned
from blueberrypi.assigned import AssignedNumbers, ClassOfDevice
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


def _sig(sig: Optional[AssignedNumbers]) -> AssignedNumbers:
    return sig or assigned.default()


def company_name(company_id: int, sig: Optional[AssignedNumbers] = None) -> str:
    """'Apple, Inc.' for 0x004C; 'Company 0x1234' when the ID isn't in the table."""
    return _sig(sig).company(company_id) or f"Company 0x{company_id:04X}"


def advertised_company(record: DeviceRecord, sig: Optional[AssignedNumbers] = None) -> Optional[str]:
    """Who the device's advertisements say made it: the manufacturer-data company ID,
    else the member company owning one of its 16-bit service UUIDs."""
    sig = _sig(sig)
    if record.manufacturer_data:
        known = [cid for cid in sorted(record.manufacturer_data) if sig.company(cid)]
        return company_name(known[0] if known else min(record.manufacturer_data), sig)
    for uuid in sorted(set(record.service_uuids) | set(record.service_data)):
        owner = sig.uuid_member(uuid)
        if owner:
            return owner
    return None


def manufacturer(record: DeviceRecord, oui: Optional[OuiTable] = None,
                 sig: Optional[AssignedNumbers] = None) -> Optional[str]:
    """Best guess at who made the device, or None if nothing is known.

    When the address type is unknown and the address may be random (common on Windows
    and macOS), the advertised company is preferred, and an OUI match is marked as
    unconfirmed rather than presented as fact.
    """
    company = advertised_company(record, sig)
    if record.is_private_address:
        return company
    org = (oui or default_table()).lookup(record.address)
    if record.address_type_unknown_maybe_random:
        if company:
            return company
        return org + UNCONFIRMED_SUFFIX if org else None
    return org or company


def class_of_device(record: DeviceRecord, sig: Optional[AssignedNumbers] = None) -> Optional[ClassOfDevice]:
    if record.device_class is None:
        return None
    return _sig(sig).class_of_device(record.device_class)


def appearance(record: DeviceRecord, sig: Optional[AssignedNumbers] = None) -> Optional[str]:
    if record.appearance is None:
        return None
    return _sig(sig).appearance(record.appearance)


def device_type(record: DeviceRecord, sig: Optional[AssignedNumbers] = None) -> Optional[str]:
    """Best guess at what kind of device this is, or None if unknown."""
    cod = class_of_device(record, sig)
    if cod is not None and cod.major not in ("Uncategorized", "Miscellaneous"):
        return cod.label
    name = appearance(record, sig)
    if name:
        return name
    if record.icon:
        return _ICON_LABELS.get(record.icon, record.icon.replace("-", " ").capitalize())
    return None


def service_names(record: DeviceRecord, sig: Optional[AssignedNumbers] = None) -> List[str]:
    """Names of the advertised services/profiles that have a 16-bit assigned UUID.

    Member UUIDs are shown as '<company> service'; custom 128-bit UUIDs are left out
    (they stay in the raw ``service_uuids`` list).
    """
    sig = _sig(sig)
    names: List[str] = []
    for uuid in record.sorted_uuids() + sorted(set(record.service_data) - set(record.service_uuids)):
        value = assigned.uuid16(uuid)
        entry = sig.uuids.get(value) if value is not None else None
        if entry is None:
            continue
        name = f"{entry[0]} service" if entry[1] == "member" else entry[0]
        if name not in names:
            names.append(name)
    return names
