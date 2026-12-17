"""Look up a device manufacturer from its MAC address using the IEEE OUI list."""
import csv
import os
import re

OUI_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'manufacturerOUI.csv')

# Assignments are 6 hex digits. Some rows in the CSV were damaged by a spreadsheet
# (leading zeros stripped, or turned into scientific notation like "1E+05").
# Short hex values are zero-padded back to 6 digits; anything else is skipped.
_HEX_RE = re.compile(r'^[0-9A-F]{1,6}$')

_table = None


def _load(path=OUI_CSV):
    table = {}
    try:
        with open(path, newline='', encoding='utf-8', errors='replace') as f:
            for row in csv.DictReader(f):
                assignment = (row.get('Assignment') or '').strip().upper()
                if not _HEX_RE.match(assignment):
                    continue
                table[assignment.zfill(6)] = (row.get('Organization Name') or '').strip()
    except OSError:
        pass
    return table


def getMan(macAddr):
    """Return the organisation that owns macAddr's OUI, or 'Unknown'."""
    global _table
    if _table is None:
        _table = _load()
    if not macAddr:
        return 'Unknown'
    prefix = re.sub(r'[^0-9A-Fa-f]', '', macAddr)[:6].upper()
    return _table.get(prefix) or 'Unknown'
