"""One sync engine over a table of client descriptors, and the shared Skills folder.

**Skills.** Every supported client reads one folder, `~/.agents/skills`, where
Skills are installed, written, updated and removed. Never4gA keeps a copy of
each Skill in that folder in the vault's `50_System/Skills/`, as a reference:
a new Skill is copied in, a changed one is brought up to date from the folder,
and nothing is deleted from the vault. Nothing here tracks who wrote a Skill.
The Skills this build ships are written into the shared folder, under the
same rule as a shipped template: never over a copy somebody edited.

**Agents.** Agent definitions in `50_System/Agents/` are deployed to clients
that take them. :func:`~never4ga.domain.extensions.plan_capability_sync`
encodes the rules of `core/04` section 25 -- preserve the unmanaged, conflict
on a name collision, never remove without ownership proof -- and the ownership
manifest says which copies are Never4gA's.

**An adapter is a descriptor, not a class.** Nothing below knows the name of
any particular client. Supporting another client is a row in a TOML file and a
test.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Final

from never4ga.domain.clients import ClientDescriptor, DeploymentMechanism
from never4ga.domain.deployments import Deployment, tree_hash
from never4ga.domain.document import VaultPath
from never4ga.domain.extensions import (
    NEVER4GA_OWNER,
    ClientState,
    DeploymentMode,
    DiscoveredCapability,
    ExtensionClass,
    ExtensionRecord,
    OwnershipProof,
    Permissions,
    PortabilityLevel,
    SyncAction,
    SyncActionKind,
    SyncPlan,
    plan_capability_sync,
)
from never4ga.domain.vendoring import file_digests
from never4ga.errors import Never4gaError
from never4ga.layout import VaultRoot
from never4ga.ports.client_files import ClientFileStore
from never4ga.ports.deployments import DeploymentStore
from never4ga.ports.vault_files import VaultFileStore
from never4ga.services.authoring import Clock, format_timestamp, utc_now
from never4ga.services.scaffold import SKILLS
from never4ga.services.skill_library import (
    SkillRefresh,
    SkillState,
    SkillStatus,
    refresh_reason,
    skill_status,
    would_change,
)

__all__ = [
    "AGENTS_DIRECTORY",
    "SHARED_SKILLS_PATH",
    "SKILLS_DIRECTORY",
    "AdapterFinding",
    "AdapterService",
    "AdapterSyncError",
    "CanonicalAgent",
    "CanonicalSkill",
    "ClientStatus",
    "SkillCopy",
    "SyncOutcome",
    "canonical_agents",
    "canonical_skills",
]

#: Where the vault keeps its copy of every Skill (core/04 section 20).
SKILLS_DIRECTORY: Final = f"{VaultRoot.SYSTEM}/Skills"

#: The one folder every supported client reads Skills from, natively or
#: through links the user keeps. Written as a user writes it, and resolved
#: against the home directory the service is given.
SHARED_SKILLS_PATH: Final = "~/.agents/skills"

#: Where canonical agent definitions live, reserved by `core/01`.
AGENTS_DIRECTORY: Final = f"{VaultRoot.SYSTEM}/Agents"

#: The reason a conflict carries when the client's copy was edited after it was
#: deployed, as distinct from a name never deployed at all.
LOCAL_EDIT: Final = "locally_edited_generated_skill"


class AdapterSyncError(Never4gaError):
    """A sync could not be planned or applied as asked."""


@dataclass(frozen=True, slots=True)
class CanonicalSkill:
    """One Skill as the vault holds it: a directory, read whole (core/04 section 20)."""

    name: str
    source_path: VaultPath
    files: Mapping[str, str]

    @property
    def content_hash(self) -> str:
        return tree_hash(self.files)


@dataclass(frozen=True, slots=True)
class ClientStatus:
    descriptor: ClientDescriptor
    installed: bool
    skills_directory: Path

    @property
    def client_id(self) -> str:
        return self.descriptor.client_id


@dataclass(frozen=True, slots=True)
class AdapterFinding:
    """Something `adapters doctor` wants a person to know."""

    code: str
    client_id: str
    name: str
    detail: str

    @property
    def is_actionable(self) -> bool:
        """Whether somebody has to decide something.

        Only a conflict: Never4gA will not resolve one either way. Everything
        else is put right by `sync --apply`.
        """
        return self.code == "collision"


#: An agent's id in the ownership manifest. The manifest once held Skills as
#: well, under bare names, so the prefix keeps an agent from being read as one.
_AGENT_PREFIX: Final = "agent:"


def _agent_id(name: str) -> str:
    return f"{_AGENT_PREFIX}{name}"


def _is_agent(capability: str) -> bool:
    return capability.startswith(_AGENT_PREFIX)


def _agent_name(capability: str) -> str:
    return capability.removeprefix(_AGENT_PREFIX)


#: Which plan actions are worth reporting, and as what. NOOP and PRESERVE are
#: the healthy cases and say nothing.
_FINDING_OF: Final = {
    SyncActionKind.CONFLICT: "collision",
    SyncActionKind.INSTALL: "not_deployed",
    SyncActionKind.UPDATE: "stale",
    SyncActionKind.REMOVE: "to_remove",
}


@dataclass(frozen=True, slots=True)
class SyncOutcome:
    """What applying a plan actually did."""

    action: SyncAction
    applied: bool
    detail: str = ""


@dataclass(frozen=True, slots=True)
class SkillCopy:
    """One Skill whose vault copy is missing or differs from the shared folder's."""

    name: str
    #: True when the vault has no copy of it yet.
    new: bool
    #: Files written into the vault copy.
    files: tuple[str, ...]
    #: Files the vault copy has and the Skill no longer does.
    removed: tuple[str, ...] = ()
    #: Files that are not text, which the vault copy leaves out.
    skipped: tuple[str, ...] = ()


def canonical_skills(files: VaultFileStore) -> tuple[CanonicalSkill, ...]:
    """Every Skill copy in `50_System/Skills/`, whole.

    A directory without a `SKILL.md` is not a Skill and is skipped:
    `50_System/Skills/` is a foreign-format island and a user may keep whatever
    they like in it.
    """
    prefix = tuple(SKILLS_DIRECTORY.split("/"))
    grouped: dict[str, dict[str, str]] = {}
    sources: dict[str, VaultPath] = {}

    for path in files.iter_paths():
        segments = path.segments
        if segments[: len(prefix)] != prefix or len(segments) <= len(prefix) + 1:
            continue
        name = segments[len(prefix)]
        relative = "/".join(segments[len(prefix) + 1 :])
        content = files.read_text(path)
        if content is None:
            continue
        grouped.setdefault(name, {})[relative] = content
        sources[name] = VaultPath((*prefix, name))

    return tuple(
        CanonicalSkill(name=name, source_path=sources[name], files=tree)
        for name, tree in sorted(grouped.items())
        if "SKILL.md" in tree
    )


@dataclass(frozen=True, slots=True)
class CanonicalAgent:
    """One agent definition as the vault holds it.

    A file, not a directory. `core/04` section 20 makes a Skill a directory
    because it may carry scripts and references; a subagent is one Markdown
    file with frontmatter, which is the client's layout and not a choice here.
    """

    name: str
    source_path: VaultPath
    text: str

    @property
    def content_hash(self) -> str:
        return tree_hash({self.filename: self.text})

    @property
    def filename(self) -> str:
        return f"{self.name}.md"


def canonical_agents(files: VaultFileStore) -> tuple[CanonicalAgent, ...]:
    """Every agent in `50_System/Agents/`.

    The root is reserved by `core/01` and seeded empty by `init`. Anything that
    is not a Markdown file is skipped rather than refused: the directory is a
    foreign-format island and a user may keep what they like in it.
    """
    prefix = tuple(AGENTS_DIRECTORY.split("/"))
    found: list[CanonicalAgent] = []
    for path in files.iter_paths():
        segments = path.segments
        if segments[: len(prefix)] != prefix or len(segments) != len(prefix) + 1:
            continue
        name = segments[-1]
        if not name.endswith(".md"):
            continue
        text = files.read_text(path)
        if text is None:
            continue
        found.append(CanonicalAgent(name=name.removesuffix(".md"), source_path=path, text=text))
    return tuple(sorted(found, key=lambda agent: agent.name))


class AdapterService:
    """Keeps the vault's Skill copies and the shipped Skills current, and deploys agents."""

    def __init__(
        self,
        descriptors: Sequence[ClientDescriptor],
        vault_files: VaultFileStore,
        deployments: DeploymentStore,
        client_files: ClientFileStore,
        *,
        home: Path,
        now: Clock = utc_now,
    ) -> None:
        self._descriptors = tuple(descriptors)
        self._vault_files = vault_files
        self._deployments = deployments
        self._client_files = client_files
        self._home = home
        self._now = now

    # -- what is out there ------------------------------------------------

    def clients(self) -> tuple[ClientStatus, ...]:
        return tuple(
            ClientStatus(
                descriptor=descriptor,
                installed=descriptor.is_installed(self._home),
                skills_directory=descriptor.global_skills_directory(self._home),
            )
            for descriptor in self._descriptors
        )

    def client(self, client_id: str) -> ClientStatus:
        """One client by id, or :class:`AdapterSyncError` naming the known ones."""
        return self._client(client_id)

    def _client(self, client_id: str) -> ClientStatus:
        for status in self.clients():
            if status.client_id == client_id:
                return status
        known = ", ".join(status.client_id for status in self.clients())
        raise AdapterSyncError(f"no descriptor for {client_id!r}; this machine knows {known}")

    @property
    def shared_skills_directory(self) -> Path:
        return self._home / SHARED_SKILLS_PATH.removeprefix("~/")

    # -- the shared Skills folder -----------------------------------------

    def shipped_skills(self) -> tuple[SkillStatus, ...]:
        """Every Skill this build ships, and where the shared folder's copy stands."""
        return tuple(
            skill_status(name, text, self._shared_text(name))
            for name, text in sorted(SKILLS.items())
        )

    def refresh_shipped(self, *, apply: bool, force: bool = False) -> tuple[SkillRefresh, ...]:
        """Write the shipped Skills that are missing or outdated into the shared folder.

        A copy somebody edited, or one that cannot be proven untouched, is left
        alone unless ``force`` says otherwise.
        """
        changes: list[SkillRefresh] = []
        for status in self.shipped_skills():
            if not would_change(status, force=force):
                continue
            if apply:
                self._client_files.write_file(
                    self.shared_skills_directory / status.name / "SKILL.md", SKILLS[status.name]
                )
            changes.append(SkillRefresh(status.name, status.state, apply, refresh_reason(status)))
        return tuple(changes)

    def pending_copies(self) -> tuple[SkillCopy, ...]:
        """Every Skill in the shared folder whose vault copy is missing or differs."""
        held = {
            skill.name: _copied_files(skill.files) for skill in canonical_skills(self._vault_files)
        }
        pending: list[SkillCopy] = []
        for name in self._shared_names():
            root = self.shared_skills_directory / name
            skipped = tuple(
                path for path in self._client_files.non_text_files(root) if _copied(path)
            )
            tree = {
                path: text
                for path, text in _copied_files(self._client_files.read_tree(root) or {}).items()
                if path not in skipped
            }
            vault = held.get(name)
            if vault == tree:
                continue
            pending.append(
                SkillCopy(
                    name=name,
                    new=vault is None,
                    files=tuple(
                        sorted(path for path in tree if (vault or {}).get(path) != tree[path])
                    ),
                    removed=tuple(sorted(set(vault or {}) - set(tree))),
                    skipped=skipped,
                )
            )
        return tuple(pending)

    def copy_skills(self) -> tuple[SkillCopy, ...]:
        """Bring the vault's copies up to date with the shared folder, and say what changed."""
        copies = self.pending_copies()
        for copy in copies:
            source = self.shared_skills_directory / copy.name
            tree = self._client_files.read_tree(source) or {}
            for relative in copy.files:
                path = VaultPath.parse(f"{SKILLS_DIRECTORY}/{copy.name}/{relative}")
                self._vault_files.ensure_directory(VaultPath(path.segments[:-1]))
                self._vault_files.write_text(path, tree[relative])
            for relative in copy.removed:
                self._vault_files.remove(
                    VaultPath.parse(f"{SKILLS_DIRECTORY}/{copy.name}/{relative}")
                )
        return copies

    def _shared_names(self) -> list[str]:
        """The Skills in the shared folder: each directory with a `SKILL.md` at its top."""
        root = self.shared_skills_directory
        if not self._client_files.exists(root):
            return []
        return [
            entry.name
            for entry in self._entries(root)
            if _copied(entry.name) and self._client_files.exists(entry / "SKILL.md")
        ]

    def _shared_text(self, name: str) -> str | None:
        path = self.shared_skills_directory / name / "SKILL.md"
        if not self._client_files.exists(path):
            return None
        return (self._client_files.read_tree(path) or {}).get("SKILL.md")

    # -- agents -----------------------------------------------------------

    def plan(self, client_id: str | None = None) -> tuple[SyncPlan, ...]:
        """What deploying agents would do. Writes nothing, ever."""
        agents = canonical_agents(self._vault_files)
        targets = (
            [self._client(client_id)]
            if client_id is not None
            else [status for status in self.clients() if status.installed]
        )
        return tuple(self._plan_one(status, agents) for status in targets if status.installed)

    def _plan_one(self, status: ClientStatus, agents: Sequence[CanonicalAgent]) -> SyncPlan:
        if not status.descriptor.takes_agents:
            return SyncPlan(client_id=status.client_id, actions=())
        discovered, edited = self._discover_agents(status)
        records = _agent_records_for(status.client_id, agents)
        deployed = {
            item.name
            for item in self._deployments.load()
            if item.client_id == status.client_id and _is_agent(item.name)
        }
        plan = plan_capability_sync(status.client_id, records, discovered, deployed)
        return SyncPlan(
            client_id=plan.client_id,
            actions=tuple(_relabel(action, edited) for action in plan.actions),
        )

    def _discover_agents(self, status: ClientStatus) -> tuple[list[DiscoveredCapability], set[str]]:
        """What is in the client's agents directory, and whose it is.

        The ownership manifest decides "ours". An agent whose bytes no longer
        match what was recorded deploying is reported as *not* ours, which is
        how `core/04` section 25 rule 4 becomes behaviour: an unmanaged file is
        one sync may never overwrite.
        """
        root = status.descriptor.global_agents_directory(self._home)
        recorded = {
            item.name: item
            for item in self._deployments.load()
            if item.client_id == status.client_id
        }
        found: list[DiscoveredCapability] = []
        edited: set[str] = set()
        if not self._client_files.exists(root):
            return found, edited
        for path in sorted(self._entries(root)):
            if path.is_dir() or not path.name.endswith(".md"):
                continue
            tree = self._client_files.read_tree(path.parent)
            text = (tree or {}).get(path.name)
            if text is None:
                continue
            name = _agent_id(path.name.removesuffix(".md"))
            actual = tree_hash({path.name: text})
            deployment = recorded.get(name)
            ours = deployment is not None and deployment.deployed_hash == actual
            if deployment is not None and not ours:
                edited.add(name)
            found.append(
                DiscoveredCapability(
                    client_id=status.client_id,
                    extension_class=ExtensionClass.SKILL,
                    name=name,
                    fingerprint=actual,
                    owner=NEVER4GA_OWNER if ours else None,
                    source_path=str(path),
                )
            )
        return found, edited

    def _entries(self, root: Path) -> list[Path]:
        listing = self._client_files.read_tree(root)
        if listing is None:
            return []
        # `read_tree` flattens, so the first segment of each key is an entry.
        return [root / name for name in sorted({key.split("/")[0] for key in listing})]

    # -- diagnosis --------------------------------------------------------

    def diagnose(self) -> tuple[AdapterFinding, ...]:
        """What is out of date, and what collided. Reports and writes nothing."""
        findings: list[AdapterFinding] = [
            AdapterFinding("not_copied", "", copy.name, "new" if copy.new else "changed")
            for copy in self.pending_copies()
        ]
        findings.extend(
            AdapterFinding("skill_is_outdated", "", status.name, refresh_reason(status))
            for status in self.shipped_skills()
            if status.state is SkillState.OUTDATED
        )
        agents: tuple[CanonicalAgent, ...] | None = None
        for status in self.clients():
            if not status.installed:
                findings.append(
                    AdapterFinding(
                        "client_not_installed",
                        status.client_id,
                        "",
                        f"{status.descriptor.title} is not installed on this machine",
                    )
                )
                continue
            if not status.descriptor.takes_agents:
                continue
            if agents is None:
                agents = canonical_agents(self._vault_files)
            for action in self._plan_one(status, agents).actions:
                finding = _FINDING_OF.get(action.kind)
                if finding is not None:
                    findings.append(
                        AdapterFinding(
                            finding, status.client_id, _agent_name(action.name), action.reason
                        )
                    )
        return tuple(findings)

    # -- application ------------------------------------------------------

    def apply(self, plans: Sequence[SyncPlan]) -> tuple[SyncOutcome, ...]:
        """Do what the agent plans said, and record what was done.

        Only INSTALL, UPDATE and REMOVE touch anything. A conflict is reported
        and left alone -- that is the whole point of it being a conflict.
        """
        agents = {agent.name: agent for agent in canonical_agents(self._vault_files)}
        manifest = {item.key: item for item in self._deployments.load()}
        outcomes = [
            self._apply_agent(action, self._client(plan.client_id), agents, manifest)
            for plan in plans
            for action in plan.actions
        ]
        self._deployments.save(tuple(manifest.values()))
        return tuple(outcomes)

    def _apply_agent(
        self,
        action: SyncAction,
        status: ClientStatus,
        agents: Mapping[str, CanonicalAgent],
        manifest: dict[tuple[str, str], Deployment],
    ) -> SyncOutcome:
        """One agent file. Everything that decides *whether* to write is upstream."""
        if not status.descriptor.takes_agents:
            return SyncOutcome(action, False, "this client has no agents directory")
        name = _agent_name(action.name)
        root = status.descriptor.global_agents_directory(self._home)
        key = (status.client_id, action.name)

        if action.kind in (SyncActionKind.INSTALL, SyncActionKind.UPDATE):
            agent = agents.get(name)
            if agent is None:
                return SyncOutcome(action, False, "no canonical source")
            # One file, never the folder: the folder is shared with every other
            # agent the client has, managed or not, and `core/09` section 11
            # forbids altering an unmanaged capability.
            self._client_files.write_file(root / agent.filename, agent.text)
            manifest[key] = Deployment(
                client_id=status.client_id,
                name=action.name,
                target=str(root / agent.filename),
                source_path=str(agent.source_path),
                source_hash=agent.content_hash,
                deployed_hash=agent.content_hash,
                mechanism=DeploymentMechanism.COPY,
                deployed_at=format_timestamp(self._now()),
                files=file_digests({agent.filename: agent.text}),
            )
            return SyncOutcome(action, True, str(root / agent.filename))

        if action.kind is SyncActionKind.REMOVE:
            recorded = manifest.get(key)
            present = self._client_files.read_tree(root) or {}
            filename = f"{name}.md"
            if filename not in present:
                manifest.pop(key, None)
                return SyncOutcome(action, True, "already gone")
            if (
                recorded is None
                or tree_hash({filename: present[filename]}) != recorded.deployed_hash
            ):
                return SyncOutcome(action, False, "retained -- edited since it was deployed")
            self._client_files.remove_tree(root / filename)
            manifest.pop(key, None)
            return SyncOutcome(action, True, str(root / filename))

        return SyncOutcome(action, False, action.reason)


def _copied(relative: str) -> bool:
    """Whether a file belongs in the vault copy: not hidden, not an interpreter cache."""
    parts = relative.split("/")
    return not any(part.startswith(".") or part == "__pycache__" for part in parts) and not (
        parts[-1].endswith((".pyc", ".pyo"))
    )


def _copied_files(tree: Mapping[str, str]) -> dict[str, str]:
    return {path: text for path, text in tree.items() if _copied(path)}


def _relabel(action: SyncAction, edited: set[str]) -> SyncAction:
    """Say which kind of conflict this is.

    `plan_sync` sees one fact -- the fingerprint does not match what we own --
    and calls it a collision with unmanaged configuration. When the manifest
    says we *did* deploy this name, the truth is narrower and more useful: the
    deployed copy was edited locally, and section 25 rule 4 forbids destroying
    it.
    """
    if action.kind in (SyncActionKind.CONFLICT, SyncActionKind.PRESERVE) and action.name in edited:
        return replace(action, reason=LOCAL_EDIT)
    return action


def _agent_records_for(
    client_id: str, agents: Sequence[CanonicalAgent]
) -> tuple[ExtensionRecord, ...]:
    """The canonical agents as registry records, enabled for this client.

    `ADAPTABLE` rather than `PORTABLE` (`core/09` section 19): the content is
    ordinary Markdown, but where it lands is client-specific. `PROVIDER_NATIVE`
    would be wrong the other way -- the planner records those and never
    deploys them.
    """
    return tuple(
        ExtensionRecord(
            capability_id=_agent_id(agent.name),
            extension_class=ExtensionClass.SKILL,
            title=agent.name,
            deployment_mode=DeploymentMode.MANAGED,
            portability=PortabilityLevel.ADAPTABLE,
            clients={client_id: ClientState.ENABLED},
            permissions=Permissions(read_only=True),
            ownership=OwnershipProof(owner=NEVER4GA_OWNER, content_hash=agent.content_hash),
            origin=str(agent.source_path),
        )
        for agent in agents
    )
