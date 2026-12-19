"""FramaFlux visual identity for the terminal.

Black is the stage. Gold is the light.
"""

from __future__ import annotations

import builtins
import os
import sys

# ── Palette ────────────────────────────────────────────────────────────────
# Truecolor ANSI. Kept in one place so every command speaks the same language.
RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"

GOLD = "\033[38;2;212;175;55m"        # #D4AF37 — primary gold
GOLD_BRIGHT = "\033[38;2;245;215;110m"  # #F5D76E — light gold
GOLD_DEEP = "\033[38;2;140;107;31m"     # #8C6B1F — shadow gold
CREAM = "\033[38;2;245;241;232m"        # #F5F1E8 — warm white
MUTED = "\033[38;2;154;154;154m"        # #9A9A9A — secondary text
ERROR = "\033[38;2;229;72;77m"          # #E5484D — errors
WARN = "\033[38;2;224;164;88m"          # #E0A458 — warnings

_color: bool | None = None


def set_color(enabled: bool | None) -> None:
    """Force color on/off, or pass None to auto-detect."""
    global _color
    _color = enabled


def color_enabled() -> bool:
    """Respect NO_COLOR / FORCE_COLOR and fall back to TTY detection."""
    if _color is not None:
        return _color
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    try:
        return sys.stdout.isatty()
    except Exception:  # noqa: BLE001 - stdout may be replaced by non-file objects
        return False


def style(text: str, *codes: str) -> str:
    """Wrap text in ANSI codes when color is enabled."""
    if not color_enabled() or not codes:
        return text
    return "".join(codes) + text + RESET


def gold(text: str) -> str:
    return style(text, GOLD)


def bright(text: str) -> str:
    return style(text, GOLD_BRIGHT, BOLD)


def deep(text: str) -> str:
    return style(text, GOLD_DEEP)


def cream(text: str) -> str:
    return style(text, CREAM)


def muted(text: str) -> str:
    return style(text, MUTED)


def error(text: str) -> str:
    return style(text, ERROR)


def warn(text: str) -> str:
    return style(text, WARN)


_TRANSLITERATION = str.maketrans(
    {
        "ă": "a",
        "Ă": "A",
        "â": "a",
        "Â": "A",
        "î": "i",
        "Î": "I",
        "ș": "s",
        "Ș": "S",
        "ț": "t",
        "Ț": "T",
        "─": "-",
        "│": "|",
        "└": "+",
        "→": "->",
        "·": "-",
        "…": "...",
        "„": '"',
        "”": '"',
        "’": "'",
        "–": "-",
        "—": "-",
        "✓": "+",
        "✗": "x",
        "○": "-",
    }
)


def safe(text: str) -> str:
    """Make text printable on consoles that are not UTF-8 aware."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        text.encode(encoding)
        return text
    except (UnicodeEncodeError, LookupError):
        return text.translate(_TRANSLITERATION).encode(encoding, errors="replace").decode(encoding)


# The CLI configures stdout as UTF-8 and `safe()` transliterates these when a
# console cannot encode them, so the pretty glyphs are always the source.
OK = "✓"
FAIL = "✗"
OPTIONAL = "○"
ARROW = "→"
BULLET = "·"

WORDMARK = "F R A M A F L U X"
TAGLINE = "Edit video at the speed of thought!"


def banner() -> str:
    """The compact FramaFlux header used by CLI commands."""
    rule = deep("  " + "-" * 46)
    return "\n".join(
        [
            "",
            "  " + bright(WORDMARK),
            "  " + muted(TAGLINE),
            rule,
        ]
    )


def section(title: str) -> str:
    return "\n" + "  " + bright(title) + "\n" + "  " + deep("-" * 46)


def emit(*values: object, **kwargs: object) -> None:
    """Print safely on consoles that are not UTF-8 aware (Windows cp1252, cp437)."""
    builtins.print(*(safe(str(value)) for value in values), **kwargs)
