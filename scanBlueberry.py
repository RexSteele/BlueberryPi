import math
import time

import bluetooth  # pip install pybluez
import prettytable

import printBlueberry as printB
from manufacturer import getMan


def scanAll(timeoutseconds=10):
    """Discover nearby devices. Returns a list of (address, name) tuples."""
    return bluetooth.discover_devices(duration=timeoutseconds, lookup_names=True)


def scanAllServices():
    """Scan all reachable Bluetooth devices for all available services and print them."""
    results = bluetooth.find_service(name=None, uuid=None, address=None)
    if not results:
        print("No devices found")
        return
    printB.printServices(results)


def scanOneService(addr):
    """Return the services of a single device, or None if none could be found."""
    results = bluetooth.find_service(name=None, uuid=None, address=addr)
    if not results:
        print(f'Unable to find "{addr}" for scan of services')
        return None
    return results


def scanUUIDService(uuidVal, addr=None):
    """Scan services matching a UUID, optionally limited to one device address."""
    service_matches = bluetooth.find_service(uuid=uuidVal, address=addr)
    if not service_matches:
        print(f'No services matching {uuidVal} found.')
    else:
        printB.printServices(service_matches)


def scanNameService(nameVal, addr=None):
    """Scan services matching a service name, optionally limited to one device address."""
    service_matches = bluetooth.find_service(name=nameVal, address=addr)
    if not service_matches:
        print(f'No services matching {nameVal} found.')
    else:
        printB.printServices(service_matches)


def _recordDevice(host, name, writer, table):
    """Look up a device's manufacturer and services, print it and write it to the CSV."""
    manuf = getMan(host)
    print(f'FOUND: {host} - {name} - {manuf}')
    table.add_row([host, name, manuf])

    services = scanOneService(host)
    if services:
        printB.writeCSV(host, name, manuf, services, writer)
    else:
        print(f"Service scan of {host} was unsuccessful, only writing basic data.")
        printB.writeNoServicesCSV(host, name, manuf, writer)


def _finish(count, csvlocation, table):
    print('Finishing Scan')
    print(f"{count} devices found")
    print('Raw CSV is located: ', csvlocation)
    print(table)


def continuousScan(timeoutseconds=10, csvlocation="/tmp/Blueberry-DiscoveredDevices.csv"):
    """Run a single discovery pass, then scan the services of every device found."""
    table = prettytable.PrettyTable(["MAC Address", "Device Name", "Manufacturer"])
    print(f'Scan will automatically end in {timeoutseconds} seconds')

    results = scanAll(timeoutseconds)
    with printB.openCSV(csvlocation) as (_, writer):
        for host, name in results:
            _recordDevice(host, name, writer, table)

    _finish(len(results), csvlocation, table)


def asyncScan(timeoutseconds=10, csvlocation="/tmp/Blueberry-DiscoveredDevices.csv", roundseconds=5):
    """Repeatedly run short discovery passes until time runs out or CTRL+C is pressed.

    Each newly seen device is recorded once.
    """
    table = prettytable.PrettyTable(["MAC Address", "Device Name", "Manufacturer"])
    seen = set()
    deadline = time.monotonic() + timeoutseconds

    print(f'Scan will automatically end in {timeoutseconds} seconds')
    print("Press CTRL+C (Keyboard Interrupt) to end scan early\n")

    with printB.openCSV(csvlocation) as (_, writer):
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    print('Time is up!')
                    break
                duration = max(1, math.ceil(min(roundseconds, remaining)))
                for host, name in scanAll(duration):
                    if host in seen:
                        continue
                    seen.add(host)
                    _recordDevice(host, name, writer, table)
        except KeyboardInterrupt:
            print('\nUser Interrupt Detected')

    _finish(len(seen), csvlocation, table)
