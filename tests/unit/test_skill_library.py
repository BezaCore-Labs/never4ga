"""Keeping the Skills Never4gA ships current in the shared Skills folder.

A shipped Skill lives in `~/.agents/skills` with every other Skill, where the
person using it may edit it. Each copy records the hash of the body it was
written from, so an edit is a property of the file rather than a memory of
having written it. These tests pin the rules that follow: never overwrite an
edit (`core/04` section 25 rules 1 and 4), report drift rather than resolve it
(rule 5), and support a dry run (rule 7).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

import pytest

from never4ga.adapters.filesystem import (
    DeploymentFile,
    FileSystemClientFileStore,
    FileSystemMarkdownStore,
    FileSystemVaultFileStore,
)
from never4ga.services import VaultInitializer
from never4ga.services.adapters import AdapterService
from never4ga.services.doctor import Doctor, Finding
from never4ga.services.scaffold import SKILLS
from never4ga.services.skill_library import SkillState


def fixed_clock() -> datetime:
    return datetime(2026, 8, 27, 12, 0, 0, tzinfo=UTC)


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    root = tmp_path / "vault"
    root.mkdir()
    VaultInitializer(
        FileSystemVaultFileStore(root), FileSystemMarkdownStore(root), now=fixed_clock
    ).initialize("Test Vault")
    return root


@pytest.fixture
def shared(tmp_path: Path) -> Path:
    return tmp_path / "home" / ".agents" / "skills"


@pytest.fixture
def service(vault: Path, tmp_path: Path) -> AdapterService:
    """Over a shared folder the shipped Skills were already written into."""
    built = AdapterService(
        [],
        FileSystemVaultFileStore(vault),
        DeploymentFile(tmp_path / "state" / "deployments.json"),
        FileSystemClientFileStore(),
        home=tmp_path / "home",
        now=fixed_clock,
    )
    built.refresh_shipped(apply=True)
    return built


def states(service: AdapterService) -> Mapping[str, SkillState]:
    return {status.name: status.state for status in service.shipped_skills()}


def rewrite(shared: Path, name: str, body: str) -> None:
    """Edit a shipped Skill the way a user would -- body only, frontmatter kept."""
    path = shared / name / "SKILL.md"
    head, _, _ = path.read_text().partition("\n---\n")
    path.write_text(f"{head}\n---\n{body}")


def age(shared: Path, name: str) -> None:
    """Make a copy look like an older Never4gA wrote it: untouched, older version."""
    path = shared / name / "SKILL.md"
    path.write_text(
        re.sub(r'never4ga-version: "[^"]*"', 'never4ga-version: "0.0.1"', path.read_text())
    )


def ship(monkeypatch: pytest.MonkeyPatch, name: str, body: str) -> None:
    shipped = dict(SKILLS)
    shipped[name] = body
    monkeypatch.setattr("never4ga.services.adapters.SKILLS", shipped)


def diagnose(vault: Path, service: AdapterService) -> tuple[Finding, ...]:
    return (
        Doctor(
            FileSystemVaultFileStore(vault),
            FileSystemMarkdownStore(vault),
            adapters=service.diagnose(),
        )
        .diagnose()
        .findings
    )


class TestAFreshFolderIsCurrent:
    def test_every_shipped_skill_reports_current(self, service: AdapterService) -> None:
        assert set(states(service).values()) == {SkillState.CURRENT}

    def test_there_is_nothing_to_refresh(self, service: AdapterService) -> None:
        assert service.refresh_shipped(apply=False) == ()


class TestAnOutdatedSkillIsVisibleAndFixable:
    def test_an_older_version_reports_outdated(self, shared: Path, service: AdapterService) -> None:
        age(shared, "never4ga-wrap")
        assert states(service)["never4ga-wrap"] is SkillState.OUTDATED

    def test_refresh_without_apply_changes_nothing(
        self, shared: Path, service: AdapterService
    ) -> None:
        age(shared, "never4ga-wrap")
        before = (shared / "never4ga-wrap" / "SKILL.md").read_text()
        planned = service.refresh_shipped(apply=False)
        assert [(change.name, change.applied) for change in planned] == [("never4ga-wrap", False)]
        assert (shared / "never4ga-wrap" / "SKILL.md").read_text() == before

    def test_refresh_with_apply_writes_the_shipped_text(
        self, shared: Path, service: AdapterService
    ) -> None:
        age(shared, "never4ga-wrap")
        applied = service.refresh_shipped(apply=True)
        assert [(change.name, change.applied) for change in applied] == [("never4ga-wrap", True)]
        assert set(states(service).values()) == {SkillState.CURRENT}


class TestAnEditIsNeverDestroyed:
    def test_an_edited_skill_reports_edited(self, shared: Path, service: AdapterService) -> None:
        rewrite(shared, "never4ga-wrap", "# Mine\n\nI rewrote this.\n")
        assert states(service)["never4ga-wrap"] is SkillState.EDITED

    def test_an_edited_skill_is_not_refreshed_even_when_outdated(
        self, shared: Path, service: AdapterService
    ) -> None:
        age(shared, "never4ga-wrap")
        rewrite(shared, "never4ga-wrap", "# Mine\n\nI rewrote this.\n")
        mine = (shared / "never4ga-wrap" / "SKILL.md").read_text()
        service.refresh_shipped(apply=True)
        assert (shared / "never4ga-wrap" / "SKILL.md").read_text() == mine

    def test_force_overwrites_an_edit_because_the_user_asked(
        self, shared: Path, service: AdapterService
    ) -> None:
        rewrite(shared, "never4ga-wrap", "# Mine\n\nI rewrote this.\n")
        service.refresh_shipped(apply=True, force=True)
        assert set(states(service).values()) == {SkillState.CURRENT}


class TestAMissingSkillIsRestored:
    def test_a_deleted_skill_reports_missing_and_is_restored(
        self, shared: Path, service: AdapterService
    ) -> None:
        (shared / "never4ga-wrap" / "SKILL.md").unlink()
        assert states(service)["never4ga-wrap"] is SkillState.MISSING
        service.refresh_shipped(apply=True)
        assert (shared / "never4ga-wrap" / "SKILL.md").exists()


class TestACopyWithoutASeedHash:
    """A copy with no seed hash cannot be proven unedited, so `--force` is the way through."""

    def _strip(self, shared: Path) -> tuple[Path, str]:
        path = shared / "never4ga-wrap" / "SKILL.md"
        stripped = (
            "\n".join(
                line for line in path.read_text().splitlines() if "never4ga-seed-hash" not in line
            )
            + "\n"
        )
        path.write_text(stripped)
        return path, stripped

    def test_it_reports_unknown_provenance(self, shared: Path, service: AdapterService) -> None:
        self._strip(shared)
        assert states(service)["never4ga-wrap"] is SkillState.UNKNOWN_PROVENANCE

    def test_it_is_not_overwritten_without_force(
        self, shared: Path, service: AdapterService
    ) -> None:
        path, stripped = self._strip(shared)
        service.refresh_shipped(apply=True)
        assert path.read_text() == stripped


class TestDoctorSaysSo:
    def test_an_outdated_skill_is_a_warning(
        self, vault: Path, shared: Path, service: AdapterService
    ) -> None:
        age(shared, "never4ga-wrap")
        assert "skill_is_outdated" in {f.code for f in diagnose(vault, service)}

    def test_a_current_folder_reports_nothing_about_skills(
        self, vault: Path, service: AdapterService
    ) -> None:
        assert "skill_is_outdated" not in {f.code for f in diagnose(vault, service)}

    def test_an_edited_skill_is_not_reported_as_outdated(
        self, vault: Path, shared: Path, service: AdapterService
    ) -> None:
        rewrite(shared, "never4ga-wrap", "# Mine\n\nI rewrote this.\n")
        assert "skill_is_outdated" not in {f.code for f in diagnose(vault, service)}


class TestTheProductMovingOnWithoutAVersionBump:
    """A shipped body that changed with no version bump is outdated, not current forever."""

    _MARKER = "And mind the flag order."

    def _moved(self, monkeypatch: pytest.MonkeyPatch, name: str = "never4ga-startup") -> None:
        ship(
            monkeypatch,
            name,
            SKILLS[name].replace(
                "Run this before substantive work, once.",
                f"Run this before substantive work, once. {self._MARKER}",
            ),
        )

    def test_a_changed_body_at_the_same_version_reports_outdated(
        self, service: AdapterService, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._moved(monkeypatch)
        assert states(service)["never4ga-startup"] is SkillState.OUTDATED

    def test_refresh_carries_the_change_into_the_folder(
        self, shared: Path, service: AdapterService, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._moved(monkeypatch)
        assert [c.name for c in service.refresh_shipped(apply=True)] == ["never4ga-startup"]
        assert self._MARKER in (shared / "never4ga-startup" / "SKILL.md").read_text()

    def test_a_local_edit_still_wins_over_a_shipped_change(
        self, shared: Path, service: AdapterService, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """When both sides moved, the answer is EDITED, which needs a person."""
        rewrite(shared, "never4ga-startup", "# Mine now\n")
        self._moved(monkeypatch)
        assert states(service)["never4ga-startup"] is SkillState.EDITED
        assert service.refresh_shipped(apply=False) == ()


class TestTheMessageSaysWhichThingChanged:
    def _message(self, vault: Path, service: AdapterService) -> str:
        return next(f.message for f in diagnose(vault, service) if f.code == "skill_is_outdated")

    def _ship(self, monkeypatch: pytest.MonkeyPatch, *, version: str | None) -> str:
        name = "never4ga-startup"
        body = SKILLS[name].replace(
            "Run this before substantive work, once.",
            "Run this before substantive work, once. And something else.",
        )
        current = re.search(r'never4ga-version: "([^"]+)"', body).group(1)  # type: ignore[union-attr]
        if version is not None:
            body = body.replace(f'never4ga-version: "{current}"', f'never4ga-version: "{version}"')
        ship(monkeypatch, name, body)
        return current

    def test_a_bumped_version_names_both_versions(
        self, vault: Path, service: AdapterService, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        current = self._ship(monkeypatch, version="0.4.0")
        message = self._message(vault, service)
        assert f"{current} -> 0.4.0" in message
        assert "still" not in message

    def test_an_unchanged_version_says_the_text_is_what_changed(
        self, vault: Path, service: AdapterService, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        current = self._ship(monkeypatch, version=None)
        message = self._message(vault, service)
        assert f"the shipped text changed (still {current})" in message
