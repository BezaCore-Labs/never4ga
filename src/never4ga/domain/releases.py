"""What a diagnosis knows about the latest release (`core/05` section 9).

Values only. Asking for the latest release is an adapter's work, deciding when
to ask is a service's, and comparing two versions is here because it is a fact
about versions and nothing else.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Final

__all__ = ["UPDATE_AVAILABLE", "CheckedRelease", "NewerRelease", "is_newer"]

#: The finding a newer release raises. It concerns the machine, not the vault,
#: so it has no path and startup lists it in every workspace (`core/07` Stage F).
UPDATE_AVAILABLE: Final = "update_available"

#: A final release: dot-separated numbers and nothing else. A pre-release, a
#: local build (`0+unknown`) or anything unreadable is never newer.
_RELEASE: Final = re.compile(r"\d+(\.\d+)*")


@dataclass(frozen=True, slots=True)
class CheckedRelease:
    """The latest release, and when somebody last asked."""

    latest: str
    checked_at: datetime


@dataclass(frozen=True, slots=True)
class NewerRelease:
    """A release newer than the one installed."""

    installed: str
    latest: str


def is_newer(latest: str, installed: str) -> bool:
    """Whether ``latest`` is a later final release than ``installed``."""
    if not (_RELEASE.fullmatch(latest) and _RELEASE.fullmatch(installed)):
        return False
    return _numbers(latest) > _numbers(installed)


def _numbers(version: str) -> tuple[int, ...]:
    parts = [int(part) for part in version.split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)
