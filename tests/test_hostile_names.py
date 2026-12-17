"""Regression tests for hostile advertisement data (adversarial review, critical findings).

Anyone in Bluetooth range chooses their device name. It must never crash BlueberryPi or
reach the terminal as markup or control sequences.
"""
import csv
import io
import json

import pytest
from rich.console import Console

from blueberrypi import cli, export
from blueberrypi.live import device_table, live_view
from blueberrypi.models import DeviceRecord
from conftest import T0, console_text, fake_scan_fn, make_obs

MARKUP_NAMES = ["[/]", "[/oops]", "[bold red]PWNED[/]", "[link=https://evil.example]click[/link]"]
ESCAPE_NAMES = ["\x1b]0;window title hijack\x07X", "\x1b[2J\x1b[HX", "\x1b]52;c;ZXZpbA==\x07", "\x9b2J"]
RAW_ESCAPES = ("\x1b]0;window", "\x1b[2J", "\x1b]52", "\x9b")


def terminal() -> Console:
    # A terminal console without colours: rich itself then emits no escape sequences at all,
    # so any ESC/CSI/OSC in the output must have come from device data.
    return Console(file=io.StringIO(), width=200, force_terminal=True, color_system=None)


def record(name):
    return DeviceRecord.from_observation(make_obs("AA:BB:CC:DD:EE:01", name=name, rssi=-50))


@pytest.mark.parametrize("name", MARKUP_NAMES)
def test_markup_names_render_literally_in_live_view(name):
    console = terminal()
    console.print(live_view([record(name)], now=T0, elapsed=1, width=200))
    out = console.file.getvalue()
    assert name[:20] in out      # literal text (long names are truncated by the Name column)
    assert "\x1b]8;" not in out  # no injected hyperlink


@pytest.mark.parametrize("name", ESCAPE_NAMES)
def test_escape_sequences_never_reach_the_terminal(name):
    console = terminal()
    console.print(device_table([record(name)], now=T0, width=200))
    out = console.file.getvalue()
    assert not any(seq in out for seq in RAW_ESCAPES)


@pytest.mark.parametrize("name", MARKUP_NAMES + ESCAPE_NAMES)
def test_scan_command_survives_hostile_names(tmp_path, name):
    console = terminal()
    scan = fake_scan_fn([make_obs("AA:BB:CC:DD:EE:01", name=name, rssi=-50)])
    code = cli.main(["scan", "--db", str(tmp_path / "x.db"), "-t", "1", "--no-art"], console=console, scan_fn=scan)
    assert code == 0
    out = console_text(console)
    assert "1 devices found." in out
    assert not any(seq in out for seq in RAW_ESCAPES)
    assert "\x1b]8;" not in out


def test_live_command_survives_hostile_names(tmp_path):
    console = terminal()
    observations = [make_obs("AA:BB:CC:DD:EE:%02X" % i, name=n, rssi=-50)
                    for i, n in enumerate(MARKUP_NAMES + ESCAPE_NAMES)]
    code = cli.main(["live", "--db", str(tmp_path / "x.db"), "-t", "1"], console=console,
                    scan_fn=fake_scan_fn(observations))
    assert code == 0
    assert f"{len(observations)} devices found." in console_text(console)


def test_csv_export_strips_control_characters():
    out = io.StringIO()
    export.write_csv([record("\x1b[2Jevil\r\nname")], out)
    assert "\x1b" not in out.getvalue()
    row = next(csv.DictReader(io.StringIO(out.getvalue())))
    assert row["name"] == "?[2Jevil??name"


def test_json_export_keeps_raw_name_but_escaped():
    out = io.StringIO()
    session = {"id": 1, "started_at": T0, "ended_at": None, "adapter": None, "command": "scan", "version": "x"}
    export.write_json(session, [record("\x1b[2Jevil")], out)
    assert "\x1b" not in out.getvalue()                      # JSON escapes it as \u001b
    assert json.loads(out.getvalue())["devices"][0]["name"] == "\x1b[2Jevil"


def test_scanner_error_text_is_not_markup(tmp_path):
    from blueberrypi.scanner import ScannerError

    console = terminal()
    scan = fake_scan_fn([], error=ScannerError("org.bluez.Error [/] \x1b[2J"))
    code = cli.main(["scan", "--db", str(tmp_path / "x.db"), "-t", "1", "--no-art"], console=console, scan_fn=scan)
    assert code == 1
    out = console_text(console)
    assert "org.bluez.Error [/]" in out
    assert "\x1b[2J" not in out


def test_paths_with_brackets_are_not_markup(tmp_path):
    console = terminal()
    db = str(tmp_path / "[red]logs.db")
    assert cli.main(["sessions", "--db", db], console=console) == 1
    assert "[red]logs.db" in console_text(console)
