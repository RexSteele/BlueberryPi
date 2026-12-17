import json

import pytest

from blueberrypi import cli
from blueberrypi.scanner import ScannerError
from blueberrypi.store import SessionStore
from conftest import T0, console_text, fake_scan_fn, make_obs

OBSERVATIONS = [
    make_obs("00:D0:EF:00:00:01", ts=T0, name="Slot Machine", rssi=-50, icon="computer", address_type="public"),
    make_obs("00:D0:EF:00:00:01", ts=T0 + 2, rssi=-55),
    make_obs("5A:00:00:00:00:02", ts=T0 + 1, rssi=-80, address_type="random", manufacturer_data={0x004C: b"\x01"}),
]


@pytest.fixture
def db(tmp_path):
    return str(tmp_path / "log.db")


def run_cli(argv, console, observations=OBSERVATIONS, error=None):
    scan = fake_scan_fn(observations, error)
    code = cli.main(argv, console=console, scan_fn=scan)
    return code, scan


def test_command_is_required(console):
    with pytest.raises(SystemExit):
        cli.main([], console=console)


@pytest.mark.parametrize("argv", [["scan", "-t", "0"], ["scan", "-t", "abc"], ["live", "--stale", "-1"],
                                  ["live", "--sort", "colour"], ["export", "--format", "xml"]])
def test_invalid_arguments(argv, console):
    with pytest.raises(SystemExit):
        cli.main(argv, console=console)


def test_scan_logs_session(console, db):
    code, scan = run_cli(["scan", "--db", db, "-t", "5", "--no-art", "--adapter", "hci1"], console)
    assert code == 0
    assert scan.calls == [{"duration": 5.0, "adapter": "hci1"}]

    out = console_text(console)
    assert "FOUND: 00:D0:EF:00:00:01 - Slot Machine - Computer - IGT" in out
    assert "FOUND: 5A:00:00:00:00:02 - (no name) - Company 0x004C" in out
    assert "2 devices found." in out
    assert "Logged as session 1" in out

    with SessionStore(db) as store:
        [session] = store.list_sessions()
        assert session["command"] == "scan"
        assert session["adapter"] == "hci1"
        assert session["ended_at"] is not None
        devices = {d.address: d for d in store.load_devices(1)}
        assert devices["00:D0:EF:00:00:01"].seen_count == 2
        assert len(store.load_sightings(1)) == 3


@pytest.mark.parametrize("command", ["scan", "live"])
def test_pie_art_plays_by_default(console, db, monkeypatch, command):
    played = []
    monkeypatch.setattr(cli.art, "play", lambda c: played.append(c))
    run_cli([command, "--db", db, "-t", "1"], console)
    assert played == [console]


@pytest.mark.parametrize("command", ["scan", "live"])
def test_random_art_option(console, db, monkeypatch, command):
    monkeypatch.setattr(cli.art, "random_art", lambda: "<<ART>>")
    monkeypatch.setattr(cli.art, "play", lambda c: pytest.fail("the pie should not play"))
    run_cli([command, "--db", db, "-t", "1", "--art", "random"], console)
    assert "<<ART>>" in console_text(console)


@pytest.mark.parametrize("flag", [["--art", "none"], ["--no-art"]])
def test_art_can_be_turned_off(console, db, monkeypatch, flag):
    monkeypatch.setattr(cli.art, "play", lambda c: pytest.fail("art should not play"))
    monkeypatch.setattr(cli.art, "random_art", lambda: pytest.fail("art should not print"))
    code, _ = run_cli(["scan", "--db", db, "-t", "1"] + flag, console)
    assert code == 0


def test_real_pie_art_in_scan_output(console, db):
    run_cli(["scan", "--db", db, "-t", "1"], console)
    out = console_text(console)
    assert "BLUEBERRY" in out and "#==#" in out  # chip label and lattice, printed without animation
    assert "/_" in out                            # with the signal on


def test_old_trex_choice_is_gone(console, db):
    with pytest.raises(SystemExit):
        run_cli(["scan", "--db", db, "-t", "1", "--art", "trex"], console)


def test_scan_no_log_writes_nothing(console, db):
    import os

    code, _ = run_cli(["scan", "--db", db, "-t", "1", "--no-art", "--no-log"], console)
    assert code == 0
    assert not os.path.exists(db)
    assert "Logged as session" not in console_text(console)


def test_scan_reports_scanner_error(console, db):
    code, _ = run_cli(["scan", "--db", db, "-t", "1", "--no-art"], console, observations=[],
                      error=ScannerError("could not start Bluetooth scan: no adapter"))
    assert code == 1
    out = console_text(console)
    assert "no adapter" in out
    assert "0 devices found." in out
    with SessionStore(db) as store:
        assert store.list_sessions()[0]["ended_at"] is not None


def test_live_runs_and_logs(console, db):
    code, scan = run_cli(["live", "--db", db, "-t", "2", "--sort", "name", "--no-art"], console)
    assert code == 0
    assert scan.calls == [{"duration": 2.0, "adapter": None}]
    assert "2 devices found." in console_text(console)
    with SessionStore(db) as store:
        assert store.list_sessions()[0]["command"] == "live"


def test_sessions_without_log(console, db):
    assert cli.main(["sessions", "--db", db], console=console) == 1
    assert "no log found" in console_text(console)


def test_sessions_lists_logged_sessions(console, db):
    run_cli(["scan", "--db", db, "-t", "1", "--no-art"], console)
    console.file.truncate(0)
    console.file.seek(0)

    assert cli.main(["sessions", "--db", db], console=console) == 0
    out = console_text(console)
    assert "scan" in out
    assert "default" in out


def test_sessions_empty_log(console, db):
    SessionStore(db).close()
    assert cli.main(["sessions", "--db", db], console=console) == 0
    assert "No sessions logged yet." in console_text(console)


def test_export_csv_to_stdout(console, db, capsys):
    run_cli(["scan", "--db", db, "-t", "1", "--no-art"], console)
    assert cli.main(["export", "--db", db], console=console) == 0

    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[0].startswith("address,name,manufacturer")
    assert len(lines) == 3
    assert any("IGT" in line for line in lines)


def test_export_json_file_with_sightings(console, db, tmp_path):
    run_cli(["scan", "--db", db, "-t", "1", "--no-art"], console)
    target = tmp_path / "out.json"
    code = cli.main(["export", "--db", db, "--session", "1", "--format", "json", "--sightings",
                     "-o", str(target)], console=console)
    assert code == 0
    doc = json.loads(target.read_text(encoding="utf-8"))
    assert doc["session"]["id"] == 1
    by_address = {d["address"]: d for d in doc["devices"]}
    assert len(by_address["00:D0:EF:00:00:01"]["sightings"]) == 2
    assert "Exported 2 devices from session 1" in console_text(console)


def test_export_sightings_ignored_for_csv(console, db, capsys):
    run_cli(["scan", "--db", db, "-t", "1", "--no-art"], console)
    assert cli.main(["export", "--db", db, "--sightings"], console=console) == 0
    assert "only applies to JSON" in console_text(console)


def test_export_unknown_session(console, db):
    run_cli(["scan", "--db", db, "-t", "1", "--no-art"], console)
    assert cli.main(["export", "--db", db, "--session", "42"], console=console) == 1
    assert "no session '42'" in console_text(console)


def test_export_without_log(console, db):
    assert cli.main(["export", "--db", db], console=console) == 1
