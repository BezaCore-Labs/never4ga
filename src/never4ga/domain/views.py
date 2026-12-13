"""A workspace page's generated views, and reading a page without them.

The dashboard regenerates a block of Obsidian views between two markers on
every workspace page. It draws tables in Obsidian and says nothing to an agent,
so a Context Pack leaves it out of what it carries and counts (core/07
section 10). The markers are defined here so the writer and the reader of the
block cannot disagree about where it is.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

__all__ = ["BEGIN", "END", "SkippedLines", "without_views"]

BEGIN: Final = "<!-- never4ga:views -->"
END: Final = "<!-- /never4ga:views -->"


@dataclass(frozen=True, slots=True)
class SkippedLines:
    """The file lines a reader skips, counted from 1 and inclusive."""

    first: int
    last: int


def without_views(body: str, body_offset: int = 0) -> tuple[str, SkippedLines | None]:
    """``body`` with the views block replaced by one line, and the lines it spans.

    ``body_offset`` is how many lines of the file precede the body, so the
    lines named are the file's: a reader opening it counts from its first line.
    A block that opens and never closes is not a block, and the body comes back
    unchanged.
    """
    start = body.find(BEGIN)
    if start == -1:
        return body, None
    end = body.find(END, start)
    if end == -1:
        return body, None
    end += len(END)
    skipped = SkippedLines(
        first=body_offset + body.count("\n", 0, start) + 1,
        last=body_offset + body.count("\n", 0, end) + 1,
    )
    stand_in = (
        f"[generated Obsidian views left out: lines {skipped.first} to {skipped.last} of the file]"
    )
    return body[:start] + stand_in + body[end:], skipped
