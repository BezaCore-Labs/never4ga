"""`skills new`: a Skill we author, started from the template.

It is written into the shared Skills folder, where every client reads it, and
reaches the vault's copy at the next `adapters sync --apply` like any other
Skill.

The template governs Skills *we* author. It is a generator, not a gate: a
Skill from anywhere else keeps whatever shape its author chose, and nothing in
`doctor`, `validate` or the gate checks conformance. The template is read from
the vault, so an edit to `50_System/Templates/skill.md` is honoured; the
shipped text is the fallback for a vault without it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from never4ga.domain.document import VaultPath
from never4ga.errors import Never4gaError
from never4ga.ports.client_files import ClientFileStore
from never4ga.ports.vault_files import VaultFileStore
from never4ga.services.scaffold import (
    SKILL_TEMPLATE,
    SKILL_TEMPLATE_FILENAME,
    SKILLS,
    authored_skill,
)
from never4ga.services.skill_library import TEMPLATES_DIRECTORY

__all__ = ["Authored", "SkillAuthor", "SkillAuthoringError", "is_skill_name"]

#: The Agent Skills contract for a name: lowercase, digits and hyphens, no
#: hyphen at either end, at most 64 characters. A Skill's directory is its
#: name, so this is also what keeps the path portable.
_NAME: Final = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_NAME_LIMIT: Final = 64


def is_skill_name(name: str) -> bool:
    """Whether the Agent Skills format allows this name, and so this directory."""
    return bool(_NAME.match(name)) and len(name) <= _NAME_LIMIT


class SkillAuthoringError(Never4gaError):
    """A Skill could not be started: the name, or something already there."""


@dataclass(frozen=True, slots=True)
class Authored:
    """What `skills new` wrote."""

    name: str
    path: Path


class SkillAuthor:
    """Starts a Skill of ours in the shared Skills folder, from the vault's template."""

    def __init__(self, files: VaultFileStore, shared: ClientFileStore, directory: Path) -> None:
        self._files = files
        self._shared = shared
        self._directory = directory

    def author(self, name: str, description: str) -> Authored:
        if not is_skill_name(name):
            raise SkillAuthoringError(
                f"{name!r} is not a Skill name: lowercase letters, digits and single "
                f"hyphens, at most {_NAME_LIMIT} characters, as the Agent Skills format asks"
            )
        if name in SKILLS:
            raise SkillAuthoringError(
                f"{name} is one of the Skills Never4gA ships; it is refreshed, not authored"
            )
        if not description.strip():
            raise SkillAuthoringError("a Skill needs a description; it is what a client lists")
        root = self._directory / name
        if self._shared.exists(root):
            raise SkillAuthoringError(
                f"{root} already exists; a Skill is authored once and then edited in place"
            )
        path = root / "SKILL.md"
        self._shared.write_file(
            path, authored_skill(name, description.strip(), template=self._template())
        )
        return Authored(name, path)

    def _template(self) -> str:
        """The vault's copy, and the shipped text only when there is none."""
        text = self._files.read_text(
            VaultPath.parse(f"{TEMPLATES_DIRECTORY}/{SKILL_TEMPLATE_FILENAME}")
        )
        return text if text is not None else SKILL_TEMPLATE
