"""Make untrusted text safe to show in a terminal.

Device names (and other advertisement fields) are chosen by whoever owns the device, so
anyone in radio range controls them. Before display they must not be able to:

* inject rich console markup (``[/]`` crashes rendering; ``[link=...]`` adds links), and
* send terminal control sequences (ESC/CSI/OSC: clear the screen, retitle the window,
  write the clipboard via OSC 52, ...), or reorder text with Unicode bidi controls.

Use :func:`safe_text` for anything printed through rich. Raw values are still stored in
the log and in JSON exports (where ``json`` escapes control characters itself).
"""
from __future__ import annotations

import re
from typing import Any, Optional

from rich.text import Text

REPLACEMENT = "?"

# C0 controls (incl. ESC, CR, LF, TAB), DEL, C1 controls (incl. single-byte CSI 0x9B and
# OSC 0x9D), and Unicode bidirectional formatting characters (Trojan Source style spoofing).
_UNSAFE = re.compile("[\x00-\x1f\x7f-\x9f؜‎‏‪-‮⁦-⁩]")


def clean(value: Any) -> Optional[str]:
    """Return ``value`` as a string with every control / bidi character replaced by '?'."""
    if value is None:
        return None
    return _UNSAFE.sub(REPLACEMENT, str(value))


def safe_text(value: Any, style: Optional[str] = None) -> Text:
    """A rich Text that displays ``value`` literally: never parsed as markup, no controls."""
    return Text(clean(value) or "", style=style or "")
