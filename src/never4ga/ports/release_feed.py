"""Where the latest release is asked for, and where the answer is kept.

`core/05` section 9. The feed is the one request Never4gA makes that the user
did not configure, so it is a port: tests never reach the network, and the
service decides when to ask without knowing how.
"""

from __future__ import annotations

from typing import Protocol

from never4ga.domain.releases import CheckedRelease

__all__ = ["ReleaseCheckStore", "ReleaseFeed"]


class ReleaseFeed(Protocol):
    def latest(self) -> str:
        """The latest release's version.

        Raises :class:`~never4ga.errors.Never4gaError` when it cannot say:
        offline, an error status, an unreadable answer.
        """
        ...


class ReleaseCheckStore(Protocol):
    def load(self) -> CheckedRelease | None:
        """The last answer, or None when there is none or it cannot be read."""
        ...

    def save(self, checked: CheckedRelease) -> None: ...
