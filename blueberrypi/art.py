"""ASCII art shown when a scan starts.

The primary art is a blueberry pie with a computer chip sticking out of it, and three
lightning bolts beside the chip that flash on and off like a transmit signal. It lives in
``data/blueberry_pi.txt``:
the drawing, a ``@@ transmit @@`` line, then an overlay of the same layout in which every
non-space character is part of a bolt. The older random art is still in ``data/ascii_art``.
"""
from __future__ import annotations

import os
import random
import time
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

from rich.console import Console
from rich.live import Live
from rich.text import Text

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
ART_DIR = os.path.join(DATA_DIR, "ascii_art")
PRIMARY_ART = os.path.join(DATA_DIR, "blueberry_pi.txt")
OVERLAY_MARKER = "@@ transmit @@"
BOLT_STYLE = "bold bright_yellow"


def random_art(directory: str = ART_DIR, rng: Optional[random.Random] = None) -> Optional[str]:
    """Return the text of a random .txt file in ``directory``, or None if there is none."""
    try:
        files = sorted(f for f in os.listdir(directory) if f.endswith(".txt"))
    except OSError:
        return None
    if not files:
        return None
    choice = (rng or random).choice(files)
    with open(os.path.join(directory, choice), encoding="utf-8", errors="replace") as f:
        return f.read()


@dataclass(frozen=True)
class AnimatedArt:
    """A drawing plus an overlay that can be shown (signal on) or hidden (signal off)."""

    base: Tuple[str, ...]
    overlay: Tuple[str, ...] = ()

    @classmethod
    def parse(cls, text: str) -> "AnimatedArt":
        lines = text.splitlines()
        if OVERLAY_MARKER in lines:
            split = lines.index(OVERLAY_MARKER)
            base, overlay = lines[:split], lines[split + 1:]
        else:
            base, overlay = lines, []
        while overlay and not overlay[-1].strip():
            overlay.pop()
        return cls(tuple(base), tuple(overlay))

    @classmethod
    def load(cls, path: str = PRIMARY_ART) -> Optional["AnimatedArt"]:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                return cls.parse(f.read())
        except OSError:
            return None

    @property
    def height(self) -> int:
        return max(len(self.base), len(self.overlay))

    @property
    def width(self) -> int:
        return max((len(line) for line in self.base + self.overlay), default=0)

    def _overlay_cells(self, row: int) -> List[int]:
        if row >= len(self.overlay):
            return []
        return [col for col, ch in enumerate(self.overlay[row]) if ch != " "]

    def frame(self, signal_on: bool) -> Text:
        """One frame as rich Text, bolts styled when ``signal_on``; every frame has the same size."""
        width = self.width
        text = Text()
        for row in range(self.height):
            chars = list((self.base[row] if row < len(self.base) else "").ljust(width))
            cells = self._overlay_cells(row)
            if signal_on:
                for col in cells:
                    chars[col] = self.overlay[row][col]
            line = Text("".join(chars).rstrip().ljust(width))
            if signal_on:
                for col in cells:
                    line.stylize(BOLT_STYLE, col, col + 1)
            text.append_text(line)
            if row < self.height - 1:
                text.append("\n")
        return text

    def plain(self, signal_on: bool = True) -> str:
        return "\n".join(line.rstrip() for line in self.frame(signal_on).plain.split("\n"))


def play(
    console: Console,
    art: Optional[AnimatedArt] = None,
    flashes: int = 3,
    interval: float = 0.3,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Show the art, flashing the transmit signal ``flashes`` times, ending with it on.

    When output is not an interactive terminal (piped, logged, too narrow) the art is
    printed once with the signal on, without animation.
    """
    art = art or AnimatedArt.load()
    if art is None:
        return
    if not console.is_terminal or console.width < art.width or flashes <= 0:
        console.print(art.frame(True), highlight=False)
        return

    with Live(art.frame(True), console=console, auto_refresh=False, transient=False) as live:
        for _ in range(flashes):
            sleep(interval)
            live.update(art.frame(False), refresh=True)
            sleep(interval)
            live.update(art.frame(True), refresh=True)
