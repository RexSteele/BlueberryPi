"""Build BlueberryPi's identification tables from the official sources.

    blueberrypi update-tables                 # download everything, then convert
    blueberrypi update-tables --from-dir DIR  # convert files already downloaded to DIR

The Bluetooth SIG lists are not redistributed with BlueberryPi: each installation
downloads them once (run ``blueberrypi update-tables`` after installing) into
``default_tables_dir()``. Sources:
  * Bluetooth SIG assigned numbers, https://bitbucket.org/bluetooth-SIG/public
    (company identifiers, 16-bit UUIDs, appearance values, Class of Device)
  * IEEE MA-L (OUI) registry, https://standards-oui.ieee.org/oui/oui.csv
    (a copy also ships with the package, so OUI lookups work before this runs)

The downloads are treated as untrusted: only the fields BlueberryPi needs are kept,
values are type-checked, names are stripped of control characters and length-capped,
and the output is plain CSV/JSON that the package reads without evaluating anything.
No third-party packages are needed: the SIG files use a small subset of YAML, which
``parse_yaml_subset`` handles.
"""
from __future__ import annotations

import argparse
import csv
import datetime
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

SIG_TABLE_FILES = ("sig_company_ids.csv", "sig_uuid16.csv", "sig_appearance.csv", "sig_class_of_device.json")
OUI_TABLE_FILE = "oui.csv"


def default_tables_dir() -> str:
    """$BLUEBERRYPI_TABLES, else $XDG_DATA_HOME/blueberrypi/tables (~/.local/share by default)."""
    override = os.environ.get("BLUEBERRYPI_TABLES")
    if override:
        return override
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(data_home, "blueberrypi", "tables")


def sig_tables_installed(directory: Optional[str] = None) -> bool:
    directory = directory or default_tables_dir()
    return all(os.path.isfile(os.path.join(directory, name)) for name in SIG_TABLE_FILES)

SIG_BASE = "https://bitbucket.org/bluetooth-SIG/public/raw/main/assigned_numbers"
SOURCES = {
    "company_identifiers.yaml": f"{SIG_BASE}/company_identifiers/company_identifiers.yaml",
    "service_uuids.yaml": f"{SIG_BASE}/uuids/service_uuids.yaml",
    "member_uuids.yaml": f"{SIG_BASE}/uuids/member_uuids.yaml",
    "sdo_uuids.yaml": f"{SIG_BASE}/uuids/sdo_uuids.yaml",
    "service_class.yaml": f"{SIG_BASE}/uuids/service_class.yaml",
    "appearance_values.yaml": f"{SIG_BASE}/core/appearance_values.yaml",
    "class_of_device.yaml": f"{SIG_BASE}/core/class_of_device.yaml",
    "oui.csv": "https://standards-oui.ieee.org/oui/oui.csv",
}
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024
MAX_NAME_LENGTH = 160
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


# -- a small YAML subset reader ---------------------------------------------

class YamlSubsetError(ValueError):
    pass


def _scalar(text: str) -> Any:
    text = text.strip()
    if not text:
        return None
    if text[0] == '"':
        if len(text) < 2 or text[-1] != '"':
            raise YamlSubsetError(f"unterminated string: {text!r}")
        return json.loads(text)  # YAML double-quoted escapes used here are JSON-compatible
    if text[0] == "'":
        if len(text) < 2 or text[-1] != "'":
            raise YamlSubsetError(f"unterminated string: {text!r}")
        return text[1:-1].replace("''", "'")
    if re.fullmatch(r"0[xX][0-9A-Fa-f]+", text):
        return int(text, 16)
    if re.fullmatch(r"-?[0-9]+", text):
        return int(text)
    return text


def _split_key(content: str) -> Tuple[str, str]:
    match = re.match(r"([A-Za-z0-9_]+):(?:\s+(.*))?$", content)
    if not match:
        raise YamlSubsetError(f"expected 'key: value', got {content!r}")
    return match.group(1), match.group(2) or ""


def parse_yaml_subset(text: str) -> Any:
    """Parse block-style YAML made of mappings, '- ' lists and scalars (no flow style,
    anchors, multi-line strings or inline comments) - the shape of the SIG files."""
    lines: List[List[Any]] = []
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raise YamlSubsetError("tabs in indentation are not supported")
        lines.append([len(raw) - len(raw.lstrip(" ")), raw.strip()])
    pos = 0

    def block(indent: int) -> Any:
        if lines[pos][1].startswith("- ") or lines[pos][1] == "-":
            return sequence(indent)
        return mapping(indent)

    def mapping(indent: int) -> Dict[str, Any]:
        nonlocal pos
        result: Dict[str, Any] = {}
        while pos < len(lines) and lines[pos][0] == indent and not lines[pos][1].startswith("-"):
            key, rest = _split_key(lines[pos][1])
            pos += 1
            if rest:
                result[key] = _scalar(rest)
            elif pos < len(lines) and (lines[pos][0] > indent
                                       or (lines[pos][0] == indent and lines[pos][1].startswith("- "))):
                result[key] = block(lines[pos][0])
            else:
                result[key] = None
        if pos < len(lines) and lines[pos][0] > indent:
            raise YamlSubsetError(f"unexpected indentation at {lines[pos][1]!r}")
        return result

    def sequence(indent: int) -> List[Any]:
        nonlocal pos
        items: List[Any] = []
        while pos < len(lines) and lines[pos][0] == indent and lines[pos][1].startswith("- "):
            content = lines[pos][1][2:].lstrip()
            item_indent = indent + len(lines[pos][1]) - len(content)
            if re.match(r"[A-Za-z0-9_]+:(\s|$)", content):
                lines[pos] = [item_indent, content]  # "- key: v" starts a mapping item
                items.append(mapping(item_indent))
            else:
                items.append(_scalar(content))
                pos += 1
        return items

    if not lines:
        return None
    result = block(lines[0][0])
    if pos != len(lines):
        raise YamlSubsetError(f"could not parse from {lines[pos][1]!r}")
    return result


# -- conversion ---------------------------------------------------------------

def clean_name(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError(f"expected a name, got {value!r}")
    name = " ".join(_CONTROL.sub(" ", value).split())
    if not name:
        raise ValueError("empty name")
    return name[:MAX_NAME_LENGTH]


def _int_in(value: Any, low: int, high: int, what: str) -> int:
    if not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{what} out of range: {value!r}")
    return value


def convert_companies(doc: Any) -> List[Tuple[int, str]]:
    rows = {_int_in(e["value"], 0, 0xFFFF, "company id"): clean_name(e["name"]) for e in doc["company_identifiers"]}
    return sorted(rows.items())


def humanize_identifier(name: str) -> str:
    """'LANAccessUsingPPP' -> 'LAN Access Using PPP'; drops a 'ServiceClassID' suffix."""
    name = re.sub(r"ServiceClassID$", "", name).replace("_", " ")
    name = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name)
    name = " ".join(name.split())
    for split, joined in (("Ir MC", "IrMC"), ("Pn P", "PnP")):  # mixed-case acronyms
        name = name.replace(split, joined)
    return name


def convert_uuids(docs: Dict[str, Any]) -> List[Tuple[int, str, str]]:
    """16-bit UUIDs from the member, SDO, classic profile and GATT service lists:
    (uuid, name, source). Later sources win on (rare) overlaps."""
    rows: Dict[int, Tuple[str, str]] = {}
    for source in ("member", "sdo", "profile", "service"):
        for entry in docs[source]["uuids"]:
            name = clean_name(entry["name"])
            if source == "profile":
                name = clean_name(humanize_identifier(name))
            rows[_int_in(entry["uuid"], 0, 0xFFFF, "uuid")] = (name, source)
    return [(uuid, name, source) for uuid, (name, source) in sorted(rows.items())]


def convert_appearance(doc: Any) -> List[Tuple[int, Optional[int], str]]:
    rows = []
    for cat in doc["appearance_values"]:
        category = _int_in(cat["category"], 0, 0x3FF, "appearance category")
        rows.append((category, None, clean_name(cat["name"])))
        for sub in cat.get("subcategory") or []:
            rows.append((category, _int_in(sub["value"], 0, 0x3F, "appearance subcategory"), clean_name(sub["name"])))
    return rows


def convert_class_of_device(doc: Any) -> Dict[str, Any]:
    def values(entries: Any, high: int, what: str) -> Dict[str, str]:
        return {str(_int_in(e["value"], 0, high, what)): clean_name(e["name"]) for e in entries or []}

    majors = {}
    for entry in doc["cod_device_class"]:
        major = _int_in(entry["major"], 0, 31, "major class")
        info: Dict[str, Any] = {"name": clean_name(entry["name"])}
        if entry.get("subsplit") is not None:
            info["subsplit"] = _int_in(entry["subsplit"], 1, 5, "subsplit")
        if entry.get("minor"):
            info["minor"] = values(entry["minor"], 63, "minor class")
        if entry.get("minor_bits"):
            info["minor_bits"] = values(entry["minor_bits"], 23, "minor bit")
        if entry.get("subminor"):
            info["subminor"] = values(entry["subminor"], 63, "subminor class")
        majors[str(major)] = info
    services = {str(_int_in(e["bit"], 13, 23, "service bit")): clean_name(e["name"]) for e in doc["cod_services"]}
    return {"services": services, "major": majors}


def convert_oui(path: str) -> List[Tuple[str, str]]:
    rows: Dict[str, str] = {}
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        for row in csv.DictReader(f):
            if (row.get("Registry") or "MA-L").strip() != "MA-L":
                continue
            assignment = (row.get("Assignment") or "").strip().upper()
            if re.fullmatch(r"[0-9A-F]{6}", assignment):
                try:
                    rows[assignment] = clean_name(row.get("Organization Name"))
                except ValueError:
                    continue
    return sorted(rows.items())


# -- I/O ----------------------------------------------------------------------

Log = Callable[[str], None]


def download(directory: str, log: Log = print) -> None:
    os.makedirs(directory, exist_ok=True)
    for name, url in SOURCES.items():
        request = urllib.request.Request(url, headers={"User-Agent": "blueberrypi-update-tables"})
        with urllib.request.urlopen(request, timeout=120) as response:  # noqa: S310 - fixed https URLs
            data = response.read(MAX_DOWNLOAD_BYTES + 1)
        if len(data) > MAX_DOWNLOAD_BYTES:
            raise RuntimeError(f"{url} is larger than {MAX_DOWNLOAD_BYTES} bytes; refusing")
        with open(os.path.join(directory, name), "wb") as f:
            f.write(data)
        log(f"Downloaded {name} ({len(data):,} bytes)")


def _read_yaml(directory: str, name: str) -> Any:
    with open(os.path.join(directory, name), encoding="utf-8") as f:
        return parse_yaml_subset(f.read())


def _write_csv(path: str, header: List[str], rows: List[Tuple[Any, ...]]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def write_tables(source_dir: str, out_dir: str) -> Dict[str, int]:
    """Convert the downloaded lists in ``source_dir`` into tables in ``out_dir``.

    Everything is parsed and validated before anything is written, and each table
    replaces the old one in a single rename, so a failure leaves the old tables intact.
    """
    companies = convert_companies(_read_yaml(source_dir, "company_identifiers.yaml"))
    uuid_docs = {k: _read_yaml(source_dir, f"{k}_uuids.yaml") for k in ("service", "member", "sdo")}
    uuid_docs["profile"] = _read_yaml(source_dir, "service_class.yaml")
    uuids = convert_uuids(uuid_docs)
    appearance = convert_appearance(_read_yaml(source_dir, "appearance_values.yaml"))
    cod = convert_class_of_device(_read_yaml(source_dir, "class_of_device.yaml"))
    oui = convert_oui(os.path.join(source_dir, "oui.csv"))
    counts = {"companies": len(companies), "uuid16": len(uuids), "appearance": len(appearance),
              "cod_major": len(cod["major"]), "oui": len(oui)}

    os.makedirs(out_dir, exist_ok=True)
    staging = tempfile.mkdtemp(prefix=".update-", dir=out_dir)
    try:
        _write_csv(os.path.join(staging, "sig_company_ids.csv"), ["id", "name"],
                   [(f"0x{cid:04X}", name) for cid, name in companies])
        _write_csv(os.path.join(staging, "sig_uuid16.csv"), ["uuid", "name", "source"],
                   [(f"0x{u:04X}", name, source) for u, name, source in uuids])
        _write_csv(os.path.join(staging, "sig_appearance.csv"), ["category", "subcategory", "name"],
                   [(f"0x{c:03X}", "" if s is None else f"0x{s:02X}", name) for c, s, name in appearance])
        with open(os.path.join(staging, "sig_class_of_device.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(cod, f, indent=1, sort_keys=True)
            f.write("\n")
        _write_csv(os.path.join(staging, OUI_TABLE_FILE), ["Assignment", "Organization Name"], oui)
        _write_sources(staging, counts)
        for name in os.listdir(staging):
            os.replace(os.path.join(staging, name), os.path.join(out_dir, name))
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return counts


def _write_sources(out_dir: str, counts: Dict[str, int]) -> None:
    today = datetime.date.today().isoformat()
    text = f"""# Identification table sources

Generated by `blueberrypi update-tables` on {today}. Run it again to refresh.

| File | Source | Entries |
| --- | --- | --- |
| `sig_company_ids.csv` | Bluetooth SIG assigned numbers: company identifiers | {counts['companies']:,} |
| `sig_uuid16.csv` | Bluetooth SIG assigned numbers: 16-bit GATT service, classic profile (service class), member and SDO UUIDs | {counts['uuid16']:,} |
| `sig_appearance.csv` | Bluetooth SIG assigned numbers: appearance values | {counts['appearance']:,} |
| `sig_class_of_device.json` | Bluetooth SIG assigned numbers: Class of Device | {counts['cod_major']} major classes |
| `oui.csv` | IEEE Registration Authority MA-L (OUI) registry | {counts['oui']:,} |

- Bluetooth SIG: <{SIG_BASE.rsplit('/raw/', 1)[0]}>. The assigned numbers are published by
  Bluetooth SIG, Inc., which states they are its proprietary documents and are provided "as is";
  the Bluetooth word mark is owned by Bluetooth SIG, Inc. Only identifiers and names are kept here,
  for this installation's own use; they are not redistributed with BlueberryPi.
- IEEE: <https://standards-oui.ieee.org/oui/oui.csv> (public listing; only the assignment and
  organization name columns are kept).
"""
    with open(os.path.join(out_dir, "SOURCES.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def update(out_dir: Optional[str] = None, from_dir: Optional[str] = None, log: Log = print) -> Dict[str, int]:
    """Download the lists (unless ``from_dir`` is given) and rebuild the tables in ``out_dir``."""
    out_dir = out_dir or default_tables_dir()
    if from_dir is not None:
        return write_tables(from_dir, out_dir)
    with tempfile.TemporaryDirectory(prefix="blueberrypi-tables-") as downloads:
        download(downloads, log)
        return write_tables(downloads, out_dir)


def main(argv: Optional[List[str]] = None) -> int:
    """``python -m blueberrypi.tables``: the same as ``blueberrypi update-tables``."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from-dir", metavar="DIR", help="Convert files already downloaded to DIR")
    parser.add_argument("--dir", metavar="DIR", default=None,
                        help=f"Where to write the tables (default: {default_tables_dir()})")
    args = parser.parse_args(argv)
    counts = update(args.dir, args.from_dir)
    print(", ".join(f"{k}: {v:,}" for k, v in counts.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
