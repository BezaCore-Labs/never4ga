"""`skills adopt`: bring a Skill a client has into the vault (`core/09` section 13).

A Skill installed through a client's own marketplace, a plugin or an installer
reaches that one client, and nothing tells the others it exists. Adoption is the
explicit act that converts it into reviewed, Never4gA-owned source: copied into
`50_System/Skills/`, with a provenance record saying where it came from, and
from there deployed to every client by `adapters sync`.

The constraints, which are the point:

- **explicit, and reviewed first.** `core/04` section 27 treats a third-party
  Skill as source code. :meth:`SkillAdopter.plan` writes nothing and lists
  every file, naming the scripts, so a person can read what will land before
  it does;
- **faithful or not at all.** The vault holds Skills as text. A file that is
  not text could not arrive as itself, so its Skill is refused rather than
  landed without it. Files in hidden directories are left behind and named,
  because the vault never reads them and no sync would ever deploy them, and
  so are Python caches, which are generated and not part of any Skill;
- **the vendoring gate applies.** Text that hides instructions from a reviewer
  is refused at the door, as it is for any vendored material;
- **one act, or none.** Every check runs before the first write, and a write
  that fails part way takes back what it wrote;
- **nothing is overwritten.** A name the vault already holds is refused, and
  so is one that already has a provenance record;
- **a plugin keeps everything else.** Only the Skill is adopted; the plugin's
  commands, hooks, agents and servers stay with it (`core/09` section 7).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final

from never4ga.domain.document import VaultPath
from never4ga.domain.identity import ConceptId
from never4ga.domain.text_hazards import scan_text
from never4ga.domain.vendoring import Origin, OriginKind
from never4ga.errors import Never4gaError
from never4ga.ports.vault_files import VaultFileStore
from never4ga.services.adapters import (
    SKILLS_DIRECTORY,
    AdapterService,
    AdapterSyncError,
    Claim,
    ClientStatus,
    OutsideSkill,
)
from never4ga.services.authoring import Clock, format_timestamp, utc_now
from never4ga.services.scaffold import SKILLS
from never4ga.services.skill_authoring import is_skill_name
from never4ga.services.vendoring import VendoringService, provenance_path

__all__ = ["Adopted", "AdoptionPlan", "SkillAdopter", "SkillAdoptionError"]

#: What marks a file a reviewer should read as code rather than as prose.
_SCRIPT_SUFFIXES: Final = frozenset(
    {".py", ".sh", ".bash", ".zsh", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".ps1"}
)

#: Compiled Python, which an interpreter writes beside a script it runs.
_CACHE_SUFFIXES: Final = frozenset({".pyc", ".pyo"})

#: A top-level field in `SKILL.md`'s frontmatter, read without a YAML parser:
#: the services layer takes no third-party dependency, and two scalar fields do
#: not need one.
_FIELD: Final = re.compile(r"^(?P<key>license|author):[ \t]*(?P<value>\S.*?)[ \t]*$", re.MULTILINE)


class SkillAdoptionError(Never4gaError):
    """A Skill could not be adopted as asked, and nothing was written."""


@dataclass(frozen=True, slots=True)
class AdoptionPlan:
    """What adopting would do, for a person to read before it happens."""

    client_id: str
    client_title: str
    name: str
    source: Path
    plugin: str | None
    destination: VaultPath
    #: Every file that would land, relative to the Skill.
    files: tuple[str, ...]
    #: The ones a reviewer should read as code.
    scripts: tuple[str, ...]
    #: Files in hidden directories, which the vault never reads, and Python
    #: caches, which an interpreter regenerates.
    left_behind: tuple[str, ...]
    license: str | None
    author: str | None
    #: What a person should know before applying, said in full.
    notes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Adopted:
    """What adopting did."""

    plan: AdoptionPlan
    provenance: VaultPath
    #: Which client copies became Never4gA's to manage, and which did not.
    claims: tuple[Claim, ...]


class SkillAdopter:
    """Plans and performs the adoption of one Skill from one client."""

    def __init__(
        self,
        adapters: AdapterService,
        files: VaultFileStore,
        vendoring: VendoringService,
        *,
        actor: str,
        now: Clock = utc_now,
    ) -> None:
        self._adapters = adapters
        self._files = files
        self._vendoring = vendoring
        self._actor = actor
        self._now = now

    def plan(self, client_id: str, name: str, *, plugin: str | None = None) -> AdoptionPlan:
        """Everything adopting would do, checked, with nothing written."""
        status = self._installed(client_id)
        if not is_skill_name(name):
            raise SkillAdoptionError(
                f"{name!r} is not a Skill name the vault can hold: lowercase letters, "
                "digits and single hyphens, at most 64 characters, as the Agent Skills "
                "format asks. Rename it in the client first"
            )
        subject = f"{SKILLS_DIRECTORY}/{name}"
        if self._vault_holds(subject):
            raise SkillAdoptionError(
                f"the vault already holds {subject}; adopting never overwrites. "
                "A copy in a client under that name is a collision for `adapters doctor`"
            )
        if name in SKILLS:
            # Absent from the vault, so `skills refresh --apply` restores it.
            raise SkillAdoptionError(
                f"{name} is one of the Skills Never4gA ships; `skills refresh` restores it"
            )
        record = provenance_path(subject)
        if self._files.exists(record):
            raise SkillAdoptionError(
                f"{record} already exists and describes a Skill of that name; "
                "remove or rename it before adopting another"
            )

        skill = self._find(status, name, plugin)
        tree, non_text = self._adapters.read_source(skill.path)
        left_behind = tuple(sorted(path for path in tree if _is_left_behind(path)))
        kept = {path: text for path, text in tree.items() if path not in left_behind}
        unfaithful = sorted(path for path in non_text if path not in left_behind)
        if unfaithful:
            raise SkillAdoptionError(
                f"{name} carries files that are not text, which the vault cannot hold "
                f"as they are: {', '.join(unfaithful)}"
            )
        hazards = [
            f"{path}:{hazard}" for path, text in sorted(kept.items()) for hazard in scan_text(text)
        ]
        if hazards:
            listed = "\n  ".join(hazards[:10])
            more = f"\n  ... and {len(hazards) - 10} more" if len(hazards) > 10 else ""
            raise SkillAdoptionError(
                f"{name} carries text that must not be vendored as it stands:\n  {listed}{more}"
            )
        for path in kept:
            try:
                VaultPath.parse(f"{subject}/{path}")
            except Never4gaError as error:
                raise SkillAdoptionError(
                    f"{name}/{path} cannot be a vault path: {error}"
                ) from error

        fields = _frontmatter_fields(kept.get("SKILL.md", ""))
        notes: list[str] = []
        if skill.plugin is not None:
            notes.append(
                f"{status.descriptor.title} will hold it twice after `adapters sync`: "
                f"once from the plugin {skill.plugin} and once from the vault. "
                "Uninstall the plugin, or accept both"
            )
        return AdoptionPlan(
            client_id=status.client_id,
            client_title=status.descriptor.title,
            name=name,
            source=skill.path,
            plugin=skill.plugin,
            destination=VaultPath.parse(subject),
            files=tuple(sorted(kept)),
            scripts=tuple(sorted(path for path in kept if _is_script(path))),
            left_behind=left_behind,
            license=fields.get("license"),
            author=fields.get("author"),
            notes=tuple(notes),
        )

    def adopt(self, client_id: str, name: str, *, plugin: str | None = None) -> Adopted:
        """Copy it into the vault, record where it came from, and claim exact copies."""
        plan = self.plan(client_id, name, plugin=plugin)
        tree, _ = self._adapters.read_source(plan.source)
        subject = str(plan.destination)
        written: list[VaultPath] = []
        try:
            self._files.ensure_directory(plan.destination)
            for relative in plan.files:
                path = VaultPath.parse(f"{subject}/{relative}")
                self._files.write_text(path, tree[relative])
                written.append(path)
            record = self._vendoring.record(
                subject,
                Origin(
                    kind=OriginKind.LOCAL,
                    fetched_at=format_timestamp(self._now()),
                    url=plan.source.as_uri(),
                    license=plan.license,
                    author=plan.author,
                ),
            )
            identity = ConceptId.new()
            base = {
                **self._vendoring.base_frontmatter(record, concept_id=identity, actor=self._actor),
                "title": f"Adopted: {plan.name}",
            }
            provenance = self._vendoring.write(
                record, concept_id=identity, base=base, body=_body(plan)
            )
        except BaseException:
            # One act or none: a Skill half-copied into the vault would be
            # deployed half-copied to every client.
            for path in reversed(written):
                self._files.remove(path)
            raise
        try:
            claims = self._adapters.claim(plan.name)
        except AdapterSyncError as error:
            raise SkillAdoptionError(str(error)) from error
        return Adopted(plan=plan, provenance=provenance, claims=claims)

    # -- finding it -------------------------------------------------------

    def _installed(self, client_id: str) -> ClientStatus:
        try:
            status = self._adapters.client(client_id)
        except AdapterSyncError as error:
            raise SkillAdoptionError(str(error)) from error
        if not status.installed:
            raise SkillAdoptionError(f"{client_id} is not installed on this machine")
        return status

    def _vault_holds(self, subject: str) -> bool:
        """Whether anything at all is under the Skill's directory already."""
        prefix = tuple(subject.split("/"))
        return any(path.segments[: len(prefix)] == prefix for path in self._files.iter_paths())

    def _find(self, status: ClientStatus, name: str, plugin: str | None) -> OutsideSkill:
        candidates = [
            skill
            for skill in self._adapters.outside_vault().skills
            if skill.client_id == status.client_id and skill.name == name
        ]
        if plugin is not None:
            for skill in candidates:
                if skill.plugin == plugin:
                    return skill
            raise SkillAdoptionError(
                f"{status.client_id} has no Skill named {name} in the plugin {plugin}"
            )
        for skill in candidates:
            if skill.plugin is None:
                return skill
        carriers = sorted(str(skill.plugin) for skill in candidates)
        if carriers:
            raise SkillAdoptionError(
                f"{name} on {status.client_id} is carried by the plugin "
                f"{', '.join(carriers)}; name the plugin to adopt it from there"
            )
        raise SkillAdoptionError(f"{status.client_id} has no Skill named {name} outside the vault")


def _is_left_behind(relative: str) -> bool:
    """A file the vault would never read, or that no Skill is made of."""
    path = PurePosixPath(relative)
    return (
        any(part.startswith(".") or part == "__pycache__" for part in path.parts)
        or path.suffix in _CACHE_SUFFIXES
    )


def _is_script(relative: str) -> bool:
    path = PurePosixPath(relative)
    return path.parts[0] == "scripts" or path.suffix in _SCRIPT_SUFFIXES


def _frontmatter_fields(text: str) -> dict[str, str]:
    """`license` and `author` from a `SKILL.md`'s frontmatter, when it states them."""
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    block = text[3:end] if end != -1 else ""
    return {match["key"]: match["value"].strip("'\"") for match in _FIELD.finditer(block)}


def _body(plan: AdoptionPlan) -> str:
    """The provenance record's prose: where it came from, and what was not taken."""
    if plan.plugin is None:
        where = f"{plan.client_title}'s skills directory"
    else:
        where = f"the {plan.client_title} plugin `{plan.plugin}`"
    lines = [
        f"# Adopted: {plan.name}",
        "",
        f"Adopted into the vault by `never4ga skills adopt` from {where}, "
        f"`{plan.source}`, after review of its {len(plan.files)} file(s).",
    ]
    if plan.scripts:
        lines += ["", f"Scripts reviewed: {', '.join(f'`{s}`' for s in plan.scripts)}."]
    if plan.plugin is not None:
        lines += [
            "",
            "Only the Skill was adopted. The plugin's other parts -- commands, hooks, "
            "agents and MCP servers -- stay with it, provider-native (`core/09` section 7).",
        ]
    if plan.left_behind:
        lines += [
            "",
            "Left behind, as hidden directories the vault does not read or Python "
            "caches that are not part of the Skill: "
            + ", ".join(f"`{path}`" for path in plan.left_behind)
            + ".",
        ]
    return "\n".join(lines) + "\n"
