import io

import pytest
from rich.console import Console

from blueberrypi.sanitize import clean, safe_text


@pytest.mark.parametrize("raw, expected", [
    ("Pixel 8", "Pixel 8"),
    ("Café ☕ 日本", "Café ☕ 日本"),            # ordinary Unicode is kept
    ("\x1b[2J\x1b[Hgotcha", "?[2J?[Hgotcha"),     # CSI: clear screen
    ("\x1b]0;title\x07x", "?]0;title?x"),         # OSC: window title
    ("\x1b]52;c;ZXZpbA==\x07", "?]52;c;ZXZpbA==?"),  # OSC 52: clipboard write
    ("\x9b2J", "?2J"),                            # single-byte C1 CSI
    ("a\rb\nc\td\x00e\x7f", "a?b?c?d?e?"),
    ("abc‮dcba", "abc?dcba"),                # right-to-left override
    ("⁦x⁩‏", "?x??"),              # bidi isolates and marks
])
def test_clean(raw, expected):
    assert clean(raw) == expected


def test_clean_none_and_non_strings():
    assert clean(None) is None
    assert clean(42) == "42"


@pytest.mark.parametrize("name", ["[/]", "[/oops]", "[bold red]PWNED[/]", "[link=https://evil.example]x[/link]"])
def test_safe_text_is_never_markup(name):
    console = Console(file=io.StringIO(), width=80, force_terminal=True, color_system="truecolor")
    console.print(safe_text(name))
    out = console.file.getvalue()
    assert name in out
    assert "\x1b]8;" not in out  # no hyperlink escape emitted


def test_safe_text_style():
    assert safe_text("x", style="bold").style == "bold"
    assert safe_text(None).plain == ""
