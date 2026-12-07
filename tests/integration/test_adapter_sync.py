"""The shared Skills folder, the vault's copies of it, and agents deployed to clients.

Against real files, with `HOME` pointed at the test's own directory by the
autouse fixture in `conftest.py`, so `~/.agents/skills` and a descriptor's
paths resolve inside `tmp_path` and a test can never write to the machine it
runs on.
"""

from __future__ import annotations

import re
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from never4ga.adapters.filesystem import (
    DeploymentFile,
    FileSystemClientFileStore,
    FileSystemMarkdownStore,
    FileSystemVaultFileStore,
)
from never4ga.client_descriptors import load_descriptors
from never4ga.domain.clients import ClientDescriptor
from never4ga.domain.extensions import SyncActionKind
from never4ga.services import VaultInitializer
from never4ga.services.adapters import (
    LOCAL_EDIT,
    AdapterService,
    canonical_agents,
    canonical_skills,
)
from never4ga.services.scaffold import SKILLS
from never4ga.services.skill_library import SkillState


def fixed_clock() -> datetime:
    return datetime(2026, 8, 25, 12, 0, 0, tzinfo=UTC)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    root = tmp_path / "home"
    root.mkdir(exist_ok=True)
    return root


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    root = tmp_path / "vault"
    root.mkdir()
    VaultInitializer(
        FileSystemVaultFileStore(root), FileSystemMarkdownStore(root), now=fixed_clock
    ).initialize("Test Vault")
    return root


def build(
    vault: Path, home: Path, tmp_path: Path, descriptors: list[ClientDescriptor] | None = None
) -> AdapterService:
    return AdapterService(
        descriptors if descriptors is not None else [probe_descriptor()],
        FileSystemVaultFileStore(vault),
        DeploymentFile(tmp_path / "state" / "deployments.json"),
        FileSystemClientFileStore(),
        home=home,
        now=fixed_clock,
    )


def probe_descriptor(**overrides: object) -> ClientDescriptor:
    fields: dict[str, object] = {
        "client_id": "probe",
        "title": "Probe",
        "global_skills_path": "~/.probe/skills",
        "global_agents_path": "~/.probe/agents",
        "detect_paths": ("~/.probe",),
    }
    fields.update(overrides)
    return ClientDescriptor(**fields)  # type: ignore[arg-type]


@pytest.fixture
def installed(home: Path) -> Path:
    """The probe client's agents folder; the client is installed, the folder not yet made."""
    (home / ".probe").mkdir()
    return home / ".probe" / "agents"


@pytest.fixture
def shared(home: Path) -> Path:
    return home / ".agents" / "skills"


def with_agent(vault: Path, name: str = "reviewer", text: str = "# Reviewer\n") -> Path:
    agents = vault / "50_System/Agents"
    agents.mkdir(parents=True, exist_ok=True)
    (agents / f"{name}.md").write_text(text, encoding="utf-8")
    return agents


def with_skill(shared: Path, name: str = "release-notes", **files: str) -> Path:
    skill = shared / name
    for relative, text in (files or {"SKILL.md": f"---\nname: {name}\n---\n# {name}\n"}).items():
        path = skill / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return skill


def manifest(tmp_path: Path) -> set[tuple[str, str]]:
    return {
        (item.client_id, item.name)
        for item in DeploymentFile(tmp_path / "state" / "deployments.json").load()
    }


class TestReadingTheVaultsSkillCopies:
    def test_the_eight_seeded_skills_are_found(self, vault: Path) -> None:
        skills = canonical_skills(FileSystemVaultFileStore(vault))
        assert [skill.name for skill in skills] == sorted(SKILLS)

    def test_a_skill_carries_its_whole_directory(self, vault: Path) -> None:
        (vault / "50_System/Skills/never4ga-doctor/references").mkdir(parents=True)
        (vault / "50_System/Skills/never4ga-doctor/references/codes.md").write_text(
            "# Finding codes\n", encoding="utf-8"
        )
        skills = {s.name: s for s in canonical_skills(FileSystemVaultFileStore(vault))}
        assert set(skills["never4ga-doctor"].files) == {"SKILL.md", "references/codes.md"}

    def test_a_directory_without_a_skill_file_is_not_a_skill(self, vault: Path) -> None:
        (vault / "50_System/Skills/notes").mkdir()
        (vault / "50_System/Skills/notes/thoughts.md").write_text("mine", encoding="utf-8")
        names = [s.name for s in canonical_skills(FileSystemVaultFileStore(vault))]
        assert "notes" not in names


class TestTheVaultKeepsACopyOfEverySharedSkill:
    """Every Skill in `~/.agents/skills` has a whole copy in `50_System/Skills/`."""

    def test_a_new_skill_is_pending_and_planning_writes_nothing(
        self, vault: Path, home: Path, tmp_path: Path, shared: Path
    ) -> None:
        with_skill(shared, **{"SKILL.md": "# Notes\n", "scripts/run.py": "print(1)\n"})
        (copy,) = build(vault, home, tmp_path).pending_copies()
        assert (copy.name, copy.new, copy.files) == (
            "release-notes",
            True,
            ("SKILL.md", "scripts/run.py"),
        )
        assert not (vault / "50_System/Skills/release-notes").exists()

    def test_copying_writes_every_file(
        self, vault: Path, home: Path, tmp_path: Path, shared: Path
    ) -> None:
        with_skill(shared, **{"SKILL.md": "# Notes\n", "scripts/run.py": "print(1)\n"})
        build(vault, home, tmp_path).copy_skills()
        copied = vault / "50_System/Skills/release-notes"
        assert (copied / "SKILL.md").read_text(encoding="utf-8") == "# Notes\n"
        assert (copied / "scripts/run.py").read_text(encoding="utf-8") == "print(1)\n"

    def test_a_second_copy_has_nothing_to_do(
        self, vault: Path, home: Path, tmp_path: Path, shared: Path
    ) -> None:
        with_skill(shared)
        service = build(vault, home, tmp_path)
        service.copy_skills()
        assert service.pending_copies() == ()

    def test_a_changed_skill_updates_its_copy(
        self, vault: Path, home: Path, tmp_path: Path, shared: Path
    ) -> None:
        skill = with_skill(shared, **{"SKILL.md": "# One\n", "notes.md": "same\n"})
        service = build(vault, home, tmp_path)
        service.copy_skills()
        (skill / "SKILL.md").write_text("# Two\n", encoding="utf-8")

        (copy,) = service.pending_copies()
        assert (copy.new, copy.files) == (False, ("SKILL.md",))
        service.copy_skills()
        assert (vault / "50_System/Skills/release-notes/SKILL.md").read_text() == "# Two\n"

    def test_the_folder_wins_over_an_edited_copy(
        self, vault: Path, home: Path, tmp_path: Path, shared: Path
    ) -> None:
        with_skill(shared, **{"SKILL.md": "# From the folder\n"})
        service = build(vault, home, tmp_path)
        service.copy_skills()
        copy = vault / "50_System/Skills/release-notes/SKILL.md"
        copy.write_text("# Edited in the vault\n", encoding="utf-8")

        service.copy_skills()
        assert copy.read_text(encoding="utf-8") == "# From the folder\n"

    def test_a_file_the_skill_dropped_leaves_the_copy(
        self, vault: Path, home: Path, tmp_path: Path, shared: Path
    ) -> None:
        skill = with_skill(shared, **{"SKILL.md": "# One\n", "old.md": "gone soon\n"})
        service = build(vault, home, tmp_path)
        service.copy_skills()
        (skill / "old.md").unlink()

        (copy,) = service.pending_copies()
        assert copy.removed == ("old.md",)
        service.copy_skills()
        assert not (vault / "50_System/Skills/release-notes/old.md").exists()

    def test_a_skill_removed_from_the_folder_stays_in_the_vault(
        self, vault: Path, home: Path, tmp_path: Path, shared: Path
    ) -> None:
        skill = with_skill(shared)
        service = build(vault, home, tmp_path)
        service.copy_skills()
        shutil.rmtree(skill)

        assert service.pending_copies() == ()
        service.copy_skills()
        assert (vault / "50_System/Skills/release-notes/SKILL.md").exists()

    def test_hidden_files_and_interpreter_caches_are_left_out(
        self, vault: Path, home: Path, tmp_path: Path, shared: Path
    ) -> None:
        with_skill(
            shared,
            **{
                "SKILL.md": "# Notes\n",
                ".git/config": "x\n",
                "scripts/__pycache__/run.cpython-314.pyc": "x\n",
                "scripts/run.pyc": "x\n",
            },
        )
        (copy,) = build(vault, home, tmp_path).pending_copies()
        assert copy.files == ("SKILL.md",)

    def test_a_file_that_is_not_text_is_left_out_and_named(
        self, vault: Path, home: Path, tmp_path: Path, shared: Path
    ) -> None:
        skill = with_skill(shared)
        (skill / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00binary")
        service = build(vault, home, tmp_path)
        (copy,) = service.pending_copies()
        assert copy.skipped == ("logo.png",)
        service.copy_skills()
        assert not (vault / "50_System/Skills/release-notes/logo.png").exists()
        assert service.pending_copies() == ()

    def test_a_directory_without_a_skill_file_is_not_copied(
        self, vault: Path, home: Path, tmp_path: Path, shared: Path
    ) -> None:
        (shared / "notes").mkdir(parents=True)
        (shared / "notes" / "thoughts.md").write_text("mine\n", encoding="utf-8")
        assert build(vault, home, tmp_path).pending_copies() == ()

    def test_no_shared_folder_means_nothing_to_copy(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        assert build(vault, home, tmp_path).pending_copies() == ()

    def test_a_skill_only_in_the_vault_is_never_written_to_the_folder(
        self, vault: Path, home: Path, tmp_path: Path, shared: Path
    ) -> None:
        with_skill(shared)
        build(vault, home, tmp_path).copy_skills()
        assert sorted(p.name for p in shared.iterdir()) == ["release-notes"]

    def test_nothing_is_recorded_about_who_wrote_a_skill(
        self, vault: Path, home: Path, tmp_path: Path, shared: Path
    ) -> None:
        with_skill(shared)
        build(vault, home, tmp_path).copy_skills()
        assert not (tmp_path / "state" / "deployments.json").exists()


class TestTheShippedSkillsLiveInTheSharedFolder:
    def _outdated(self, shared: Path, name: str = "never4ga-startup") -> Path:
        """A copy the product has moved on from: untouched, at an older version."""
        path = shared / name / "SKILL.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            re.sub(r'never4ga-version: "[^"]*"', 'never4ga-version: "0.0.1"', SKILLS[name]),
            encoding="utf-8",
        )
        return path

    def test_missing_ones_are_written_only_with_apply(
        self, vault: Path, home: Path, tmp_path: Path, shared: Path
    ) -> None:
        service = build(vault, home, tmp_path)
        planned = service.refresh_shipped(apply=False)
        assert {change.name for change in planned} == set(SKILLS)
        assert not shared.exists()

        service.refresh_shipped(apply=True)
        for name, text in SKILLS.items():
            assert (shared / name / "SKILL.md").read_text(encoding="utf-8") == text
        assert all(s.state is SkillState.CURRENT for s in service.shipped_skills())

    def test_an_outdated_one_is_refreshed(
        self, vault: Path, home: Path, tmp_path: Path, shared: Path
    ) -> None:
        path = self._outdated(shared)
        service = build(vault, home, tmp_path)
        assert {s.name: s.state for s in service.shipped_skills()}[
            "never4ga-startup"
        ] is SkillState.OUTDATED
        service.refresh_shipped(apply=True)
        assert path.read_text(encoding="utf-8") == SKILLS["never4ga-startup"]

    def test_an_edited_one_is_left_alone_without_force(
        self, vault: Path, home: Path, tmp_path: Path, shared: Path
    ) -> None:
        path = shared / "never4ga-startup" / "SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_text(SKILLS["never4ga-startup"] + "\nMy own line.\n", encoding="utf-8")
        service = build(vault, home, tmp_path)

        assert "never4ga-startup" not in {c.name for c in service.refresh_shipped(apply=True)}
        assert path.read_text(encoding="utf-8").endswith("My own line.\n")
        service.refresh_shipped(apply=True, force=True)
        assert path.read_text(encoding="utf-8") == SKILLS["never4ga-startup"]

    def test_an_outdated_one_is_reported_with_the_verb_that_fixes_it(
        self, vault: Path, home: Path, tmp_path: Path, shared: Path
    ) -> None:
        self._outdated(shared)
        findings = build(vault, home, tmp_path, []).diagnose()
        assert [(f.code, f.name) for f in findings if f.code == "skill_is_outdated"] == [
            ("skill_is_outdated", "never4ga-startup")
        ]

    def test_a_pending_copy_is_reported(
        self, vault: Path, home: Path, tmp_path: Path, shared: Path
    ) -> None:
        with_skill(shared)
        findings = build(vault, home, tmp_path, []).diagnose()
        assert [(f.code, f.name, f.detail) for f in findings if f.code == "not_copied"] == [
            ("not_copied", "release-notes", "new")
        ]
        assert not any(f.is_actionable for f in findings)


class TestDetection:
    def test_an_absent_client_is_not_planned_for(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        assert build(vault, home, tmp_path).plan() == ()

    def test_an_installed_client_is(
        self, vault: Path, home: Path, tmp_path: Path, installed: Path
    ) -> None:
        assert len(build(vault, home, tmp_path).plan()) == 1

    def test_syncing_never_creates_the_directory_it_detects_on(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        # Otherwise Never4gA installs the evidence that the client is there.
        with_agent(vault)
        service = build(vault, home, tmp_path)
        service.apply(service.plan())
        assert not (home / ".probe").exists()


class TestAgentsAreDeployedAsFiles:
    def test_planning_writes_nothing(
        self, vault: Path, home: Path, tmp_path: Path, installed: Path
    ) -> None:
        with_agent(vault)
        plans = build(vault, home, tmp_path).plan()
        assert [action.kind for action in plans[0].actions] == [SyncActionKind.INSTALL]
        assert not installed.exists()
        assert not (tmp_path / "state" / "deployments.json").exists()

    def test_an_agent_is_deployed_as_a_file(
        self, vault: Path, home: Path, tmp_path: Path, installed: Path
    ) -> None:
        with_agent(vault)
        service = build(vault, home, tmp_path)
        service.apply(service.plan())
        assert (installed / "reviewer.md").read_text(encoding="utf-8") == "# Reviewer\n"
        assert manifest(tmp_path) == {("probe", "agent:reviewer")}

    def test_a_client_with_no_agents_path_receives_none(
        self, vault: Path, home: Path, tmp_path: Path, installed: Path
    ) -> None:
        """Not a gap: a client without a subagent format is described, not worked around."""
        with_agent(vault)
        service = build(vault, home, tmp_path, [probe_descriptor(global_agents_path=None)])
        assert [plan.actions for plan in service.plan()] == [()]
        service.apply(service.plan())
        assert not installed.exists()

    def test_a_second_sync_changes_nothing(
        self, vault: Path, home: Path, tmp_path: Path, installed: Path
    ) -> None:
        with_agent(vault)
        service = build(vault, home, tmp_path)
        service.apply(service.plan())
        kinds = {action.kind for plan in service.plan() for action in plan.actions}
        assert kinds == {SyncActionKind.NOOP}

    def test_a_changed_agent_is_redeployed(
        self, vault: Path, home: Path, tmp_path: Path, installed: Path
    ) -> None:
        agents = with_agent(vault)
        service = build(vault, home, tmp_path)
        service.apply(service.plan())
        (agents / "reviewer.md").write_text("# Revised\n", encoding="utf-8")

        service = build(vault, home, tmp_path)
        service.apply(service.plan())
        assert (installed / "reviewer.md").read_text(encoding="utf-8") == "# Revised\n"

    def test_an_edited_agent_in_the_client_is_not_overwritten(
        self, vault: Path, home: Path, tmp_path: Path, installed: Path
    ) -> None:
        """`core/04` section 25 rule 4: never destroy an edit silently."""
        with_agent(vault)
        service = build(vault, home, tmp_path)
        service.apply(service.plan())
        (installed / "reviewer.md").write_text("mine now\n", encoding="utf-8")

        service = build(vault, home, tmp_path)
        outcomes = service.apply(service.plan())
        assert (installed / "reviewer.md").read_text(encoding="utf-8") == "mine now\n"
        assert [(o.action.kind, o.action.reason) for o in outcomes] == [
            (SyncActionKind.CONFLICT, LOCAL_EDIT)
        ]

    def test_an_unmanaged_agent_of_the_same_name_is_a_conflict(
        self, vault: Path, home: Path, tmp_path: Path, installed: Path
    ) -> None:
        """`core/09` section 11: detect a conflicting name, refuse a silent overwrite."""
        installed.mkdir(parents=True)
        (installed / "reviewer.md").write_text("theirs\n", encoding="utf-8")
        with_agent(vault)
        service = build(vault, home, tmp_path)
        outcomes = service.apply(service.plan())
        assert [o.action.kind for o in outcomes] == [SyncActionKind.CONFLICT]
        assert (installed / "reviewer.md").read_text(encoding="utf-8") == "theirs\n"
        assert any(f.is_actionable for f in service.diagnose())

    def test_an_unmanaged_agent_is_left_alone(
        self, vault: Path, home: Path, tmp_path: Path, installed: Path
    ) -> None:
        installed.mkdir(parents=True)
        (installed / "theirs.md").write_text("theirs\n", encoding="utf-8")
        with_agent(vault)
        service = build(vault, home, tmp_path)
        service.apply(service.plan())
        assert (installed / "theirs.md").read_text(encoding="utf-8") == "theirs\n"

    def test_a_non_markdown_file_is_not_an_agent(self, vault: Path) -> None:
        """The island may hold whatever a user keeps there."""
        agents = with_agent(vault)
        (agents / "notes.txt").write_text("scratch\n", encoding="utf-8")
        found = canonical_agents(FileSystemVaultFileStore(vault))
        assert [agent.name for agent in found] == ["reviewer"]

    def test_the_shipped_descriptors_agree_on_who_takes_agents(self) -> None:
        """Exactly one measured client declares a place for them."""
        taking = [d.client_id for d in load_descriptors() if d.takes_agents]
        assert len(taking) == 1, taking


class TestAFourthClientTouchesNoEngineCode:
    """A new client needs a descriptor file and no engine change."""

    def test_a_client_described_only_in_a_toml_file_receives_the_agents(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        integrations = vault / "50_System" / "Integrations"
        integrations.mkdir(parents=True, exist_ok=True)
        (integrations / "fictional.toml").write_text(
            'client_id = "fictional"\n'
            'title = "A Client That Does Not Exist"\n'
            'global_skills_path = "~/.fictional/agent-skills"\n'
            'global_agents_path = "~/.fictional/agents"\n'
            'detect_paths = ["~/.fictional"]\n'
            'measured_on = "2026-08-25"\n',
            encoding="utf-8",
        )
        (home / ".fictional").mkdir()
        with_agent(vault)

        service = build(vault, home, tmp_path, list(load_descriptors(integrations)))
        service.apply(service.plan("fictional"))
        assert (home / ".fictional" / "agents" / "reviewer.md").is_file()

    def test_the_engine_names_no_client(self) -> None:
        source = (
            Path(__file__).parents[2] / "src" / "never4ga" / "services" / "adapters.py"
        ).read_text(encoding="utf-8")
        for client in ("claude", "codex", "antigravity", "gemini", "cursor"):
            assert client not in source.casefold(), client


class TestAnAgentRemovedFromTheVaultLeavesTheClients:
    """`core/04` section 25 rule 6: only copies proven to be Never4gA's are removed."""

    def _deployed_then_removed(self, vault: Path, home: Path, tmp_path: Path) -> AdapterService:
        agents = with_agent(vault)
        with_agent(vault, "keeper", "# Keeper\n")
        service = build(vault, home, tmp_path)
        service.apply(service.plan())
        (agents / "reviewer.md").unlink()
        return build(vault, home, tmp_path)

    def _actions(self, service: AdapterService) -> list[tuple[SyncActionKind, str]]:
        return [
            (action.kind, action.reason)
            for plan in service.plan()
            for action in plan.actions
            if action.name == "agent:reviewer"
        ]

    def test_the_removal_is_planned_and_planning_removes_nothing(
        self, vault: Path, home: Path, tmp_path: Path, installed: Path
    ) -> None:
        service = self._deployed_then_removed(vault, home, tmp_path)
        assert self._actions(service) == [(SyncActionKind.REMOVE, "removed_from_vault")]
        assert (installed / "reviewer.md").exists()

    def test_applying_removes_the_copy_and_its_record(
        self, vault: Path, home: Path, tmp_path: Path, installed: Path
    ) -> None:
        service = self._deployed_then_removed(vault, home, tmp_path)
        service.apply(service.plan())
        assert sorted(p.name for p in installed.iterdir()) == ["keeper.md"]
        assert manifest(tmp_path) == {("probe", "agent:keeper")}

    def test_an_edited_copy_is_retained_and_reported_as_an_edit(
        self, vault: Path, home: Path, tmp_path: Path, installed: Path
    ) -> None:
        service = self._deployed_then_removed(vault, home, tmp_path)
        (installed / "reviewer.md").write_text("my own version\n", encoding="utf-8")
        assert self._actions(service) == [(SyncActionKind.PRESERVE, LOCAL_EDIT)]
        service.apply(service.plan())
        assert (installed / "reviewer.md").read_text(encoding="utf-8") == "my own version\n"

    def test_a_copy_never_recorded_is_untouched(
        self, vault: Path, home: Path, tmp_path: Path, installed: Path
    ) -> None:
        service = self._deployed_then_removed(vault, home, tmp_path)
        (installed / "theirs.md").write_text("theirs\n", encoding="utf-8")
        service.apply(service.plan())
        assert (installed / "theirs.md").read_text(encoding="utf-8") == "theirs\n"

    def test_a_copy_already_gone_has_its_record_dropped(
        self, vault: Path, home: Path, tmp_path: Path, installed: Path
    ) -> None:
        service = self._deployed_then_removed(vault, home, tmp_path)
        (installed / "reviewer.md").unlink()
        outcomes = service.apply(service.plan())
        (outcome,) = [o for o in outcomes if o.action.name == "agent:reviewer"]
        assert outcome.applied
        assert ("probe", "agent:reviewer") not in manifest(tmp_path)


class TestAnAgentIsWrittenAndRemovedAsOneFile:
    """An agent is one file in a folder the client shares with its own.

    Deploying or removing one touches that file and nothing else: the folder
    stays when its last managed agent goes, and a file beside the agents that
    is not text keeps its bytes (`core/09` section 11).
    """

    _BYTES = b"\x89PNG\r\n\x1a\n\x00\x00binary"

    def _setup(self, vault: Path, installed: Path) -> Path:
        agents = with_agent(vault)
        installed.mkdir(parents=True)
        (installed / "picture.png").write_bytes(self._BYTES)
        return agents

    def test_deploying_an_agent_leaves_a_binary_file_beside_it_intact(
        self, vault: Path, home: Path, tmp_path: Path, installed: Path
    ) -> None:
        self._setup(vault, installed)
        service = build(vault, home, tmp_path)
        service.apply(service.plan())
        assert (installed / "reviewer.md").exists()
        assert (installed / "picture.png").read_bytes() == self._BYTES

    def test_removing_an_agent_leaves_a_binary_file_beside_it_intact(
        self, vault: Path, home: Path, tmp_path: Path, installed: Path
    ) -> None:
        agents = self._setup(vault, installed)
        service = build(vault, home, tmp_path)
        service.apply(service.plan())
        (agents / "reviewer.md").unlink()

        service = build(vault, home, tmp_path)
        service.apply(service.plan())
        assert not (installed / "reviewer.md").exists()
        assert (installed / "picture.png").read_bytes() == self._BYTES

    def test_removing_the_last_agent_keeps_the_folder(
        self, vault: Path, home: Path, tmp_path: Path, installed: Path
    ) -> None:
        agents = self._setup(vault, installed)
        (installed / "picture.png").unlink()
        service = build(vault, home, tmp_path)
        service.apply(service.plan())
        (agents / "reviewer.md").unlink()

        service = build(vault, home, tmp_path)
        service.apply(service.plan())
        assert installed.is_dir()
        assert list(installed.iterdir()) == []
