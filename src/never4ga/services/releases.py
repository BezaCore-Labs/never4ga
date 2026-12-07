"""Whether a newer release is out, asked at most once a day (`core/05` section 9).

A stored answer less than a day old is used as it is. An older one, or none,
means asking the feed; a failed request is no answer and keeps nothing, so the
next diagnosis asks again. Nothing here upgrades anything.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Final

from never4ga.domain.releases import CheckedRelease, NewerRelease, is_newer
from never4ga.errors import Never4gaError
from never4ga.ports.release_feed import ReleaseCheckStore, ReleaseFeed
from never4ga.services.authoring import Clock, utc_now

__all__ = ["CHECK_INTERVAL", "ReleaseCheck"]

CHECK_INTERVAL: Final = timedelta(days=1)


class ReleaseCheck:
    def __init__(
        self,
        feed: ReleaseFeed,
        store: ReleaseCheckStore,
        *,
        installed: str,
        now: Clock = utc_now,
    ) -> None:
        self._feed = feed
        self._store = store
        self._installed = installed
        self._now = now

    def newer(self) -> NewerRelease | None:
        """The newer release, or None when there is none or nobody can say."""
        checked = self._store.load()
        now = self._now()
        if checked is None or now - checked.checked_at >= CHECK_INTERVAL:
            try:
                checked = CheckedRelease(self._feed.latest(), now)
            except Never4gaError:
                return None
            self._store.save(checked)
        if is_newer(checked.latest, self._installed):
            return NewerRelease(self._installed, checked.latest)
        return None
