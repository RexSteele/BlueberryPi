"""Manufacturer lookup from a MAC address using the IEEE MA-L (OUI) registry CSV."""
from __future__ import annotations

import csv
import os
import re
from typing import Dict, Optional

from blueberrypi.tables import OUI_TABLE_FILE, default_tables_dir

# A copy of the IEEE registry ships with the package; `blueberrypi update-tables` writes a
# fresher one to the tables directory, which is preferred when present.
DEFAULT_OUI_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", OUI_TABLE_FILE)

# Assignments are 6 hex digits. The tables are built from the IEEE registry by
# blueberrypi.tables; for older or hand-edited CSVs (where a spreadsheet may have
# stripped leading zeros), short hex values are zero-padded back to 6 digits and anything
# else is skipped.
_ASSIGNMENT_RE = re.compile(r"^[0-9A-F]{1,6}$")
_NON_HEX_RE = re.compile(r"[^0-9A-Fa-f]")


def normalize_prefix(address: str) -> str:
    """Return the first 6 hex digits of a MAC address, upper-case, separators removed."""
    return _NON_HEX_RE.sub("", address or "")[:6].upper()


class OuiTable:
    """In-memory OUI -> organisation lookup."""

    def __init__(self, entries: Optional[Dict[str, str]] = None):
        self._entries: Dict[str, str] = dict(entries or {})

    def __len__(self) -> int:
        return len(self._entries)

    @classmethod
    def load(cls, path: str = DEFAULT_OUI_CSV) -> "OuiTable":
        """Load an IEEE-format CSV (columns 'Assignment' and 'Organization Name').

        A missing file gives an empty table rather than an error.
        """
        entries: Dict[str, str] = {}
        try:
            with open(path, newline="", encoding="utf-8", errors="replace") as f:
                for row in csv.DictReader(f):
                    assignment = (row.get("Assignment") or "").strip().upper()
                    if not _ASSIGNMENT_RE.match(assignment):
                        continue
                    org = (row.get("Organization Name") or "").strip()
                    if org:
                        entries[assignment.zfill(6)] = org
        except OSError:
            pass
        return cls(entries)

    def lookup(self, address: str) -> Optional[str]:
        """Return the organisation owning the address's OUI, or None."""
        prefix = normalize_prefix(address)
        if len(prefix) < 6:
            return None
        return self._entries.get(prefix)


_default: Optional[OuiTable] = None


def default_csv_path() -> str:
    """The updated table in the tables directory if there is one, else the bundled copy."""
    updated = os.path.join(default_tables_dir(), OUI_TABLE_FILE)
    return updated if os.path.isfile(updated) else DEFAULT_OUI_CSV


def default_table() -> OuiTable:
    """The OUI table, loaded once on first use."""
    global _default
    if _default is None:
        _default = OuiTable.load(default_csv_path())
    return _default


def reset_default() -> None:
    """Forget the loaded table, so the next lookup reloads it (after update-tables)."""
    global _default
    _default = None
