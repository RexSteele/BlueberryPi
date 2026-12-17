# BlueBerry Pi - Final Project for CS370

## Summary

BlueBerry Pi helps you find devices that are unexpectedly broadcasting a Bluetooth signal. It scans for nearby
Bluetooth devices, looks up each device's manufacturer from its MAC address, lists the services the device
advertises, and logs everything to a CSV file.

It is built for a Raspberry Pi (or any Linux machine with BlueZ) and uses classic Bluetooth discovery through
PyBluez. Bluetooth Low Energy devices are not detected.

## Requirements

- Linux with BlueZ and a Bluetooth adapter (tested on Raspberry Pi)
- Python 3.7+

## Installation

On Raspberry Pi OS / Debian:

```bash
sudo apt install bluetooth libbluetooth-dev python3-bluez python3-prettytable
git clone https://github.com/RexSteele/BlueberryPi.git
cd BlueberryPi
```

Or with pip (in a virtual environment):

```bash
sudo apt install bluetooth libbluetooth-dev
pip install -r requirements.txt
```

## Usage

```bash
python3 blueberrypi.py [-t SECONDS] [-o OUTPUT.csv] [-a] [-m MAC] [--no-art]
```

| Option | Description |
| --- | --- |
| `-t`, `--time` | How long to scan, in seconds (default 10). |
| `-o`, `--output` | CSV file to write to. New results are appended; a header row is added to a new file. Default `/tmp/Blueberry-DiscoveredDevices.csv`. |
| `-a`, `--async` | Keep scanning in short rounds until the time runs out or you press CTRL+C, recording each new device once. |
| `-m`, `--mac` | Only list the services of one device, e.g. `-m AA:BB:CC:DD:EE:FF`. No CSV is written. |
| `--no-art` | Skip the random ASCII art on startup. |

Service discovery may need root or membership of the `bluetooth` group:

```bash
sudo python3 blueberrypi.py -t 30
```

### Output

Each row of the CSV holds: MAC address, device name, manufacturer, service classes, service name, profiles,
description, provider, service ID, protocol, port and scan time. Devices whose services could not be read get a
row with only the first three fields and the scan time.

## Manufacturer data

`manufacturerOUI.csv` is the IEEE MA-L (OUI) registry. Some entries in the committed copy were damaged by a
spreadsheet program; the lookup repairs stripped leading zeros and skips entries it cannot recover. For the best
results, replace it with a fresh copy from <https://standards-oui.ieee.org/oui/oui.csv>.

## Authors
Rex Steele

Benny Roesler
