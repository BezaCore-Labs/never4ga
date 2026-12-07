"""Diagnosis says when a newer release is out (`core/05` section 9).

At most once a day a diagnosis asks for the latest release and keeps the answer
outside the vault. A newer one is the `update_available` warning; a failed
request is no finding and is asked again next time. Never4gA never upgrades
itself, and these tests never reach the network.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from never4ga.adapters.filesystem import (
    FileSystemMarkdownStore,
    FileSystemVaultFileStore,
    ReleaseCheckFile,
)
from never4ga.adapters.pypi import PyPIReleaseFeed, ReleaseFeedError
from never4ga.composition import newer_release
from never4ga.config import LocalConfig
from never4ga.domain.releases import CheckedRelease, NewerRelease, is_newer
from never4ga.services import VaultInitializer
from never4ga.services.doctor import Doctor
from never4ga.services.releases import ReleaseCheck

NOON = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)


class Feed:
    """A release feed that answers from a list and counts the questions."""

    def __init__(self, *answers: str | Exception) -> None:
        self._answers = list(answers)
        self.asked = 0

    def latest(self) -> str:
        self.asked += 1
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class Clock:
    def __init__(self) -> None:
        self.now = NOON

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store(tmp_path: Path) -> ReleaseCheckFile:
    return ReleaseCheckFile(tmp_path / "state" / "release-check.json")


def check(
    feed: Feed, store: ReleaseCheckFile, clock: Clock, installed: str = "0.2.0"
) -> ReleaseCheck:
    return ReleaseCheck(feed, store, installed=installed, now=clock)


class TestComparingVersions:
    @pytest.mark.parametrize(
        ("latest", "installed", "newer"),
        [
            ("0.2.1", "0.2.0", True),
            ("0.10.0", "0.9.9", True),
            ("1.0", "0.9.9", True),
            ("0.2.0", "0.2.0", False),
            ("0.2.0", "0.2.1", False),
            ("0.2.1", "0+unknown", False),
            ("not a version", "0.2.0", False),
            ("0.3.0rc1", "0.2.0", False),
        ],
    )
    def test_only_a_later_release_is_newer(self, latest: str, installed: str, newer: bool) -> None:
        assert is_newer(latest, installed) is newer


class TestAskingAtMostOnceADay:
    def test_a_newer_release_is_reported(self, store: ReleaseCheckFile, clock: Clock) -> None:
        assert check(Feed("0.2.1"), store, clock).newer() == NewerRelease("0.2.0", "0.2.1")

    def test_the_same_release_is_not(self, store: ReleaseCheckFile, clock: Clock) -> None:
        assert check(Feed("0.2.0"), store, clock).newer() is None

    def test_an_answer_less_than_a_day_old_is_reused(
        self, store: ReleaseCheckFile, clock: Clock
    ) -> None:
        feed = Feed("0.2.1")
        check(feed, store, clock).newer()
        clock.now = NOON + timedelta(hours=23)
        assert check(feed, store, clock).newer() == NewerRelease("0.2.0", "0.2.1")
        assert feed.asked == 1

    def test_a_day_old_answer_is_asked_again(self, store: ReleaseCheckFile, clock: Clock) -> None:
        feed = Feed("0.2.1", "0.2.2")
        check(feed, store, clock).newer()
        clock.now = NOON + timedelta(days=1)
        assert check(feed, store, clock).newer() == NewerRelease("0.2.0", "0.2.2")
        assert feed.asked == 2

    def test_upgrading_clears_it_without_asking(
        self, store: ReleaseCheckFile, clock: Clock
    ) -> None:
        feed = Feed("0.2.1")
        check(feed, store, clock).newer()
        assert check(feed, store, clock, installed="0.2.1").newer() is None
        assert feed.asked == 1


class TestAFailedRequest:
    def test_it_is_no_finding_and_nothing_is_kept(
        self, store: ReleaseCheckFile, clock: Clock
    ) -> None:
        assert check(Feed(ReleaseFeedError("offline")), store, clock).newer() is None
        assert store.load() is None

    def test_it_is_asked_again_next_time(self, store: ReleaseCheckFile, clock: Clock) -> None:
        feed = Feed(ReleaseFeedError("offline"), "0.2.1")
        check(feed, store, clock).newer()
        assert check(feed, store, clock).newer() == NewerRelease("0.2.0", "0.2.1")


class TestTheStoredAnswer:
    def test_it_round_trips(self, store: ReleaseCheckFile) -> None:
        store.save(CheckedRelease("0.2.1", NOON))
        assert store.load() == CheckedRelease("0.2.1", NOON)

    def test_a_damaged_file_is_no_answer(self, store: ReleaseCheckFile) -> None:
        store.path.parent.mkdir(parents=True)
        store.path.write_text("{not json", encoding="utf-8")
        assert store.load() is None


def pypi(handler: Callable[[httpx.Request], httpx.Response]) -> PyPIReleaseFeed:
    return PyPIReleaseFeed(transport=httpx.MockTransport(handler))


class TestThePyPIFeed:
    def test_it_reads_the_latest_version(self) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json={"info": {"version": "0.2.1"}})

        assert pypi(handler).latest() == "0.2.1"
        assert str(seen[0].url) == "https://pypi.org/pypi/never4ga/json"
        assert seen[0].content == b""

    def test_an_error_status_is_a_feed_error(self) -> None:
        with pytest.raises(ReleaseFeedError):
            pypi(lambda _: httpx.Response(503)).latest()

    def test_an_unreadable_answer_is_a_feed_error(self) -> None:
        with pytest.raises(ReleaseFeedError):
            pypi(lambda _: httpx.Response(200, text="<html>")).latest()

    def test_no_connection_is_a_feed_error(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("offline", request=request)

        with pytest.raises(ReleaseFeedError):
            pypi(handler).latest()


class TestDoctorSaysSo:
    def test_a_newer_release_is_a_warning_with_no_path(self, tmp_path: Path) -> None:
        VaultInitializer(
            FileSystemVaultFileStore(tmp_path), FileSystemMarkdownStore(tmp_path)
        ).initialize("Test Vault")
        findings = (
            Doctor(
                FileSystemVaultFileStore(tmp_path),
                FileSystemMarkdownStore(tmp_path),
                release=NewerRelease("0.2.0", "0.2.1"),
            )
            .diagnose()
            .findings
        )
        found = [f for f in findings if f.code == "update_available"]
        assert len(found) == 1
        assert found[0].severity.value == "warning"
        assert found[0].path is None
        assert found[0].message == "never4ga 0.2.1 is available (installed 0.2.0)"
        assert "uv tool upgrade never4ga" in (found[0].repair_hint or "")


class TestTurningItOff:
    def test_the_config_setting_is_read(self) -> None:
        assert LocalConfig.parse("[updates]\ncheck = false\n").update_check is False
        assert LocalConfig.parse("").update_check is True

    def test_the_environment_variable_stops_any_request(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("NEVER4GA_NO_UPDATE_CHECK", "1")
        monkeypatch.setattr(PyPIReleaseFeed, "latest", _never)
        assert newer_release() is None

    def test_the_config_setting_stops_any_request(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("NEVER4GA_NO_UPDATE_CHECK", raising=False)
        monkeypatch.setattr(PyPIReleaseFeed, "latest", _never)
        assert newer_release(LocalConfig.parse("[updates]\ncheck = false\n")) is None

    def test_left_on_it_asks_and_keeps_the_answer_in_state(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("NEVER4GA_NO_UPDATE_CHECK", raising=False)
        monkeypatch.setattr(PyPIReleaseFeed, "latest", lambda self: "999.0.0")
        found = newer_release(LocalConfig())
        assert found is not None and found.latest == "999.0.0"
        from never4ga.platform_paths import PlatformPaths

        kept = json.loads(PlatformPaths.resolve().release_check.read_text())
        assert kept["latest"] == "999.0.0"


def _never(self: PyPIReleaseFeed) -> str:
    raise AssertionError("asked the network with the check turned off")
