"""Tiny terminal helpers (no dependencies)."""
from __future__ import annotations

import os
import sys

_CODES = {"bold": "1", "dim": "2", "red": "31", "green": "32", "yellow": "33", "cyan": "36"}
_ON = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def c(style: str, text: str) -> str:
    return f"\033[{_CODES[style]}m{text}\033[0m" if _ON else text


def step(msg: str) -> None:
    print(c("cyan", "==> ") + c("bold", msg), flush=True)


def ok(msg: str) -> None:
    print(c("green", "  ✓ ") + msg, flush=True)


def fail(msg: str) -> None:
    print(c("red", "  ✗ ") + msg, file=sys.stderr, flush=True)


def table(headers: list[str], rows: list[list]) -> None:
    """Rows may contain (text, color) tuples."""
    def plain(cell):
        return cell[0] if isinstance(cell, tuple) else str(cell)

    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = min(max(widths[i], len(plain(cell))), 60)

    def fmt(cell, w):
        text = plain(cell)
        if len(text) > w:
            text = text[: w - 1] + "…"
        padded = text.ljust(w)
        return c(cell[1], padded) if isinstance(cell, tuple) else padded

    print("  " + "  ".join(c("bold", h.ljust(w)) for h, w in zip(headers, widths)))
    print("  " + "  ".join("─" * w for w in widths))
    for row in rows:
        print("  " + "  ".join(fmt(cell, w) for cell, w in zip(row, widths)))
