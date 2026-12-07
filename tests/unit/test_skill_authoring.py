"""`skills new`: a Skill we author starts from the template, in the shared Skills folder.

The template is a generator and never a gate. These tests hold the verb to
that: what it writes, what it refuses, and that nothing here checks a Skill it
did not write.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from never4ga.adapters.filesystem import (
    FileSystemClientFileStore,
    FileSystemMarkdownStore,
    FileSystemVaultFileStore,
)
from never4ga.services import scaffold
from never4ga.services.skill_authoring import SkillAuthor, SkillAuthoringError
from never4ga.services.skill_library import SkillLibrary
from never4ga.services.vault import VaultInitializer


def _clock() -> datetime:
    return datetime(2026, 9, 11, 20, 0, tzinfo=UTC)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    vault = tmp_path / "vault"
    vault.mkdir()
    return vault


@pytest.fixture
def files(root: Path) -> FileSystemVaultFileStore:
    return FileSystemVaultFileStore(root)


@pytest.fixture
def documents(root: Path, files: FileSystemVaultFileStore) -> FileSystemMarkdownStore:
    documents = FileSystemMarkdownStore(root)
    VaultInitializer(files, documents, now=_clock).initialize("Test Vault")
    documents.refresh()
    return documents


@pytest.fixture
def shared(tmp_path: Path) -> Path:
    return tmp_path / "home" / ".agents" / "skills"


@pytest.fixture
def author(
    files: FileSystemVaultFileStore, documents: FileSystemMarkdownStore, shared: Path
) -> SkillAuthor:
    return SkillAuthor(files, FileSystemClientFileStore(), shared)


class TestWhatItWrites:
    def test_the_skill_lands_in_the_shared_folder(
        self, author: SkillAuthor, root: Path, shared: Path
    ) -> None:
        authored = author.author("release-notes", "Writes release notes from merged pull requests.")
        assert authored.path == shared / "release-notes" / "SKILL.md"
        assert authored.path.is_file()
        assert not (root / "50_System" / "Skills" / "release-notes").exists()

    def test_the_name_and_description_are_filled_in(self, author: SkillAuthor, root: Path) -> None:
        authored = author.author("release-notes", "Writes release notes from merged pull requests.")
        text = authored.path.read_text()
        assert text.startswith("---\nname: release-notes\n")
        assert 'description: "Writes release notes from merged pull requests."' in text
        assert "# release-notes\n" in text

    def test_it_is_ours_and_a_draft(self, author: SkillAuthor, root: Path) -> None:
        # core/04 section 21's metadata, as strings. `draft` rather than
        # `reviewed`: nobody has read a Skill that is all placeholders.
        text = author.author("thing", "Does a thing.").path.read_text()
        assert 'never4ga-source: "authored"' in text
        assert 'never4ga-review-status: "draft"' in text
        assert "never4ga-seed-hash" not in text

    def test_a_description_with_quotes_stays_valid_yaml(
        self, author: SkillAuthor, root: Path
    ) -> None:
        text = author.author("q", 'Says "hello": twice.').path.read_text()
        assert 'description: "Says \\"hello\\": twice."' in text

    def test_the_rest_is_left_for_the_author(self, author: SkillAuthor, root: Path) -> None:
        text = author.author("thing", "Does a thing.").path.read_text()
        assert "## When to use it" in text
        assert "## Never" in text
        assert "<" in text.split("---\n", 2)[2]


class TestWhatItRefuses:
    def test_a_name_outside_the_agent_skills_format(self, author: SkillAuthor) -> None:
        for bad in ("Release Notes", "release_notes", "-release", "release-", "a" * 65):
            with pytest.raises(SkillAuthoringError, match="not a Skill name"):
                author.author(bad, "x")

    def test_a_shipped_skills_name(self, author: SkillAuthor) -> None:
        with pytest.raises(SkillAuthoringError, match="ships"):
            author.author("never4ga-startup", "x")

    def test_a_skill_that_is_already_there(self, author: SkillAuthor) -> None:
        author.author("thing", "Does a thing.")
        with pytest.raises(SkillAuthoringError, match="already exists"):
            author.author("thing", "Does a thing again.")

    def test_an_empty_description(self, author: SkillAuthor) -> None:
        with pytest.raises(SkillAuthoringError, match="description"):
            author.author("thing", "   ")


class TestTheTemplateIsTheVaults:
    def test_an_edited_vault_template_is_what_is_used(
        self, author: SkillAuthor, root: Path
    ) -> None:
        # The template it starts from is honoured the way an edited concept
        # template is.
        template = root / "50_System" / "Templates" / "skill.md"
        template.write_text(template.read_text().replace("## Never", "## House rules"))
        text = author.author("thing", "Does a thing.").path.read_text()
        assert "## House rules" in text
        assert "## Never" not in text

    def test_a_vault_without_the_template_gets_the_shipped_one(
        self, author: SkillAuthor, root: Path
    ) -> None:
        (root / "50_System" / "Templates" / "skill.md").unlink()
        text = author.author("thing", "Does a thing.").path.read_text()
        assert "## Never" in text


class TestItIsAGeneratorNotAGate:
    def test_the_template_is_seeded_and_kept_current(
        self, files: FileSystemVaultFileStore, documents: FileSystemMarkdownStore, root: Path
    ) -> None:
        assert (
            root / "50_System" / "Templates" / "skill.md"
        ).read_text() == scaffold.SKILL_TEMPLATE
        by_name = {status.name: status for status in SkillLibrary(files).template_status()}
        assert by_name["skill.md"].state.value == "current"
