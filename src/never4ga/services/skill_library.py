"""Keeping the Skills and Templates Never4gA ships current.

A shipped Skill lives in the shared Skills folder with every other Skill, and
a shipped template lives in `50_System/Templates/`. Either may have been edited
by the person who uses it, so neither is overwritten on the strength of a
version alone: each records the hash of the text it was written from, and "did
somebody edit this?" is answered by rehashing.

A shipped Skill keeps that hash in its own `metadata` block. A template cannot,
because its frontmatter is copied into every note made from it, so its hashes
live in a manifest beside the templates.

A copy written before hashes were recorded cannot be proven untouched. It
reports `UNKNOWN_PROVENANCE` and is never overwritten without `--force`.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from never4ga.domain.document import VaultPath
from never4ga.layout import VaultRoot
from never4ga.ports.vault_files import VaultFileStore
from never4ga.services.scaffold import SHIPPED_TEMPLATES, skill_body_hash

__all__ = [
    "SEED_MANIFEST",
    "SkillLibrary",
    "SkillRefresh",
    "SkillState",
    "SkillStatus",
    "refresh_reason",
    "skill_status",
    "would_change",
]

_VERSION_KEY: Final = "never4ga-version"
_SEED_KEY: Final = "never4ga-seed-hash"

#: Where a template's provenance lives, because it cannot live in the template.
#:
#: A Skill has a `metadata` block Never4gA owns, so its seed hash sits there and
#: travels with the file. A template is a *concept skeleton*: its frontmatter is
#: placeholders a person copies in Obsidian to start a note, so a field added
#: there would be copied into every concept made from it.
#:
#: In the vault rather than beside the index, because provenance has to travel
#: with the vault. `50_System/Templates/` is a declared
#: foreign-format island (`core/02` section 3.3) where nothing is validated or
#: indexed as a concept, which is what makes it a legitimate home for JSON.
SEED_MANIFEST: Final = "seed-manifest.json"

TEMPLATES_DIRECTORY: Final = f"{VaultRoot.SYSTEM}/Templates"


class SkillState(StrEnum):
    """Where one vault Skill stands against the one this build ships."""

    CURRENT = "current"
    """Same version, and the body still hashes to its seed. Nothing to do."""

    OUTDATED = "outdated"
    """An older version, provably untouched. The one case safe to refresh."""

    EDITED = "edited"
    """The body no longer hashes to its seed. Somebody's work; never ours."""

    UNKNOWN_PROVENANCE = "unknown_provenance"
    """Seeded before provenance was recorded, so an edit cannot be ruled out."""

    MISSING = "missing"
    """Shipped, and not in the vault at all."""


@dataclass(frozen=True, slots=True)
class SkillStatus:
    name: str
    state: SkillState
    vault_version: str | None
    shipped_version: str
    #: Whether the shipped body differs from what this copy was seeded with.
    #: Distinct from a version change, and reported differently: "0.3.0 ->
    #: 0.3.0" tells a reader nothing about why their Skill is being replaced.
    body_moved_on: bool = False

    @property
    def needs_a_person(self) -> bool:
        """Whether refreshing this one is a decision rather than a chore."""
        return self.state in (SkillState.EDITED, SkillState.UNKNOWN_PROVENANCE)


@dataclass(frozen=True, slots=True)
class SkillRefresh:
    """One Skill a refresh would change, or did."""

    name: str
    state: SkillState
    applied: bool
    detail: str = ""


class SkillLibrary:
    """Compares `50_System/Templates/` against the templates this build ships."""

    def __init__(self, files: VaultFileStore) -> None:
        self._files = files

    # -- templates --------------------------------------------------------

    def template_status(self) -> tuple[SkillStatus, ...]:
        """Every shipped template and where the vault's copy stands.

        The same five states as a Skill, decided the same way, from a hash kept
        beside the library rather than inside the file. There is no version
        field to compare: a template carries no metadata of its own, so
        "outdated" is "the recorded seed is not what this build ships" and
        "edited" is "the file is not what the recorded seed says it was".
        """
        recorded = self._manifest()
        return tuple(
            self._template_status_of(name, text, recorded)
            for name, text in sorted(SHIPPED_TEMPLATES.items())
        )

    def refresh_templates(self, *, apply: bool, force: bool = False) -> tuple[SkillRefresh, ...]:
        """Bring outdated templates up to date, on the same terms as Skills."""
        changes: list[SkillRefresh] = []
        recorded = dict(self._manifest())
        for status in self.template_status():
            if not would_change(status, force=force):
                continue
            if apply:
                shipped = SHIPPED_TEMPLATES[status.name]
                self._files.write_text(_template_path(status.name), shipped)
                recorded[status.name] = skill_body_hash(shipped)
            changes.append(
                SkillRefresh(
                    name=status.name,
                    state=status.state,
                    applied=apply,
                    detail=refresh_reason(status),
                )
            )
        if apply and changes:
            self._save_manifest(recorded)
        return tuple(changes)

    def _template_status_of(
        self, name: str, shipped: str, recorded: Mapping[str, str]
    ) -> SkillStatus:
        shipped_hash = skill_body_hash(shipped)
        text = self._files.read_text(_template_path(name))
        if text is None:
            return SkillStatus(name, SkillState.MISSING, None, shipped_hash)

        seeded = recorded.get(name)
        if seeded is None:
            return SkillStatus(name, SkillState.UNKNOWN_PROVENANCE, None, shipped_hash)
        if skill_body_hash(text) != seeded:
            return SkillStatus(name, SkillState.EDITED, seeded, shipped_hash)
        state = SkillState.CURRENT if seeded == shipped_hash else SkillState.OUTDATED
        return SkillStatus(name, state, seeded, shipped_hash)

    def _manifest(self) -> Mapping[str, str]:
        """What Never4gA last wrote into `50_System/Templates/`.

        An unreadable or malformed manifest is an absent one: every template
        then reports `unknown_provenance`, which refuses to overwrite anything.
        Failing towards "do not touch the user's files" is the only safe
        direction for a file whose whole job is to authorise overwriting them.
        """
        raw = self._files.read_text(_manifest_path())
        if raw is None:
            return {}
        try:
            loaded = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        if not isinstance(loaded, dict):
            return {}
        return {str(k): str(v) for k, v in loaded.items() if isinstance(v, str)}

    def _save_manifest(self, recorded: Mapping[str, str]) -> None:
        self._files.write_text(
            _manifest_path(), json.dumps(dict(sorted(recorded.items())), indent=2) + "\n"
        )


def _metadata(text: str, key: str) -> str | None:
    """One `metadata:` value, read without a YAML codec.

    A Skill is a foreign-format island (core/04 section 20) and the services
    layer owns no YAML parser -- `ruamel.yaml` is confined to
    `adapters/filesystem/`. These four fields are written by
    `scaffold._skill` as quoted scalars on their own line, so reading them back
    is a line scan and not a parse. Anything more structured than that is a sign
    the file stopped being one Never4gA wrote.
    """
    for line in _frontmatter(text).splitlines():
        stripped = line.strip()
        if stripped.startswith(f"{key}:"):
            _, _, value = stripped.partition(":")
            return value.strip().strip('"')
    return None


def _frontmatter(text: str) -> str:
    if not text.startswith("---\n"):
        return ""
    end = text.find("\n---\n", 3)
    return text[4:end] if end != -1 else ""


def _body(text: str) -> str:
    if not text.startswith("---\n"):
        return text
    end = text.find("\n---\n", 3)
    return text if end == -1 else text[end + len("\n---\n") :]


def _template_path(name: str) -> VaultPath:
    return VaultPath.parse(f"{TEMPLATES_DIRECTORY}/{name}")


def _manifest_path() -> VaultPath:
    return VaultPath.parse(f"{TEMPLATES_DIRECTORY}/{SEED_MANIFEST}")


def template_seed_manifest() -> str:
    """The manifest a fresh vault is seeded with, for `init` to write."""
    recorded = {name: skill_body_hash(text) for name, text in sorted(SHIPPED_TEMPLATES.items())}
    return json.dumps(recorded, indent=2) + "\n"


def skill_status(name: str, shipped: str, present: str | None) -> SkillStatus:
    """Where one copy of a shipped Skill stands against the text this build ships.

    ``present`` is the copy's `SKILL.md`, or None when there is no copy.
    """
    shipped_version = _metadata(shipped, _VERSION_KEY) or ""
    if present is None:
        return SkillStatus(name, SkillState.MISSING, None, shipped_version)
    version = _metadata(present, _VERSION_KEY)
    seeded = _metadata(present, _SEED_KEY)
    if seeded is None:
        return SkillStatus(name, SkillState.UNKNOWN_PROVENANCE, version, shipped_version)
    if skill_body_hash(_body(present)) != seeded:
        return SkillStatus(name, SkillState.EDITED, version, shipped_version)
    # Untouched, so the only question left is whether the product moved. The
    # seed hash answers it: a shipped body that no longer hashes to it is a
    # change this copy has never seen, whether or not the version was bumped.
    # A bumped version alone still counts, for a deliberate bump.
    moved_on = skill_body_hash(_body(shipped)) != seeded
    state = SkillState.OUTDATED if moved_on or version != shipped_version else SkillState.CURRENT
    return SkillStatus(name, state, version, shipped_version, body_moved_on=moved_on)


def would_change(status: SkillStatus, *, force: bool) -> bool:
    """Whether a refresh writes this one: always when missing or outdated, else only forced."""
    if status.state in (SkillState.OUTDATED, SkillState.MISSING):
        return True
    return force and status.needs_a_person


def refresh_reason(status: SkillStatus) -> str:
    match status.state:
        case SkillState.MISSING:
            return f"not there yet; ships at {status.shipped_version}"
        case SkillState.OUTDATED if status.body_moved_on:
            version = (
                f"{status.vault_version} -> {status.shipped_version}"
                if status.vault_version != status.shipped_version
                else f"still {status.shipped_version}"
            )
            return f"the shipped text changed ({version})"
        case SkillState.OUTDATED:
            return f"{status.vault_version} -> {status.shipped_version}"
        case SkillState.EDITED:
            return "edited; replaced because --force was given"
        case _:
            return "provenance unknown; replaced because --force was given"
