"""Random ASCII art shown when a scan starts (a tradition from the original project)."""
from __future__ import annotations

import os
import random
from typing import Optional

ART_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "ascii_art")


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
