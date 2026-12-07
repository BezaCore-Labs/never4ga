"""ReleaseCheckFile -- the last answer to the update check, as one JSON file.

In the platform state directory, outside the vault (`core/05` section 9). It is
a cache: a damaged or missing file is no answer, and the next diagnosis asks
again.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Final

from never4ga.domain.releases import CheckedRelease

__all__ = ["ReleaseCheckFile"]

_ENCODING: Final = "utf-8"


class ReleaseCheckFile:
    """A ReleaseCheckStore backed by one JSON file."""

    def __init__(self, path: Path) -> None:
        self._path = path

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> CheckedRelease | None:
        try:
            document: Any = json.loads(self._path.read_text(encoding=_ENCODING))
            return CheckedRelease(
                latest=str(document["latest"]),
                checked_at=datetime.fromisoformat(document["checked_at"]),
            )
        except OSError, ValueError, KeyError, TypeError:
            return None

    def save(self, checked: CheckedRelease) -> None:
        payload = {"latest": checked.latest, "checked_at": checked.checked_at.isoformat()}
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload) + "\n", encoding=_ENCODING)
        temporary.replace(self._path)
