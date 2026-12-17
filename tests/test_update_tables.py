"""`update-tables`: the YAML-subset reader, converters and table writing (offline, on fixtures)."""
import csv
import json
import os

import pytest

from blueberrypi import assigned, cli, oui, tables as ut
from conftest import SIG_SOURCES, console_text

HEADER = "# This document is proprietary to Bluetooth SIG.\n#\n\n"


def test_parse_nested_lists_and_scalars():
    doc = ut.parse_yaml_subset(HEADER + """\
appearance_values:
 - category: 0x003
   name: Watch
   subcategory:
    - value: 0x01
      name: 'Sports Watch'
    - value: 0x02
      name: "Smart \\"watch\\"\\n"
 - category: 0x001
   name: Phone
other:
  - 1
  - text
""")
    assert doc == {
        "appearance_values": [
            {"category": 3, "name": "Watch", "subcategory": [
                {"value": 1, "name": "Sports Watch"},
                {"value": 2, "name": 'Smart "watch"\n'},
            ]},
            {"category": 1, "name": "Phone"},
        ],
        "other": [1, "text"],
    }


def test_parse_company_file_shape():
    doc = ut.parse_yaml_subset("company_identifiers:\n\n  - value: 0x004C\n    name: 'Apple, Inc.'\n\n"
                               "  - value: 0x0001\n    name: 'It''s quoted'\n")
    assert doc == {"company_identifiers": [{"value": 0x4C, "name": "Apple, Inc."},
                                           {"value": 1, "name": "It's quoted"}]}


@pytest.mark.parametrize("bad", [
    "key: 'unterminated\n",
    "key: \"unterminated\n",
    "no colon here\n",
    "a: 1\n    b: 2\n",          # unexpected indentation
    "a:\n\t- 1\n",               # tabs
])
def test_parse_rejects_unsupported_yaml(bad):
    with pytest.raises(ut.YamlSubsetError):
        ut.parse_yaml_subset(bad)


def test_clean_name():
    assert ut.clean_name("  Apple,\tInc.\n") == "Apple, Inc."
    assert ut.clean_name("x\x1b[31mred") == "x [31mred"
    assert len(ut.clean_name("A" * 1000)) == ut.MAX_NAME_LENGTH
    with pytest.raises(ValueError):
        ut.clean_name("   ")
    with pytest.raises(ValueError):
        ut.clean_name(42)


@pytest.mark.parametrize("raw,expected", [
    ("SerialPort", "Serial Port"),
    ("LANAccessUsingPPP", "LAN Access Using PPP"),
    ("IrMCSync", "IrMC Sync"),
    ("PnPInformation", "PnP Information"),
    ("3DDisplay", "3D Display"),
    ("ESDP_UPNP_L2CAP", "ESDP UPNP L2CAP"),
    ("ServiceDiscoveryServerServiceClassID", "Service Discovery Server"),
])
def test_humanize_identifier(raw, expected):
    assert ut.humanize_identifier(raw) == expected


def test_converters_validate_ranges():
    with pytest.raises(ValueError):
        ut.convert_companies({"company_identifiers": [{"value": 0x10000, "name": "Too big"}]})
    with pytest.raises(ValueError):
        ut.convert_uuids({"member": {"uuids": [{"uuid": "0x180F", "name": "string id"}]},
                          "sdo": {"uuids": []}, "profile": {"uuids": []}, "service": {"uuids": []}})


def test_uuid_sources_and_precedence():
    docs = {
        "member": {"uuids": [{"uuid": 0xFE2C, "name": "Google LLC"}, {"uuid": 0x1800, "name": "Overlap"}]},
        "sdo": {"uuids": [{"uuid": 0xFFF6, "name": "Matter Profile ID"}]},
        "profile": {"uuids": [{"uuid": 0x110B, "name": "AudioSink"}]},
        "service": {"uuids": [{"uuid": 0x1800, "name": "GAP"}]},
    }
    assert ut.convert_uuids(docs) == [(0x110B, "Audio Sink", "profile"), (0x1800, "GAP", "service"),
                                      (0xFE2C, "Google LLC", "member"), (0xFFF6, "Matter Profile ID", "sdo")]


def write_fixture_sources(directory):
    files = {
        "company_identifiers.yaml": "company_identifiers:\n  - value: 0x004C\n    name: 'Apple, Inc.'\n",
        "service_uuids.yaml": HEADER + "uuids:\n - uuid: 0x180F\n   name: Battery\n   id: org.bluetooth.service.battery_service\n",
        "member_uuids.yaml": HEADER + "uuids:\n - uuid: 0xFE2C\n   name: Google LLC\n",
        "sdo_uuids.yaml": HEADER + "uuids:\n - uuid: 0xFFF6\n   name: Matter Profile ID\n",
        "service_class.yaml": HEADER + "uuids:\n - uuid: 0x110B\n   name: AudioSink\n   id: org.bluetooth.service_class.audio_sink\n",
        "appearance_values.yaml": HEADER + "appearance_values:\n - category: 0x003\n   name: Watch\n   subcategory:\n"
                                           "    - value: 0x02\n      name: Smartwatch\n",
        "class_of_device.yaml": HEADER + "cod_services:\n - bit: 22\n   name: Telephony\ncod_device_class:\n"
                                         " - major: 2\n   name: Phone\n   minor:\n    - value: 3\n      name: Smartphone\n",
        "oui.csv": "Registry,Assignment,Organization Name,Organization Address\n"
                   "MA-L,F0D1A9,\"Apple, Inc.\",Cupertino\nMA-L,BADROW,Nope,x\nMA-M,AABBCC,Not MA-L,x\n",
    }
    for name, text in files.items():
        (directory / name).write_text(text, encoding="utf-8")


def test_write_tables_end_to_end(tmp_path):
    src, out = tmp_path / "src", tmp_path / "out"
    src.mkdir()
    out.mkdir()
    write_fixture_sources(src)
    counts = ut.write_tables(str(src), str(out))
    assert counts == {"companies": 1, "uuid16": 4, "appearance": 2, "cod_major": 1, "oui": 1}

    def rows(name):
        with open(out / name, newline="", encoding="utf-8") as f:
            return list(csv.reader(f))

    assert rows("sig_company_ids.csv") == [["id", "name"], ["0x004C", "Apple, Inc."]]
    assert ["0x110B", "Audio Sink", "profile"] in rows("sig_uuid16.csv")
    assert rows("sig_appearance.csv") == [["category", "subcategory", "name"], ["0x003", "", "Watch"],
                                          ["0x003", "0x02", "Smartwatch"]]
    assert rows("oui.csv") == [["Assignment", "Organization Name"], ["F0D1A9", "Apple, Inc."]]
    cod = json.loads((out / "sig_class_of_device.json").read_text(encoding="utf-8"))
    assert cod == {"major": {"2": {"minor": {"3": "Smartphone"}, "name": "Phone"}}, "services": {"22": "Telephony"}}
    assert "Bluetooth SIG" in (out / "SOURCES.md").read_text(encoding="utf-8")

    # the package reads what the tool writes
    from blueberrypi.assigned import AssignedNumbers
    from blueberrypi.oui import OuiTable
    sig = AssignedNumbers.load(str(out))
    assert sig.company(0x004C) == "Apple, Inc."
    assert sig.uuid_name("110b") == "Audio Sink"
    assert sig.appearance(0x00C2) == "Smartwatch"
    assert sig.class_of_device(0x40020C).services == ("Telephony",)
    assert OuiTable.load(str(out / "oui.csv")).lookup("F0:D1:A9:00:00:01") == "Apple, Inc."
    assert not [n for n in os.listdir(out) if n.startswith(".update-")]   # staging dir cleaned up


def test_main_from_dir(tmp_path, capsys):
    out = tmp_path / "out"
    assert ut.main(["--from-dir", SIG_SOURCES, "--dir", str(out)]) == 0
    assert "companies: 4" in capsys.readouterr().out
    assert ut.sig_tables_installed(str(out))


def test_default_tables_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("BLUEBERRYPI_TABLES", str(tmp_path / "custom"))
    assert ut.default_tables_dir() == str(tmp_path / "custom")
    monkeypatch.delenv("BLUEBERRYPI_TABLES")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert ut.default_tables_dir() == os.path.join(str(tmp_path), "blueberrypi", "tables")


def test_failed_update_keeps_the_old_tables(tmp_path):
    out = tmp_path / "out"
    ut.write_tables(SIG_SOURCES, str(out))
    before = (out / "sig_company_ids.csv").read_text(encoding="utf-8")
    bad = tmp_path / "bad"
    bad.mkdir()
    write_fixture_sources(bad)
    (bad / "class_of_device.yaml").write_text("cod_services:\n - bit: 99\n   name: Out of range\n"
                                              "cod_device_class:\n - major: 2\n   name: Phone\n", encoding="utf-8")
    with pytest.raises(ValueError):
        ut.write_tables(str(bad), str(out))
    assert (out / "sig_company_ids.csv").read_text(encoding="utf-8") == before
    assert not [n for n in os.listdir(out) if n.startswith(".update-")]


def test_update_downloads_to_a_temporary_dir(tmp_path, monkeypatch):
    seen = {}

    def fake_download(directory, log):
        seen["dir"] = directory
        for name in os.listdir(SIG_SOURCES):
            if name in ut.SOURCES:
                with open(os.path.join(SIG_SOURCES, name), "rb") as src, open(os.path.join(directory, name), "wb") as dst:
                    dst.write(src.read())

    monkeypatch.setattr(ut, "download", fake_download)
    counts = ut.update(str(tmp_path / "out"))
    assert counts["companies"] == 4
    assert not os.path.exists(seen["dir"])   # downloads are not kept


# -- the CLI command ------------------------------------------------------------------------

def test_cli_update_tables_from_dir(tmp_path, console):
    out = tmp_path / "tables"
    assert cli.main(["update-tables", "--from-dir", SIG_SOURCES, "--dir", str(out)], console=console) == 0
    text = console_text(console)
    assert "4 companies" in text and "11 UUIDs" in text
    assert "Downloading" not in text
    assert ut.sig_tables_installed(str(out))


def test_cli_update_tables_reloads_lookups(tmp_path, console, monkeypatch):
    out = tmp_path / "tables"
    monkeypatch.setenv("BLUEBERRYPI_TABLES", str(out))
    assert assigned.default().company(0x004C) is None   # nothing installed there yet
    assert cli.main(["update-tables", "--from-dir", SIG_SOURCES], console=console) == 0
    assert assigned.default().company(0x004C) == "Apple, Inc."
    assert oui.default_csv_path() == str(out / "oui.csv")   # the fresh OUI table is preferred
    assert oui.default_table().lookup("F0:D1:A9:00:00:01") == "Apple, Inc."


def test_cli_update_tables_bad_source(tmp_path, console):
    bad = tmp_path / "bad"
    bad.mkdir()
    write_fixture_sources(bad)
    (bad / "company_identifiers.yaml").write_text("company_identifiers:\n  - value: 'not a number'\n    name: X\n",
                                                  encoding="utf-8")
    assert cli.main(["update-tables", "--from-dir", str(bad), "--dir", str(tmp_path / "out")], console=console) == 1
    assert "wasn't in the expected format" in console_text(console)


def test_cli_update_tables_missing_source(tmp_path, console):
    assert cli.main(["update-tables", "--from-dir", str(tmp_path / "nope"), "--dir", str(tmp_path / "out")],
                    console=console) == 1
    assert "Nothing was changed" in " ".join(console_text(console).split())


def test_cli_update_tables_network_error(tmp_path, console, monkeypatch):
    def offline(directory, log):
        raise OSError("network is unreachable")

    monkeypatch.setattr(ut, "download", offline)
    assert cli.main(["update-tables", "--dir", str(tmp_path / "out")], console=console) == 1
    assert "network is unreachable" in console_text(console)


def test_scan_hints_when_tables_are_missing(tmp_path, console, monkeypatch):
    from conftest import fake_scan_fn
    monkeypatch.setenv("BLUEBERRYPI_TABLES", str(tmp_path / "empty"))
    assert cli.main(["scan", "-t", "1", "--no-log", "--art", "none"], console=console, scan_fn=fake_scan_fn([])) == 0
    assert "blueberrypi update-tables" in console_text(console)


def test_scan_no_hint_when_tables_are_installed(console):
    from conftest import fake_scan_fn
    assert cli.main(["scan", "-t", "1", "--no-log", "--art", "none"], console=console, scan_fn=fake_scan_fn([])) == 0
    assert "update-tables" not in console_text(console)
