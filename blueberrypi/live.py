"""Rendering of device tables for the live view and end-of-scan summaries."""
from __future__ import annotations

from typing import Any, Callable, Iterable, List, Optional

from rich import box
from rich.console import Group
from rich.table import Table
from rich.text import Text

from blueberrypi import identify
from blueberrypi.models import DeviceRecord
from blueberrypi.oui import OuiTable
from blueberrypi.sanitize import clean, safe_text

SORT_KEYS = ("rssi", "first", "last", "name", "address")
COMPACT_BELOW = 110  # console widths narrower than this get the compact table


def format_age(seconds: float) -> str:
    """Compact 'time ago': 5s, 3m12s, 2h05m."""
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes, secs = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m{secs:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes:02d}m"


def _as_safe_text(getter: Callable[[DeviceRecord], Any]) -> Callable[[DeviceRecord], Text]:
    return lambda record: safe_text(getter(record))


def sort_records(records: Iterable[DeviceRecord], key: str = "rssi") -> List[DeviceRecord]:
    """Sort records for display. 'rssi' puts the strongest signal first, unknown RSSI last."""
    records = list(records)
    if key == "rssi":
        return sorted(records, key=lambda r: (r.rssi_last is None, -(r.rssi_last or 0), r.address))
    if key == "first":
        return sorted(records, key=lambda r: (r.first_seen, r.address))
    if key == "last":
        return sorted(records, key=lambda r: (-r.last_seen, r.address))
    if key == "name":
        return sorted(records, key=lambda r: ((r.name or "￿").lower(), r.address))
    if key == "address":
        return sorted(records, key=lambda r: r.address)
    raise ValueError(f"unknown sort key {key!r}; expected one of {SORT_KEYS}")


def device_table(
    records: Iterable[DeviceRecord],
    now: float,
    stale_after: float = 30.0,
    sort: str = "rssi",
    oui: Optional[OuiTable] = None,
    title: Optional[str] = None,
    width: Optional[int] = None,
) -> Table:
    """A table of devices. Devices not heard from for ``stale_after`` seconds are dimmed.

    If ``width`` (the console width) is below ``COMPACT_BELOW``, the Link, Avg and First
    columns are left out so each device still fits on one line, e.g. over SSH to the Pi.
    """
    compact = width is not None and width < COMPACT_BELOW
    table = Table(title=title, expand=False, header_style="bold", box=box.SIMPLE_HEAD,
                  padding=(0, 1), collapse_padding=True)
    # (header, value getter, column options); text columns truncate instead of wrapping.
    columns = [
        ("Address", lambda r: r.address, dict(no_wrap=True, min_width=17)),
        ("Name", lambda r: r.name or "-",
         dict(no_wrap=True, overflow="ellipsis", min_width=6, max_width=14 if compact else 24)),
        ("Type", lambda r: identify.device_type(r) or "-",
         dict(no_wrap=True, overflow="ellipsis", min_width=4, max_width=10 if compact else 16)),
        ("Manufacturer", lambda r: identify.manufacturer(r, oui) or "-",
         dict(no_wrap=True, overflow="ellipsis", min_width=8, max_width=16 if compact else 28)),
        ("Link", lambda r: r.transport, dict(no_wrap=True), "full"),
        ("RSSI", lambda r: "-" if r.rssi_last is None else str(r.rssi_last),
         dict(justify="right", no_wrap=True, min_width=4)),
        ("Avg", lambda r: "-" if r.rssi_avg is None else f"{r.rssi_avg:.0f}",
         dict(justify="right", no_wrap=True, min_width=4), "full"),
        ("Seen", lambda r: str(r.seen_count), dict(justify="right", no_wrap=True, min_width=4)),
        ("First", lambda r: format_age(now - r.first_seen), dict(justify="right", no_wrap=True, min_width=5), "full"),
        ("Last", lambda r: format_age(now - r.last_seen), dict(justify="right", no_wrap=True, min_width=5)),
    ]
    columns = [c for c in columns if not (compact and len(c) == 4)]


    # Cells are Text objects, never markup strings: names come from untrusted devices.
    for header, _, options in (c[:3] for c in columns):
        table.add_column(header, **options)
    columns = [(c[0], _as_safe_text(c[1])) for c in columns]
    for record in sort_records(records, sort):
        stale = now - record.last_seen > stale_after
        table.add_row(*(getter(record) for _, getter, *_ in columns), style="dim" if stale else None)
    return table


def live_view(
    records: Iterable[DeviceRecord],
    now: float,
    elapsed: float,
    stale_after: float = 30.0,
    sort: str = "rssi",
    oui: Optional[OuiTable] = None,
    logging_to: Optional[str] = None,
    width: Optional[int] = None,
) -> Group:
    """The full live screen: a status line above the device table."""
    records = list(records)
    in_range = sum(1 for r in records if now - r.last_seen <= stale_after)
    status = Text.assemble(
        ("BlueberryPi live", "bold blue"),
        f"  |  {in_range} in range, {len(records)} seen  |  running {format_age(elapsed)}",
        f"  |  logging to {clean(logging_to)}" if logging_to else "  |  not logging",
        "  |  CTRL+C to stop",
    )
    return Group(status, device_table(records, now, stale_after, sort, oui, width=width))
