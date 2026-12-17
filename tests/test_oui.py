import pytest

from blueberrypi.oui import OuiTable, default_table, normalize_prefix

CSV = """Registry,Assignment,Organization Name,Organization Address
MA-L,00D0EF,IGT,Reno NV US
MA-L,2272,American Micro-Fuel Device Corp.,Ferndale WA US
MA-L,1E+05,Damaged Scientific Notation,Nowhere
MA-L,5885000000000,Damaged Expanded Number,Nowhere
MA-L,ABCDEF,,No organisation name
MA-L,a4c138,Lower Case Corp,Somewhere
"""


@pytest.fixture
def table(tmp_path):
    path = tmp_path / "oui.csv"
    path.write_text(CSV, encoding="utf-8")
    return OuiTable.load(str(path))


def test_loads_valid_and_repairs_stripped_zeros(table):
    assert len(table) == 3
    assert table.lookup("00:D0:EF:12:34:56") == "IGT"
    assert table.lookup("00:22:72:00:00:01") == "American Micro-Fuel Device Corp."
    assert table.lookup("A4:C1:38:00:00:00") == "Lower Case Corp"


def test_skips_damaged_and_unnamed_rows(table):
    assert table.lookup("01:E0:50:00:00:00") is None
    assert table.lookup("AB:CD:EF:00:00:00") is None


@pytest.mark.parametrize("address", ["00-d0-ef-12-34-56", "00d0ef123456", "00:d0:ef:12:34:56"])
def test_lookup_accepts_any_separator_or_case(table, address):
    assert table.lookup(address) == "IGT"


@pytest.mark.parametrize("address", ["", "00:D0", None])
def test_lookup_short_or_empty_address(table, address):
    assert table.lookup(address) is None


def test_missing_file_gives_empty_table(tmp_path):
    table = OuiTable.load(str(tmp_path / "missing.csv"))
    assert len(table) == 0
    assert table.lookup("00:D0:EF:12:34:56") is None


def test_normalize_prefix():
    assert normalize_prefix("aa-bb-cc-dd-ee-ff") == "AABBCC"
    assert normalize_prefix(None) == ""


def test_bundled_table_loads_and_is_cached():
    table = default_table()
    assert len(table) > 20000
    assert table.lookup("00:D0:EF:00:00:00") == "IGT"
    assert default_table() is table
