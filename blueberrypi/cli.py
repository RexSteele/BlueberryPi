"""Command-line interface: blueberrypi live | scan | sessions | export | update-tables."""
from __future__ import annotations

import argparse
import asyncio
import os
import sqlite3
import sys
import time
from typing import Callable, List, Optional, Tuple

from rich.console import Console
from rich.live import Live
from rich.table import Table
from rich.text import Text

from blueberrypi import __version__, art, assigned, export, identify, oui, scanner, tables
from blueberrypi.clock import ClockWatch, implausible_clock_warning
from blueberrypi.live import SORT_KEYS, device_table, format_age, live_view
from blueberrypi.models import DeviceRecord
from blueberrypi.scanner import ScannerError
from blueberrypi.session import DEFAULT_MAX_DEVICES, ScanFn, ScanSession, run as run_session
from blueberrypi.sanitize import safe_text
from blueberrypi.store import SessionStore, default_db_path


def _error(console: Console, message: str) -> None:
    """Print an error. The message is plain text (never markup): it may hold paths or device data."""
    console.print(Text.assemble(("Error: ", "bold red"), safe_text(message)))


SCAN_SUMMARY_ROWS = 100  # strongest devices shown after `scan`; everything is in the log/export


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} is not a whole number")
    if number <= 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return number


ART_CHOICES = ("pie", "random", "none")


def show_art(console: Console, choice: str) -> None:
    """Show the startup art picked with --art."""
    if choice == "pie":
        art.play(console)
    elif choice == "random":
        text = art.random_art()
        if text:
            console.print(text, markup=False, highlight=False)


def _positive_float(value: str) -> float:
    try:
        number = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} is not a number")
    if number <= 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="blueberrypi",
        description="Discover, watch and log nearby Bluetooth (classic + BLE) devices.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    sub.required = True

    db_opts = argparse.ArgumentParser(add_help=False)
    db_opts.add_argument("--db", default=default_db_path(),
                         help="SQLite log file (default: %(default)s; override with $BLUEBERRYPI_DB)")

    scan_opts = argparse.ArgumentParser(add_help=False, parents=[db_opts])
    scan_opts.add_argument("-a", "--adapter", help="Bluetooth adapter to use, e.g. hci1 (default: system default)")
    scan_opts.add_argument("--no-log", action="store_true", help="Do not write this session to the log")
    scan_opts.add_argument("--sighting-interval", type=_positive_float, default=1.0, metavar="SECONDS",
                           help="Log at most one signal-strength sample per device per interval (default: 1)")
    scan_opts.add_argument("--max-devices", type=_positive_int, default=DEFAULT_MAX_DEVICES, metavar="N",
                           help="Devices kept in memory; the least recently heard are moved to the log beyond "
                                "this (default: %(default)s)")
    scan_opts.add_argument("--art", choices=ART_CHOICES, default="pie",
                           help="Startup art: the transmitting blueberry pie (default), a random classic, or none")
    scan_opts.add_argument("--no-art", dest="art", action="store_const", const="none", help="Same as --art none")

    live = sub.add_parser("live", parents=[scan_opts], help="Live view of devices in range (logs by default)")
    live.add_argument("-t", "--time", type=_positive_float, default=None, metavar="SECONDS",
                      help="Stop after this many seconds (default: run until CTRL+C)")
    live.add_argument("--stale", type=_positive_float, default=30.0, metavar="SECONDS",
                      help="Dim devices not heard from for this long (default: 30)")
    live.add_argument("--sort", choices=SORT_KEYS, default="rssi", help="Sort order (default: rssi)")

    scan = sub.add_parser("scan", parents=[scan_opts], help="Scan for a fixed time and print a summary")
    scan.add_argument("-t", "--time", type=_positive_float, default=30.0, metavar="SECONDS",
                      help="How long to scan (default: 30)")

    sessions = sub.add_parser("sessions", parents=[db_opts], help="List or delete logged scan sessions")
    remove = sessions.add_mutually_exclusive_group()
    remove.add_argument("--delete", type=_positive_int, nargs="+", metavar="ID",
                        help="Permanently delete these sessions and everything logged in them")
    remove.add_argument("--older-than", type=_positive_float, metavar="DAYS",
                        help="Permanently delete sessions started more than DAYS days ago")

    exp = sub.add_parser("export", parents=[db_opts], help="Export a logged session to CSV or JSON")
    exp.add_argument("-s", "--session", default="last", help="Session id, or 'last' (default)")
    exp.add_argument("-f", "--format", choices=("csv", "json"), default="csv", help="Output format (default: csv)")
    exp.add_argument("-o", "--output", default="-", help="Output file (default: standard output)")
    exp.add_argument("--sightings", action="store_true",
                     help="JSON only: include every logged signal-strength sample")

    upd = sub.add_parser("update-tables",
                         help="Download the Bluetooth SIG and IEEE lists used to name companies, device types "
                              "and services (run once after installing)")
    upd.add_argument("--dir", default=None, metavar="DIR",
                     help=f"Where to keep the tables (default: {tables.default_tables_dir()}; "
                          "override with $BLUEBERRYPI_TABLES)")
    upd.add_argument("--from-dir", metavar="DIR",
                     help="Build from lists already downloaded to DIR instead of downloading")
    return parser


TABLES_HINT = ("The Bluetooth SIG tables aren't installed, so company names, device types and service names "
               "are limited. Run 'blueberrypi update-tables' once to download them.")


def _tables_hint() -> Optional[str]:
    return None if tables.sig_tables_installed() else TABLES_HINT


def _record_session(
    args: argparse.Namespace,
    scan_fn: ScanFn,
    on_new_device: Optional[Callable[[DeviceRecord], None]] = None,
    make_tick: Optional[Callable[[ScanSession], Callable[[], None]]] = None,
) -> Tuple[ScanSession, Optional[int], Optional[ScannerError]]:
    """Run a scan, logging to the store unless --no-log. Returns (session, session id, error).

    Raises :class:`LogOpenError` if the log can't be opened, before any scanning starts.
    """
    store = None
    session_id = None
    if not args.no_log:
        try:
            store = SessionStore(args.db)
            session_id = store.start_session(time.time(), args.adapter, args.command)
        except (sqlite3.Error, OSError) as exc:
            if store is not None:
                _close_quietly(store)
            raise LogOpenError(f"can't open the log {args.db}: {exc}. "
                               "Use --db to pick another file, or --no-log.") from exc
    session = ScanSession(store, session_id, args.sighting_interval, on_new_device, max_devices=args.max_devices)
    on_tick = make_tick(session) if make_tick else None

    error = None
    try:
        asyncio.run(run_session(session, args.time, args.adapter, on_tick=on_tick, scan_fn=scan_fn))
    except KeyboardInterrupt:
        pass
    except ScannerError as exc:
        error = exc
    finally:
        session.flush()
        if store is not None:
            try:
                store.end_session(session_id, time.time())
            except sqlite3.Error as exc:
                session.store_failures += 1
                session.last_store_error = str(exc)
            _close_quietly(store)
    return session, session_id, error


class LogOpenError(Exception):
    """The session log could not be opened or written at startup."""


def _close_quietly(store: SessionStore) -> None:
    try:
        store.close()
    except sqlite3.Error:
        pass


def _warn(console: Console, message: str) -> None:
    """Print a warning as plain text: it may hold paths or database error messages."""
    console.print(Text.assemble(("Warning: ", "bold yellow"), safe_text(message)))


def _session_warnings(session: Optional[ScanSession], clock_watch: Optional[ClockWatch]) -> List[str]:
    """Problems worth showing in the live view and after a scan."""
    warnings = []
    if session is not None and session.last_store_error:
        warnings.append(f"Writing the log is failing ({session.last_store_error}); "
                        "data is kept in memory and retried.")
    if session is not None and session.dropped_sightings:
        warnings.append(f"{session.dropped_sightings} signal samples were dropped while the log was unavailable.")
    if session is not None and session.dropped_devices:
        warnings.append(f"{session.dropped_devices} device records were dropped while the log was unavailable.")
    jump = clock_watch.warning() if clock_watch is not None else None
    if jump:
        warnings.append(jump)
    return warnings


def _report_end(console: Console, args: argparse.Namespace, session: ScanSession, session_id: Optional[int],
                error: Optional[ScannerError], clock_watch: Optional[ClockWatch] = None) -> int:
    if error is not None:
        _error(console, str(error))
        console.print("Is Bluetooth switched on, and does this user have access to it?")
    for warning in _session_warnings(session, clock_watch):
        _warn(console, warning)
    if session.store_failures and not session.last_store_error:
        _warn(console, f"{session.store_failures} log write(s) failed during the session but were retried successfully.")
    console.print(f"{session.unique_devices} devices found.")
    if session_id is not None:
        console.print(safe_text(f"Logged as session {session_id} in {args.db} "
                                f"(export with: blueberrypi export --session {session_id})"))
    return 1 if error is not None else 0


def cmd_live(args: argparse.Namespace, console: Console, scan_fn: ScanFn) -> int:
    show_art(console, args.art)
    started = time.monotonic()
    logging_to = None if args.no_log else args.db
    clock_warning = implausible_clock_warning()
    clock_watch = ClockWatch()
    startup_warnings = [w for w in (clock_warning, _tables_hint()) if w]

    with Live(console=console, auto_refresh=False) as live:
        def make_tick(session: ScanSession) -> Callable[[], None]:
            def tick() -> None:
                warnings = startup_warnings + _session_warnings(session, clock_watch)
                view = live_view(session.devices.values(), time.time(), time.monotonic() - started,
                                 args.stale, args.sort, logging_to=logging_to, width=console.width,
                                 height=console.height, seen=session.unique_devices, warnings=warnings)
                live.update(view, refresh=True)
            return tick

        session, session_id, error = _record_session(args, scan_fn, make_tick=make_tick)

    if not console.is_terminal:
        console.line()  # Live leaves the cursor at the end of the last row when output is redirected
    for warning in startup_warnings:
        _warn(console, warning)
    return _report_end(console, args, session, session_id, error, clock_watch)


def cmd_scan(args: argparse.Namespace, console: Console, scan_fn: ScanFn) -> int:
    show_art(console, args.art)
    for warning in (implausible_clock_warning(), _tables_hint()):
        if warning:
            _warn(console, warning)
    clock_watch = ClockWatch()
    console.print(f"Scanning for {args.time:g} seconds (CTRL+C to stop early)...")

    def on_new(record: DeviceRecord) -> None:
        details = [record.name or "(no name)", identify.device_type(record), identify.manufacturer(record)]
        line = f"FOUND: {record.address} - " + " - ".join(d for d in details if d)
        console.print(safe_text(line), highlight=False)  # the name comes from an untrusted device

    session, session_id, error = _record_session(args, scan_fn, on_new_device=on_new)
    if session.devices:
        console.print(device_table(session.devices.values(), time.time(), stale_after=float("inf"),
                                   width=console.width, max_rows=SCAN_SUMMARY_ROWS))
    return _report_end(console, args, session, session_id, error, clock_watch)


def _open_existing_store(console: Console, path: str) -> Optional[SessionStore]:
    if not os.path.exists(path):
        _error(console, f"no log found at {path}. Run 'blueberrypi live' or 'scan' first.")
        return None
    return SessionStore(path)


def cmd_sessions(args: argparse.Namespace, console: Console) -> int:
    store = _open_existing_store(console, args.db)
    if store is None:
        return 1
    with store:
        if args.delete or args.older_than is not None:
            return _delete_sessions(args, console, store)
        sessions = store.list_sessions()
    if not sessions:
        console.print("No sessions logged yet.")
        return 0

    table = Table(title=safe_text(f"Sessions in {args.db}"), header_style="bold")
    for column in ("ID", "Started", "Duration", "Devices", "Command", "Adapter"):
        table.add_column(column)
    for s in sessions:
        duration = "running/aborted" if s["ended_at"] is None else format_age(s["ended_at"] - s["started_at"])
        table.add_row(str(s["id"]), export.iso_time(s["started_at"]), duration, str(s["device_count"]),
                      safe_text(s["command"] or "-"), safe_text(s["adapter"] or "default"))
    console.print(table)
    return 0


def _delete_sessions(args: argparse.Namespace, console: Console, store: SessionStore) -> int:
    if args.older_than is not None:
        targets = store.sessions_started_before(time.time() - args.older_than * 86400)
    else:
        targets = args.delete
    deleted = store.delete_sessions(targets)
    missing = sorted(set(targets) - set(deleted))
    if missing:
        console.print(f"No such session: {', '.join(map(str, missing))}")
    if deleted:
        store.compact()
        console.print(f"Deleted {len(deleted)} session(s): {', '.join(map(str, deleted))}")
    elif not missing:
        console.print("No sessions to delete.")
    return 1 if missing and not deleted else 0


def cmd_export(args: argparse.Namespace, console: Console) -> int:
    store = _open_existing_store(console, args.db)
    if store is None:
        return 1
    with store:
        session_id = store.resolve_session(args.session)
        if session_id is None:
            _error(console, f"no session {args.session!r} in {args.db}")
            return 1
        session = store.get_session(session_id)
        records = store.load_devices(session_id)
        sightings = store.load_sightings(session_id) if args.sightings else None

    if args.sightings and args.format != "json":
        console.print("[yellow]Note:[/] --sightings only applies to JSON export; ignoring it.")

    out = sys.stdout if args.output == "-" else open(args.output, "w", newline="", encoding="utf-8")
    try:
        if args.format == "csv":
            export.write_csv(records, out)
        else:
            export.write_json(session, records, out, sightings=sightings)
    finally:
        if out is not sys.stdout:
            out.close()
    if args.output != "-":
        console.print(safe_text(f"Exported {len(records)} devices from session {session_id} to {args.output}"))
    return 0


def cmd_update_tables(args: argparse.Namespace, console: Console) -> int:
    out_dir = args.dir or tables.default_tables_dir()
    if args.from_dir is None:
        console.print("Downloading the Bluetooth SIG assigned numbers and the IEEE OUI registry...")

    def log(message: str) -> None:
        console.print(safe_text(message), highlight=False)

    try:
        counts = tables.update(out_dir, args.from_dir, log=log)
    except OSError as exc:  # network errors (URLError is an OSError), missing files, permissions
        _error(console, f"couldn't build the tables: {exc}. Nothing was changed.")
        return 1
    except (ValueError, KeyError, TypeError, AttributeError, RuntimeError) as exc:
        _error(console, f"a downloaded list wasn't in the expected format ({exc!r}). Nothing was changed.")
        return 1
    assigned.reset_default()
    oui.reset_default()
    console.print(safe_text(
        f"Saved to {out_dir}: {counts['companies']:,} companies, {counts['uuid16']:,} UUIDs, "
        f"{counts['appearance']:,} appearance values, {counts['cod_major']} device classes, "
        f"{counts['oui']:,} OUI prefixes."))
    return 0


def main(argv: Optional[List[str]] = None, console: Optional[Console] = None,
         scan_fn: ScanFn = scanner.scan) -> int:
    args = build_parser().parse_args(argv)
    # Status messages go to stderr so `export` output on stdout can be piped cleanly.
    console = console or Console(stderr=args.command == "export")
    try:
        if args.command == "live":
            return cmd_live(args, console, scan_fn)
        if args.command == "scan":
            return cmd_scan(args, console, scan_fn)
    except LogOpenError as exc:
        _error(console, str(exc))
        return 1
    if args.command == "sessions":
        return cmd_sessions(args, console)
    if args.command == "export":
        return cmd_export(args, console)
    if args.command == "update-tables":
        return cmd_update_tables(args, console)
    raise AssertionError(f"unhandled command {args.command}")  # pragma: no cover


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
