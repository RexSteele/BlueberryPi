"""Export logged sessions to CSV or JSON for later review."""
from __future__ import annotations

import csv
import datetime
import json
from typing import IO, Any, Dict, Iterable, List, Optional, Sequence, Tuple

from blueberrypi import identify
from blueberrypi.models import DeviceRecord
from blueberrypi.oui import OuiTable
from blueberrypi.sanitize import clean

CSV_COLUMNS = [
    "address", "name", "manufacturer", "device_type", "transport", "address_type",
    "device_class", "appearance", "icon", "first_seen", "last_seen", "seen_count",
    "rssi_last", "rssi_min", "rssi_avg", "rssi_max", "tx_power", "paired", "connected",
    "service_uuids", "manufacturer_data", "service_data",
    # decoded with the Bluetooth SIG tables (phase 2); appended so existing columns keep their order
    "class_of_device", "device_services", "appearance_name", "services", "companies",
]

Sighting = Tuple[str, float, Optional[int]]


def iso_time(ts: Optional[float]) -> Optional[str]:
    """Local ISO-8601 timestamp with offset, to the second."""
    if ts is None:
        return None
    return datetime.datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def _hex_or_none(value: Optional[int], width: int) -> Optional[str]:
    return None if value is None else f"0x{value:0{width}X}"


def device_dict(record: DeviceRecord, oui: Optional[OuiTable] = None) -> Dict[str, Any]:
    """A JSON-friendly description of a device record."""
    avg = record.rssi_avg
    cod = identify.class_of_device(record)
    return {
        "address": record.address,
        "name": record.name,
        "manufacturer": identify.manufacturer(record, oui),
        "device_type": identify.device_type(record),
        "transport": record.transport,
        "address_type": record.address_type,
        "device_class": _hex_or_none(record.device_class, 6),
        "appearance": _hex_or_none(record.appearance, 4),
        "icon": record.icon,
        "first_seen": iso_time(record.first_seen),
        "last_seen": iso_time(record.last_seen),
        "seen_count": record.seen_count,
        "rssi_last": record.rssi_last,
        "rssi_min": record.rssi_min,
        "rssi_avg": None if avg is None else round(avg, 1),
        "rssi_max": record.rssi_max,
        "tx_power": record.tx_power,
        "paired": record.paired,
        "connected": record.connected,
        "service_uuids": record.sorted_uuids(),
        "manufacturer_data": {f"0x{k:04X}": v.hex() for k, v in sorted(record.manufacturer_data.items())},
        "service_data": {k: v.hex() for k, v in sorted(record.service_data.items())},
        "class_of_device": cod.description if cod else None,
        "device_services": list(cod.services) if cod else [],
        "appearance_name": identify.appearance(record),
        "services": identify.service_names(record),
        "companies": [identify.company_name(cid) for cid in sorted(record.manufacturer_data)],
    }


# Text starting with one of these is run as a formula by Excel / LibreOffice / Sheets.
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, list):
        value = ";".join(value)
    elif isinstance(value, dict):
        value = ";".join(f"{k}={v}" for k, v in value.items())
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        # Device names are attacker-controlled: '=HYPERLINK(...)' must stay text (OWASP CSV injection).
        return "'" + value
    return value


def write_csv(records: Iterable[DeviceRecord], out: IO[str], oui: Optional[OuiTable] = None) -> int:
    """Write one row per device. Returns the number of rows written."""
    writer = csv.DictWriter(out, fieldnames=CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    count = 0
    for record in records:
        row = device_dict(record, oui)
        writer.writerow({col: _printable(_csv_cell(row[col])) for col in CSV_COLUMNS})
        count += 1
    return count


def _printable(value: Any) -> Any:
    """Strip control characters from text: CSV is often viewed in a terminal (export to stdout)."""
    return clean(value) if isinstance(value, str) else value


def write_json(
    session: Dict[str, Any],
    records: Sequence[DeviceRecord],
    out: IO[str],
    oui: Optional[OuiTable] = None,
    sightings: Optional[Sequence[Sighting]] = None,
) -> None:
    """Write the session and its devices as one JSON document.

    If ``sightings`` is given, each device gets a ``sightings`` list of [timestamp, rssi].
    """
    by_address: Dict[str, List[List[Any]]] = {}
    for address, ts, rssi in sightings or ():
        by_address.setdefault(address, []).append([iso_time(ts), rssi])

    devices = []
    for record in records:
        entry = device_dict(record, oui)
        if sightings is not None:
            entry["sightings"] = by_address.get(record.address, [])
        devices.append(entry)

    document = {
        "session": {
            "id": session.get("id"),
            "started_at": iso_time(session.get("started_at")),
            "ended_at": iso_time(session.get("ended_at")),
            "adapter": session.get("adapter"),
            "command": session.get("command"),
            "version": session.get("version"),
            "device_count": len(devices),
        },
        "devices": devices,
    }
    json.dump(document, out, indent=2)
    out.write("\n")
