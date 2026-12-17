"""SQLite log of scan sessions, the devices seen in each, and their signal-strength history."""
from __future__ import annotations

import json
import os
import sqlite3
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union

from blueberrypi import __version__
from blueberrypi.models import DeviceRecord

SCHEMA_VERSION = 1
BUSY_TIMEOUT_SECONDS = 1.0

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  REAL NOT NULL,
    ended_at    REAL,
    adapter     TEXT,
    command     TEXT,
    version     TEXT
);
CREATE TABLE IF NOT EXISTS devices (
    session_id        INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    address           TEXT NOT NULL,
    first_seen        REAL NOT NULL,
    last_seen         REAL NOT NULL,
    seen_count        INTEGER NOT NULL,
    name              TEXT,
    rssi_last         INTEGER,
    rssi_min          INTEGER,
    rssi_max          INTEGER,
    rssi_total        INTEGER NOT NULL,
    rssi_samples      INTEGER NOT NULL,
    tx_power          INTEGER,
    address_type      TEXT,
    device_class      INTEGER,
    appearance        INTEGER,
    icon              TEXT,
    paired            INTEGER,
    connected         INTEGER,
    service_uuids     TEXT NOT NULL,  -- JSON list
    manufacturer_data TEXT NOT NULL,  -- JSON {company id: hex payload}
    service_data      TEXT NOT NULL,  -- JSON {service uuid: hex payload}
    PRIMARY KEY (session_id, address)
);
CREATE TABLE IF NOT EXISTS sightings (
    session_id  INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    address     TEXT NOT NULL,
    ts          REAL NOT NULL,
    rssi        INTEGER
);
CREATE INDEX IF NOT EXISTS sightings_by_device ON sightings(session_id, address, ts);
"""

_DEVICE_COLUMNS = (
    "address", "first_seen", "last_seen", "seen_count", "name", "rssi_last", "rssi_min", "rssi_max",
    "rssi_total", "rssi_samples", "tx_power", "address_type", "device_class", "appearance", "icon",
    "paired", "connected", "service_uuids", "manufacturer_data", "service_data",
)


def default_db_path() -> str:
    """$BLUEBERRYPI_DB, else $XDG_DATA_HOME/blueberrypi/blueberrypi.db (~/.local/share by default)."""
    override = os.environ.get("BLUEBERRYPI_DB")
    if override:
        return override
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(data_home, "blueberrypi", "blueberrypi.db")


def _bool_or_none(value: Any) -> Optional[bool]:
    return None if value is None else bool(value)


def record_to_row(record: DeviceRecord) -> Tuple[Any, ...]:
    values: Dict[str, Any] = {name: getattr(record, name) for name in _DEVICE_COLUMNS
                              if name not in ("service_uuids", "manufacturer_data", "service_data")}
    values["paired"] = None if record.paired is None else int(record.paired)
    values["connected"] = None if record.connected is None else int(record.connected)
    values["service_uuids"] = json.dumps(record.sorted_uuids())
    values["manufacturer_data"] = json.dumps({str(k): v.hex() for k, v in sorted(record.manufacturer_data.items())})
    values["service_data"] = json.dumps({k: v.hex() for k, v in sorted(record.service_data.items())})
    return tuple(values[name] for name in _DEVICE_COLUMNS)


def record_from_row(row: sqlite3.Row) -> DeviceRecord:
    return DeviceRecord(
        address=row["address"],
        first_seen=row["first_seen"],
        last_seen=row["last_seen"],
        seen_count=row["seen_count"],
        name=row["name"],
        rssi_last=row["rssi_last"],
        rssi_min=row["rssi_min"],
        rssi_max=row["rssi_max"],
        rssi_total=row["rssi_total"],
        rssi_samples=row["rssi_samples"],
        tx_power=row["tx_power"],
        address_type=row["address_type"],
        device_class=row["device_class"],
        appearance=row["appearance"],
        icon=row["icon"],
        paired=_bool_or_none(row["paired"]),
        connected=_bool_or_none(row["connected"]),
        service_uuids=set(json.loads(row["service_uuids"])),
        manufacturer_data={int(k): bytes.fromhex(v) for k, v in json.loads(row["manufacturer_data"]).items()},
        service_data={k: bytes.fromhex(v) for k, v in json.loads(row["service_data"]).items()},
    )


class SessionStore:
    """Thin wrapper around the SQLite database. Not thread-safe; use from one thread."""

    def __init__(self, path: str, busy_timeout: float = BUSY_TIMEOUT_SECONDS):
        self.path = path
        if path != ":memory:":
            directory = os.path.dirname(os.path.abspath(path))
            os.makedirs(directory, exist_ok=True)
        # A short busy timeout: writes happen on the event loop, so waiting long for a lock
        # held by another process would freeze scanning. Callers handle sqlite3.Error instead.
        self._conn = sqlite3.connect(path, timeout=busy_timeout)
        self._conn.row_factory = sqlite3.Row
        if path != ":memory:":
            # WAL: commits append to a log instead of rewriting pages, so they are cheaper and
            # gentler on SD cards, and readers (sessions/export) never block the scanner.
            # synchronous=NORMAL is crash-safe in WAL mode; a power cut loses at most the last commit.
            self._conn.execute("PRAGMA journal_mode = WAL")
            self._conn.execute("PRAGMA synchronous = NORMAL")
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(_SCHEMA)
        self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        self._conn.commit()

    # -- context manager -------------------------------------------------
    def __enter__(self) -> "SessionStore":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        try:
            self._conn.commit()
        finally:
            self._conn.close()

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    # -- writing -----------------------------------------------------------
    def start_session(self, started_at: float, adapter: Optional[str] = None, command: Optional[str] = None) -> int:
        cur = self._conn.execute(
            "INSERT INTO sessions (started_at, adapter, command, version) VALUES (?, ?, ?, ?)",
            (started_at, adapter, command, __version__),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def end_session(self, session_id: int, ended_at: float) -> None:
        self._conn.execute("UPDATE sessions SET ended_at = ? WHERE id = ?", (ended_at, session_id))
        self._conn.commit()

    def upsert_device(self, session_id: int, record: DeviceRecord) -> None:
        columns = ", ".join(("session_id",) + _DEVICE_COLUMNS)
        placeholders = ", ".join("?" * (len(_DEVICE_COLUMNS) + 1))
        updates = ", ".join(f"{c} = excluded.{c}" for c in _DEVICE_COLUMNS if c != "address")
        self._conn.execute(
            f"INSERT INTO devices ({columns}) VALUES ({placeholders}) "
            f"ON CONFLICT(session_id, address) DO UPDATE SET {updates}",
            (session_id,) + record_to_row(record),
        )

    def add_sightings(self, session_id: int, sightings: Iterable[Tuple[str, float, Optional[int]]]) -> None:
        """Insert many (address, timestamp, rssi) sightings in one statement."""
        self._conn.executemany(
            "INSERT INTO sightings (session_id, address, ts, rssi) VALUES (?, ?, ?, ?)",
            [(session_id, address.upper(), ts, rssi) for address, ts, rssi in sightings],
        )

    def add_sighting(self, session_id: int, address: str, ts: float, rssi: Optional[int]) -> None:
        self._conn.execute(
            "INSERT INTO sightings (session_id, address, ts, rssi) VALUES (?, ?, ?, ?)",
            (session_id, address.upper(), ts, rssi),
        )

    # -- reading -----------------------------------------------------------
    # -- deleting ------------------------------------------------------------
    def delete_sessions(self, session_ids: Iterable[int]) -> List[int]:
        """Delete sessions with their devices and sightings. Returns the ids that existed."""
        deleted = []
        for session_id in sorted(set(session_ids)):
            cur = self._conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            if cur.rowcount:
                deleted.append(session_id)
        self._conn.commit()
        return deleted

    def sessions_started_before(self, ts: float) -> List[int]:
        rows = self._conn.execute("SELECT id FROM sessions WHERE started_at < ? ORDER BY id", (ts,)).fetchall()
        return [row["id"] for row in rows]

    def compact(self) -> None:
        """Rewrite the file so deleted rows (device addresses) don't linger in free pages.

        In WAL mode, old copies of pages can also sit in the -wal file until a checkpoint,
        so the log is checkpointed into the main file and truncated afterwards.
        """
        self._conn.commit()
        self._conn.execute("VACUUM")
        self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def list_sessions(self) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT s.*, (SELECT COUNT(*) FROM devices d WHERE d.session_id = s.id) AS device_count "
            "FROM sessions s ORDER BY s.id"
        ).fetchall()
        return [dict(row) for row in rows]

    def get_session(self, session_id: int) -> Optional[Dict[str, Any]]:
        row = self._conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return dict(row) if row else None

    def resolve_session(self, ref: Union[str, int]) -> Optional[int]:
        """Turn 'last' or a numeric id into a session id that exists, or None."""
        if str(ref).lower() == "last":
            row = self._conn.execute("SELECT MAX(id) AS id FROM sessions").fetchone()
            return row["id"] if row and row["id"] is not None else None
        try:
            session_id = int(ref)
        except ValueError:
            return None
        return session_id if self.get_session(session_id) else None

    def load_devices(self, session_id: int) -> List[DeviceRecord]:
        rows = self._conn.execute(
            "SELECT * FROM devices WHERE session_id = ? ORDER BY first_seen, address", (session_id,)
        ).fetchall()
        return [record_from_row(row) for row in rows]

    def load_device(self, session_id: int, address: str) -> Optional[DeviceRecord]:
        row = self._conn.execute(
            "SELECT * FROM devices WHERE session_id = ? AND address = ?", (session_id, address.upper())
        ).fetchone()
        return record_from_row(row) if row else None

    def load_sightings(self, session_id: int, address: Optional[str] = None) -> List[Tuple[str, float, Optional[int]]]:
        """Return (address, timestamp, rssi) tuples in time order."""
        if address is None:
            rows = self._conn.execute(
                "SELECT address, ts, rssi FROM sightings WHERE session_id = ? ORDER BY ts", (session_id,)
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT address, ts, rssi FROM sightings WHERE session_id = ? AND address = ? ORDER BY ts",
                (session_id, address.upper()),
            ).fetchall()
        return [(row["address"], row["ts"], row["rssi"]) for row in rows]
