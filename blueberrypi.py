#! /usr/bin/env python3
"""BlueberryPi - scan for nearby Bluetooth devices and log what they expose."""
import argparse
import os
import random
import re
import sys

import scanBlueberry as scanB
import printBlueberry as printB

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ASCII_ART_DIR = os.path.join(BASE_DIR, 'ascii_art')
DEFAULT_OUTPUT = '/tmp/Blueberry-DiscoveredDevices.csv'

_MAC_RE = re.compile(r'^[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}$')


def isMACAddress(value):
    """True if value looks like a MAC address of style 'XX:XX:XX:XX:XX:XX'."""
    return bool(_MAC_RE.match(value))


def mac_address(value):
    """argparse type that validates a MAC address."""
    if not isMACAddress(value):
        raise argparse.ArgumentTypeError(f'"{value}" is not a MAC address (expected XX:XX:XX:XX:XX:XX)')
    return value.upper()


def ascii_art():
    """Print a random piece of ASCII art, if any is available."""
    try:
        files = [f for f in os.listdir(ASCII_ART_DIR) if f.endswith('.txt')]
    except OSError:
        return
    if not files:
        return
    with open(os.path.join(ASCII_ART_DIR, random.choice(files)), 'r', encoding='utf-8', errors='replace') as art:
        print(art.read())


def main():
    parser = argparse.ArgumentParser(description='Scan for nearby Bluetooth devices, gather information on the device '
                                                 'services and manufacturer, log to output file')
    parser.add_argument('-m', '--mac', metavar='<MAC address>', type=mac_address,
                        help='MAC address of specific device to scan services of. If provided, will not initiate primary scan')
    parser.add_argument('-t', '--time', metavar='<time to scan>', type=int, default=10,
                        help='Set length of time to scan, default is 10 seconds.')
    parser.add_argument('-o', '--output', metavar='<output csv>', default=DEFAULT_OUTPUT,
                        help='Name of CSV file to output data. Will create if it does not exist, '
                             f'otherwise will add to the existing given file. Default is {DEFAULT_OUTPUT}')
    # "async" is a reserved word in Python 3.7+, so store the flag under a different name.
    parser.add_argument('-a', '--async', dest='async_scan', action='store_true',
                        help='Repeatedly scan until the time runs out or CTRL+C is pressed')
    parser.add_argument('--no-art', action='store_true', help='Do not print ASCII art on startup')

    args = parser.parse_args()
    if args.time <= 0:
        parser.error('--time must be a positive number of seconds')

    if not args.no_art:
        ascii_art()

    if args.mac:
        services = scanB.scanOneService(args.mac)
        if services:
            printB.printServices(services)
        return 0

    if args.async_scan:
        scanB.asyncScan(args.time, args.output)
    else:
        scanB.continuousScan(args.time, args.output)
    return 0


if __name__ == '__main__':
    sys.exit(main())
