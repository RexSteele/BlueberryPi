import contextlib
import csv
import datetime
import os

from manufacturer import getMan

CSV_HEADER = ["MAC Address", "Device Name", "Manufacturer", "Service Classes", "Service Name", "Profiles",
              "Description", "Provider", "Service ID", "Protocol", "Port", "Scan Time"]


def _val(match, key):
    """Return a service field as text, using "None" for missing values."""
    value = match.get(key)
    return "None" if value is None else str(value)


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def printServices(services):
    """Formatted printing for services."""
    if not services:
        print("No results")
        return

    print(f"|{'Host':^20}|{'Name':^30}|{'Manufacturer':^30}|{'Description':^20}"
          f"|{'Provider':^20}|{'Protocol':^10}|{'Port':^6}|")
    for match in services:
        host = _val(match, "host")
        print(f"|{host:^20}|{_val(match, 'name'):^30}|{getMan(host):^30}|{_val(match, 'description'):^20}"
              f"|{_val(match, 'provider'):^20}|{_val(match, 'protocol'):^10}|{_val(match, 'port'):^6}|")


@contextlib.contextmanager
def openCSV(csvlocation):
    """Open csvlocation for appending, writing a header row if the file is new or empty.

    Yields (file, csv.writer).
    """
    needs_header = not os.path.exists(csvlocation) or os.path.getsize(csvlocation) == 0
    with open(csvlocation, 'a', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        if needs_header:
            writer.writerow(CSV_HEADER)
        yield f, writer


def writeCSV(host, name, manuf, services, writer):
    """Write one row per service found on a device."""
    scanTime = _now()
    for match in services:
        writer.writerow([host, name, manuf,
                         _val(match, "service-classes"), _val(match, "name"), _val(match, "profiles"),
                         _val(match, "description"), _val(match, "provider"), _val(match, "service-id"),
                         _val(match, "protocol"), _val(match, "port"), scanTime])


def writeNoServicesCSV(host, name, manuf, writer):
    """Write a basic row for a device whose services could not be scanned."""
    writer.writerow([host, name, manuf] + [None] * 8 + [_now()])
