"""What counts as a thought on the Inbox scratchpad.

One rule, read by the inbox service that lists and drains the scratchpad and by
the signal that shows it at startup. Two copies of it would let a session be
told the scratchpad is empty while `scratch list` shows a line on it.

A thought is a line that is a bullet -- `- `, `* ` or `+ ` -- at the margin or
after leading spaces or tabs. Markdown renders each of those as a bullet, so the
person who typed it sees one; skipping it would hide a thought nobody is shown.
A thought is always written back with `- `.

An indented bullet under another is listed as a thought of its own rather than
folded into the one above: a line listed that need not have been costs a
moment, and a line hidden costs the thought.
"""

from __future__ import annotations

from typing import Final

__all__ = ["BULLET", "is_bullet", "is_thought", "thoughts"]

#: How a thought is written back.
BULLET: Final = "- "

#: Every list marker Markdown renders as a bullet.
_MARKERS: Final = ("- ", "* ", "+ ")


def is_bullet(line: str) -> bool:
    """Whether a line is a bullet, empty or not, at any indentation."""
    return line.lstrip().startswith(_MARKERS)


def is_thought(line: str) -> bool:
    """Whether a scratchpad line is a thought rather than prose around them."""
    return is_bullet(line) and bool(_text(line))


def thoughts(text: str) -> tuple[str, ...]:
    """Every thought on the scratchpad, in order, without its bullet."""
    return tuple(_text(line) for line in text.splitlines() if is_thought(line))


def _text(line: str) -> str:
    return line.lstrip()[len(BULLET) :].strip()
