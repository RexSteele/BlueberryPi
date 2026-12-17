Small hand-written stand-ins for the Bluetooth SIG lists and the IEEE OUI registry, in the
same formats, holding only the handful of entries the tests use. `conftest.py` builds the
test tables from them with `blueberrypi.tables.write_tables`, so tests never need the real
lists or a network connection.
