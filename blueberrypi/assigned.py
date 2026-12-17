"""Bluetooth SIG assigned numbers: company IDs, 16-bit UUIDs, appearance, Class of Device.

The SIG lists aren't shipped with BlueberryPi; ``blueberrypi update-tables`` downloads
them into ``tables.default_tables_dir()``. They are loaded once, on first use. Until
then every lookup returns None, and callers fall back to raw values.
"""
from __future__ import annotations

import csv
import json
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from blueberrypi.tables import default_tables_dir

# 16- and 32-bit UUIDs are shorthand for xxxxxxxx-0000-1000-8000-00805f9b34fb.
_BASE_UUID_SUFFIX = "-0000-1000-8000-00805f9b34fb"
_SHORT_UUID = re.compile(r"^(?:0x)?([0-9a-f]{4}|[0-9a-f]{8})$")
_PARENTHETICAL = re.compile(r"\s*\(.*?\)\s*$")

# Shorter labels for long CoD minor-class names, so they fit a table column.
_SHORT_LABELS = {
    "Wearable Headset Device": "Headset",
    "Hands-free Device": "Hands-free",
    "Desktop Workstation": "Desktop",
    "Server-class Computer": "Server",
    "Handheld PC/PDA (clamshell)": "Handheld PC",
    "Palm-size PC/PDA": "Palm-size PC",
    "Wearable Computer (watch size)": "Wearable computer",
    "Wired Modem or Voice Gateway": "Modem/gateway",
    "Video Display and Loudspeaker": "Display + speaker",
    "Combo Keyboard/Pointing Device": "Keyboard + mouse",
    "Pointing Device": "Mouse/pointer",
    "Heart/Pulse Rate Monitor": "Heart rate monitor",
}


def short_name(name: str) -> str:
    """'Phone (cellular, cordless, ...)' -> 'Phone'; known long names get a short label."""
    if name in _SHORT_LABELS:
        return _SHORT_LABELS[name]
    return _PARENTHETICAL.sub("", name).strip() or name


def _uncategorized(name: Optional[str]) -> bool:
    return not name or name.lower().startswith(("uncategorized", "undefined", "reserved"))


def uuid16(uuid: str) -> Optional[int]:
    """The 16-bit form of a Bluetooth UUID string, or None for a custom 128-bit UUID."""
    text = (uuid or "").strip().lower()
    if text.endswith(_BASE_UUID_SUFFIX):
        text = text[: -len(_BASE_UUID_SUFFIX)]
    match = _SHORT_UUID.match(text)
    if not match:
        return None
    value = int(match.group(1), 16)
    return value if value <= 0xFFFF else None


@dataclass(frozen=True)
class ClassOfDevice:
    """A decoded Class of Device (classic Bluetooth's 24-bit device class)."""

    value: int
    major: str
    minor: Optional[str] = None
    services: Tuple[str, ...] = field(default_factory=tuple)

    @property
    def label(self) -> str:
        """The most specific useful description, e.g. 'Smartphone' or 'Computer'."""
        return self.minor or self.major

    @property
    def description(self) -> str:
        """e.g. 'Phone / Smartphone'."""
        return f"{self.major} / {self.minor}" if self.minor else self.major


class AssignedNumbers:
    """Lookups over the SIG tables. Missing data files give empty tables, not errors."""

    def __init__(
        self,
        companies: Optional[Dict[int, str]] = None,
        uuids: Optional[Dict[int, Tuple[str, str]]] = None,
        appearance: Optional[Dict[Tuple[int, Optional[int]], str]] = None,
        class_of_device: Optional[dict] = None,
    ):
        self.companies = dict(companies or {})
        self.uuids = dict(uuids or {})
        self.appearance_names = dict(appearance or {})
        self.cod = class_of_device or {"services": {}, "major": {}}

    # -- loading -----------------------------------------------------------
    @classmethod
    def load(cls, data_dir: Optional[str] = None) -> "AssignedNumbers":
        data_dir = data_dir or default_tables_dir()

        def rows(name: str) -> List[Dict[str, str]]:
            try:
                with open(os.path.join(data_dir, name), newline="", encoding="utf-8") as f:
                    return list(csv.DictReader(f))
            except OSError:
                return []

        def hex_int(text: str) -> Optional[int]:
            try:
                return int(text, 16)
            except (TypeError, ValueError):
                return None

        companies = {}
        for row in rows("sig_company_ids.csv"):
            cid = hex_int(row.get("id"))
            if cid is not None and row.get("name"):
                companies[cid] = row["name"]
        uuids = {}
        for row in rows("sig_uuid16.csv"):
            value = hex_int(row.get("uuid"))
            if value is not None and row.get("name"):
                uuids[value] = (row["name"], row.get("source") or "")
        appearance = {}
        for row in rows("sig_appearance.csv"):
            category = hex_int(row.get("category"))
            sub = hex_int(row.get("subcategory")) if row.get("subcategory") else None
            if category is not None and row.get("name"):
                appearance[(category, sub)] = row["name"]
        try:
            with open(os.path.join(data_dir, "sig_class_of_device.json"), encoding="utf-8") as f:
                cod = json.load(f)
        except (OSError, ValueError):
            cod = None
        return cls(companies, uuids, appearance, cod)

    # -- lookups -----------------------------------------------------------
    def company(self, company_id: int) -> Optional[str]:
        """Name of the company with this Bluetooth company identifier."""
        return self.companies.get(company_id)

    def uuid_name(self, uuid: str) -> Optional[str]:
        """Name of a 16-bit service/profile/member UUID (given in any common form)."""
        value = uuid16(uuid)
        if value is None:
            return None
        entry = self.uuids.get(value)
        return entry[0] if entry else None

    def uuid_member(self, uuid: str) -> Optional[str]:
        """The member company a 16-bit UUID is registered to, if it is a member UUID."""
        value = uuid16(uuid)
        entry = self.uuids.get(value) if value is not None else None
        return entry[0] if entry and entry[1] == "member" else None

    def appearance(self, value: int) -> Optional[str]:
        """Name for a GAP Appearance value: the subcategory if known, else the category."""
        if value is None or not 0 <= value <= 0xFFFF:
            return None
        category, sub = value >> 6, value & 0x3F
        name = self.appearance_names.get((category, sub)) if sub else None
        name = name or self.appearance_names.get((category, None))
        return None if _uncategorized(name) or name == "Unknown" else name

    def class_of_device(self, value: int) -> Optional[ClassOfDevice]:
        """Decode a 24-bit Class of Device.

        Bits 13-23 are service classes, 8-12 the major class and 2-7 the minor class.
        For some major classes the minor field is split: its top ``subsplit`` bits are one
        value and the rest a sub-minor value; for Imaging the top bits are flags.
        """
        if value is None or not 0 <= value <= 0xFFFFFF or value & 0x3:
            return None
        major_info = self.cod.get("major", {}).get(str((value >> 8) & 0x1F))
        if major_info is None:
            return None
        major = short_name(major_info["name"])
        minor_field = (value >> 2) & 0x3F
        minor = self._minor(value, minor_field, major_info)
        services = tuple(
            short_name(name)
            for bit, name in sorted(self.cod.get("services", {}).items(), key=lambda kv: int(kv[0]))
            if value >> int(bit) & 1 and not _uncategorized(name)
        )
        return ClassOfDevice(value, major, minor, services)

    @staticmethod
    def _minor(value: int, minor_field: int, info: dict) -> Optional[str]:
        names: List[str] = []
        if "minor_bits" in info:  # Imaging: each bit is a flag
            names = [info["minor_bits"][bit] for bit in sorted(info["minor_bits"], key=int) if value >> int(bit) & 1]
        elif "subsplit" in info:
            low_bits = 6 - info["subsplit"]
            high, low = minor_field >> low_bits, minor_field & ((1 << low_bits) - 1)
            names = [info.get("minor", {}).get(str(high)), info.get("subminor", {}).get(str(low))]
        else:
            names = [info.get("minor", {}).get(str(minor_field))]
        useful = [short_name(n) for n in names if not _uncategorized(n)]
        return ", ".join(useful) or None


_default: Optional[AssignedNumbers] = None


def default() -> AssignedNumbers:
    """The installed tables, loaded once on first use."""
    global _default
    if _default is None:
        _default = AssignedNumbers.load()
    return _default


def reset_default() -> None:
    """Forget the loaded tables, so the next lookup reloads them (after update-tables)."""
    global _default
    _default = None
