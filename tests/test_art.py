import random

from blueberrypi.art import random_art


def test_random_art_picks_a_txt_file(tmp_path):
    (tmp_path / "a.txt").write_text("ART A", encoding="utf-8")
    (tmp_path / "b.txt").write_text("ART B", encoding="utf-8")
    (tmp_path / "notes.md").write_text("not art", encoding="utf-8")
    seen = {random_art(str(tmp_path), random.Random(seed)) for seed in range(20)}
    assert seen == {"ART A", "ART B"}


def test_random_art_empty_or_missing_directory(tmp_path):
    assert random_art(str(tmp_path)) is None
    assert random_art(str(tmp_path / "missing")) is None


def test_bundled_art_is_packaged():
    assert random_art()
