"""The latest release, from PyPI's JSON API (`core/05` section 9).

A GET with no body, no query and no identifier beyond what any HTTP client
sends, and a timeout of a few seconds, so an offline machine is not held up.
"""

from __future__ import annotations

from typing import Any, Final

import httpx

from never4ga.errors import Never4gaError

__all__ = ["DEFAULT_TIMEOUT", "PyPIReleaseFeed", "ReleaseFeedError"]

DEFAULT_TIMEOUT: Final = 3.0
_URL: Final = "https://pypi.org/pypi/{package}/json"


class ReleaseFeedError(Never4gaError):
    """The latest release could not be learned."""


class PyPIReleaseFeed:
    """A ReleaseFeed that asks PyPI."""

    def __init__(
        self,
        package: str = "never4ga",
        *,
        timeout: float = DEFAULT_TIMEOUT,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._url = _URL.format(package=package)
        self._timeout = timeout
        self._transport = transport

    def latest(self) -> str:
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                response = client.get(self._url)
                response.raise_for_status()
                document: Any = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise ReleaseFeedError(f"cannot read {self._url}: {error}") from error
        version = document.get("info", {}).get("version") if isinstance(document, dict) else None
        if not isinstance(version, str) or not version:
            raise ReleaseFeedError(f"{self._url} names no version")
        return version
