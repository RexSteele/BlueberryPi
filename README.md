# BlueBerry Pi

[![Tests](https://github.com/RexSteele/BlueberryPi/actions/workflows/tests.yml/badge.svg)](https://github.com/RexSteele/BlueberryPi/actions/workflows/tests.yml)

BlueBerry Pi discovers, watches and documents the Bluetooth devices around you. It began as the final project
for CS370.

- **Live view.** A terminal dashboard of every device in range, updated as signals come in.
- **Logging.** Every session is stored in a SQLite log. You can export it to CSV or JSON for review later.
- **Device details.** Address, name, manufacturer, device type, classic vs. Low Energy, signal strength
  (current, average, min and max), transmit power, advertised services, and raw manufacturer and service data.

Both **classic Bluetooth** (headsets, car kits, PCs) and **Bluetooth Low Energy** (phones, watches, earbuds,
trackers, smart-home devices) are detected. Scanning is passive: BlueBerry Pi only listens and never connects
to a device.

## Requirements

- Python 3.10 or newer
- **Linux with BlueZ** (e.g. a Raspberry Pi running Raspberry Pi OS Bookworm) to see classic and LE devices
  together, plus details such as device type and address type.
- It also runs on Windows and macOS through [bleak](https://github.com/hbldh/bleak), but only BLE devices are
  seen there, with fewer details.

## Installation

On Raspberry Pi OS / Debian:

```bash
sudo apt install bluetooth bluez python3-venv
git clone https://github.com/RexSteele/BlueberryPi.git
cd BlueberryPi
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
blueberrypi update-tables
```

This installs the `blueberrypi` command into the virtual environment. `python -m blueberrypi` works too.
`update-tables` downloads the lists used to name companies, device types and services (see
[Identification tables](#identification-tables)). It needs an internet connection once; scanning never does.

## Usage

```bash
blueberrypi live                     # live view until CTRL+C, logged
blueberrypi live -t 300 --sort last  # live view for 5 minutes, most recently heard first
blueberrypi scan -t 60               # scan for a minute, print each new device and a summary
blueberrypi sessions                 # list logged sessions
blueberrypi sessions --delete 3 4    # permanently delete sessions 3 and 4
blueberrypi sessions --older-than 30 # permanently delete sessions started over 30 days ago
blueberrypi export                   # last session as CSV on standard output
blueberrypi export -s 3 -f json --sightings -o session3.json
blueberrypi update-tables            # download or refresh the identification tables
```

### Options for `live` and `scan`

| Option | Description |
| --- | --- |
| `-t`, `--time SECONDS` | How long to scan. `live` runs until CTRL+C by default; `scan` defaults to 30 seconds. |
| `-a`, `--adapter NAME` | Bluetooth adapter to use, e.g. `hci1` for a USB dongle (Linux). |
| `--no-log` | Don't record the session. |
| `--db PATH` | Log file to use (see [The log](#the-log)). |
| `--sighting-interval SECONDS` | Log at most one signal-strength sample per device per interval (default 1). |
| `--max-devices N` | Devices kept in memory (default 5000). Beyond this, the least recently heard are written to the log and reloaded if heard again, which keeps memory flat during floods of spoofed addresses. |
| `--stale SECONDS` | `live` only: dim devices not heard from for this long (default 30). |
| `--sort rssi\|first\|last\|name\|address` | `live` only: row order (default strongest signal first). |
| `--art pie\|random\|none` | Startup art: a blueberry pie with a computer chip sticking out of it and transmit bolts flashing beside the chip (default), a random classic from `data/ascii_art`, or nothing. `--no-art` is the same as `--art none`. |

### The live view

| Column | Meaning |
| --- | --- |
| Address | Bluetooth address. Many BLE devices use *random* addresses that change over time. |
| Name | Advertised device name, if any. |
| Type | Decoded from the classic Class of Device (`Smartphone`, `Headset`), else the BLE Appearance (`Smartwatch`, `Earbud`), else BlueZ's icon. Windows and macOS usually report neither, so this is mostly empty there. |
| Manufacturer | From the address's IEEE OUI, or from the advertised Bluetooth company ID (`Apple, Inc.`) or the company a member service UUID is registered to (`Google LLC` for Fast Pair) when the address is random. Unlisted IDs show as `Company 0x1234`. On Windows and macOS the address type isn't reported, so an OUI match on an address that may be random is shown as `(unconfirmed)`. |
| Link | `classic`, `le`, `dual`, or `unknown`. |
| RSSI / Avg | Latest and average signal strength in dBm. Closer to 0 means closer to the device. |
| Seen | Number of advertisements or updates received. |
| First / Last | How long ago the device was first and last heard. |

In terminals narrower than 110 columns, the Link, Avg and First columns are hidden.

## The log

Sessions are stored in SQLite at `~/.local/share/blueberrypi/blueberrypi.db`. Override this with `--db` or the
`BLUEBERRYPI_DB` environment variable. Each session records:

- `sessions`: start and end time, adapter, command and version
- `devices`: one row per device per session, with everything learned about it
- `sightings`: timestamped signal-strength samples for plotting a device's movement over time

The log uses SQLite's WAL mode, which is faster and gentler on SD cards, so you'll see `-wal` and `-shm` files next
to it while it's in use. If writing fails (disk full, file locked by another program), the scan keeps going, data is
kept in memory and retried, and a warning is shown.

Timestamps come from the system clock. A Raspberry Pi has no battery-backed clock, so BlueberryPi warns if the
clock is obviously wrong at startup, or if it jumps during a session (for example when network time syncs after
boot).

`export` writes one CSV row per device, or a JSON document. Add `--sightings` to include the signal-strength
history in JSON. Besides the raw values, exports include decoded fields: `class_of_device` (`Phone / Smartphone`),
`device_services` (the Class of Device service bits, e.g. `Telephony`, `Audio`), `appearance_name`, `services`
(names of advertised 16-bit services and profiles, e.g. `Battery`, `Audio Sink`) and `companies` (names of the
company IDs in the manufacturer data).

## Identification tables

Names come from the Bluetooth SIG assigned numbers (company IDs, 16-bit service, profile and member UUIDs,
appearance values, Class of Device) and the IEEE OUI registry. The SIG lists are published by Bluetooth SIG, Inc.
as its proprietary documents, so BlueberryPi doesn't redistribute them: `blueberrypi update-tables` downloads them
to your machine, keeps only identifiers and names, and writes the tables to `~/.local/share/blueberrypi/tables`
(override with `--dir` or `$BLUEBERRYPI_TABLES`), with a `SOURCES.md` recording sources, date and counts.

- Run it again any time to refresh. If a download or a list's format is wrong, the existing tables are left as
  they were.
- `--from-dir DIR` builds from lists you've already downloaded, for machines without internet access. It expects
  the file names listed in `blueberrypi/tables.py`.
- Until it has run, scans still work: company IDs show as `Company 0x004C`, device types come only from BlueZ's
  icon, and a warning says how to fix it.
- A copy of the public IEEE OUI list ships with the package, so address-based manufacturer lookups work
  out of the box; `update-tables` replaces it with a fresh one.

## Privacy and responsible use

BlueberryPi only listens to what nearby devices broadcast publicly; it doesn't connect to them. Still, a log of
addresses, names and signal strengths over time can show when specific people (their phones, watches, earbuds)
were nearby, and device names often contain people's names ("Alex's AirPods").

- Log only what you need: use `--no-log` for a quick look, and delete old sessions with
  `blueberrypi sessions --older-than DAYS` or `--delete ID`. Deleting also compacts the file, so removed
  addresses don't linger in it.
- Keep the log private. It is a plain SQLite file; anyone who can read it can read every session.
- Be careful sharing exports, and check local law before logging in places you don't control. Recording
  identifiers of other people's devices may count as personal data (for example under the GDPR).

## Development

```bash
pip install -e ".[test]"
pytest --cov=blueberrypi
```

The unit tests use fake scanners, so they need no Bluetooth hardware and run on any OS. GitHub Actions runs
them on every push and pull request.

Code layout (`blueberrypi/`):

| Module | Purpose |
| --- | --- |
| `scanner.py` | bleak/BlueZ discovery, turning advertisements into `Observation`s |
| `models.py` | `Observation` and `DeviceRecord` (merging many observations of one device) |
| `session.py` | A running session: in-memory records, throttled logging, periodic flushes |
| `store.py` | SQLite schema, reading and writing |
| `identify.py` | Manufacturer, device type and service names for a device |
| `assigned.py`, `oui.py` | Bluetooth SIG and IEEE OUI lookups; Class of Device and Appearance decoding |
| `tables.py` | `update-tables`: downloads and validates the official lists and builds the lookup tables |
| `live.py` | Rich tables for the live view and summaries |
| `export.py` | CSV / JSON export |
| `cli.py` | The `blueberrypi` command |

## Roadmap

1. ~~Classic + BLE scanner, SQLite logging, live terminal view~~
2. ~~Identification tables: Bluetooth SIG company IDs, service UUIDs, appearance and Class of Device decoding, and
   a fresh IEEE OUI list~~
3. Opt-in `--probe`: connect to devices to read model/firmware and classic SDP services
4. Web view of the live session

## Authors

Rex Steele

Benny Roesler
