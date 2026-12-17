import io
import random

import pytest
from rich.console import Console

from blueberrypi.art import BOLT_STYLE, OVERLAY_MARKER, AnimatedArt, play, random_art

SAMPLE = "\n".join([
    " o   ",
    "/|\\",
    OVERLAY_MARKER,
    "     /",
    "    /_",
    "",
])


def test_random_art_picks_a_txt_file(tmp_path):
    (tmp_path / "a.txt").write_text("ART A", encoding="utf-8")
    (tmp_path / "b.txt").write_text("ART B", encoding="utf-8")
    (tmp_path / "notes.md").write_text("not art", encoding="utf-8")
    seen = {random_art(str(tmp_path), random.Random(seed)) for seed in range(20)}
    assert seen == {"ART A", "ART B"}


def test_random_art_empty_or_missing_directory(tmp_path):
    assert random_art(str(tmp_path)) is None
    assert random_art(str(tmp_path / "missing")) is None


def test_bundled_random_art_is_packaged():
    assert random_art()


# -- AnimatedArt -----------------------------------------------------------

def test_parse_splits_base_and_overlay():
    art = AnimatedArt.parse(SAMPLE)
    assert art.base == (" o   ", "/|\\")
    assert art.overlay == ("     /", "    /_")
    assert art.height == 2
    assert art.width == 6


def test_parse_without_overlay():
    art = AnimatedArt.parse("abc\ndef")
    assert art.overlay == ()
    assert art.plain(True) == art.plain(False) == "abc\ndef"


def test_frames_toggle_the_signal():
    art = AnimatedArt.parse(SAMPLE)
    assert art.plain(signal_on=True) == " o   /\n/|\\ /_"
    assert art.plain(signal_on=False) == " o\n/|\\"


def test_frames_have_constant_size():
    art = AnimatedArt.parse(SAMPLE)
    on, off = art.frame(True), art.frame(False)
    assert [len(line) for line in on.plain.split("\n")] == [art.width] * art.height
    assert [len(line) for line in off.plain.split("\n")] == [art.width] * art.height


def test_signal_characters_are_styled():
    art = AnimatedArt.parse(SAMPLE)
    on = art.frame(True)
    styled = {(span.start, span.end) for span in on.spans if span.style == BOLT_STYLE}
    # second line starts after the first line (width 6) and its newline
    assert styled == {(5, 6), (7 + 4, 7 + 5), (7 + 5, 7 + 6)}
    assert not [s for s in art.frame(False).spans if s.style == BOLT_STYLE]


def test_overlay_taller_than_base():
    art = AnimatedArt.parse("x\n" + OVERLAY_MARKER + "\n  /\n  /")
    assert art.height == 2
    assert art.plain(True) == "x /\n  /"
    assert art.plain(False) == "x\n"


def test_load_missing_file(tmp_path):
    assert AnimatedArt.load(str(tmp_path / "missing.txt")) is None


def test_primary_blueberry_pie_art():
    art = AnimatedArt.load()
    assert art is not None
    on, off = art.plain(True), art.plain(False)
    assert "BLUEBERRY" in on and "\\_/" in on and "---|" in on  # chip label, notch, pins
    assert "#==#" in on and "@" in on and "o" in on               # lattice top and berries
    assert on.count("/_") - off.count("/_") == 3   # three lightning bolts that switch off
    assert off.count("/_") == 0
    assert art.width <= 80, "should fit a standard 80-column terminal"


def test_bolts_sit_beside_the_chip():
    art = AnimatedArt.load()
    chip_rows = [r for r, line in enumerate(art.base) if "---|" in line]
    chip_right = max(art.base[r].rindex("|---") + 4 for r in chip_rows)
    bolt_cells = [(r, c) for r in range(len(art.overlay)) for c in art._overlay_cells(r)]
    assert bolt_cells
    assert all(r in chip_rows for r, _ in bolt_cells), "bolts should be level with the chip"
    assert all(c >= chip_right for _, c in bolt_cells), "bolts should be to the right of the chip"
    # bolts only ever cover blank space, so switching them off never erases the drawing
    for r, c in bolt_cells:
        assert c >= len(art.base[r]) or art.base[r][c] == " "


# -- play ------------------------------------------------------------------

def make_console(terminal: bool, width: int = 100) -> Console:
    return Console(file=io.StringIO(), width=width, force_terminal=terminal, color_system=None)


def test_play_prints_once_when_not_a_terminal():
    console = make_console(terminal=False)
    sleeps = []
    play(console, AnimatedArt.parse(SAMPLE), sleep=sleeps.append)
    assert sleeps == []
    assert console.file.getvalue().rstrip("\n") == " o   /\n/|\\ /_"


def test_play_prints_once_when_terminal_too_narrow():
    console = make_console(terminal=True, width=4)
    sleeps = []
    play(console, AnimatedArt.parse(SAMPLE), sleep=sleeps.append)
    assert sleeps == []


def test_play_animates_in_a_terminal():
    console = make_console(terminal=True)
    sleeps = []
    play(console, AnimatedArt.parse(SAMPLE), flashes=3, interval=0.25, sleep=sleeps.append)
    assert sleeps == [0.25] * 6
    assert "/_" in console.file.getvalue()


def test_play_without_art_file(monkeypatch):
    monkeypatch.setattr(AnimatedArt, "load", classmethod(lambda cls, path=None: None))
    console = make_console(terminal=False)
    play(console)
    assert console.file.getvalue() == ""


@pytest.mark.parametrize("flashes", [0, -1])
def test_play_with_no_flashes_prints_once(flashes):
    console = make_console(terminal=True)
    sleeps = []
    play(console, AnimatedArt.parse(SAMPLE), flashes=flashes, sleep=sleeps.append)
    assert sleeps == []
