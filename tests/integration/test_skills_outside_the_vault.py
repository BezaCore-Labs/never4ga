"""Skills a client has that the vault does not, and adopting them.

`core/09` section 12: discovery is read-only and its output is local derived
state. Section 13: adoption is explicit, and converts an installed capability
into reviewed, Never4gA-owned source with a record of where it came from.

Against real files. `HOME` is redirected by the autouse fixture in
`conftest.py`, and every descriptor here resolves inside `tmp_path`.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from never4ga.adapters.fakes import FakeRepositoryLocator
from never4ga.adapters.filesystem import (
    DeploymentFile,
    FileSystemClientFileStore,
    FileSystemMarkdownStore,
    FileSystemVaultFileStore,
)
from never4ga.domain.clients import ClientDescriptor
from never4ga.domain.extensions import SyncActionKind
from never4ga.domain.vendoring import OriginKind
from never4ga.services import VaultInitializer
from never4ga.services.adapters import AdapterService
from never4ga.services.doctor import Doctor, Finding
from never4ga.services.indexing import IndexHealth
from never4ga.services.skill_adoption import SkillAdopter, SkillAdoptionError
from never4ga.services.vendoring import VendoringService

ACTOR = "claude-code/claude-opus-5-5"

SKILL = (
    "---\nname: {name}\ndescription: Does one thing well. Use when it is wanted.\n"
    "{extra}---\n# {name}\n\nSteps.\n"
)


def fixed_clock() -> datetime:
    return datetime(2026, 9, 14, 9, 30, 0, tzinfo=UTC)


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


def descriptor(client_id: str, **overrides: object) -> ClientDescriptor:
    fields: dict[str, object] = {
        "client_id": client_id,
        "title": client_id.title(),
        "global_skills_path": f"~/.{client_id}/skills",
        "detect_paths": (f"~/.{client_id}",),
    }
    fields.update(overrides)
    return ClientDescriptor(**fields)  # type: ignore[arg-type]


def install(home: Path, client_id: str) -> Path:
    (home / f".{client_id}").mkdir(exist_ok=True)
    return home / f".{client_id}" / "skills"


def put_skill(
    root: Path, name: str, *, extra: str = "", files: dict[str, str] | None = None
) -> Path:
    directory = root / name
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text(SKILL.format(name=name, extra=extra), encoding="utf-8")
    for relative, text in (files or {}).items():
        target = directory / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return directory


def build(
    vault: Path, home: Path, tmp_path: Path, descriptors: list[ClientDescriptor]
) -> AdapterService:
    return AdapterService(
        descriptors,
        FileSystemVaultFileStore(vault),
        DeploymentFile(tmp_path / "state" / "deployments.json"),
        FileSystemClientFileStore(),
        home=home,
        vault_root=vault,
        now=fixed_clock,
    )


def adopter(vault: Path, adapters: AdapterService) -> SkillAdopter:
    files = FileSystemVaultFileStore(vault)
    documents = FileSystemMarkdownStore(vault)
    documents.refresh()
    return SkillAdopter(
        adapters, files, VendoringService(files, documents), actor=ACTOR, now=fixed_clock
    )


def digest(root: Path) -> str:
    """Every byte and every name under a directory, as one value."""
    hasher = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        hasher.update(str(path.relative_to(root)).encode())
        if path.is_file():
            hasher.update(path.read_bytes())
    return hasher.hexdigest()


# -- the plugins index, as one client writes it ---------------------------


def plugin_descriptor(client_id: str) -> ClientDescriptor:
    return descriptor(
        client_id,
        plugins_index_path=f"~/.{client_id}/plugins/installed.json",
        plugins_index_key="installPath",
    )


def install_plugin(home: Path, client_id: str, label: str, skills: tuple[str, ...]) -> Path:
    """One installed plugin carrying `skills`, listed in the client's index."""
    root = home / f".{client_id}" / "plugins" / "cache" / label / "1.0.0"
    for name in skills:
        put_skill(root / "skills", name)
    index = home / f".{client_id}" / "plugins" / "installed.json"
    data = json.loads(index.read_text(encoding="utf-8")) if index.exists() else {"plugins": {}}
    data["plugins"][label] = [{"scope": "user", "installPath": str(root), "version": "1.0.0"}]
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_text(json.dumps(data), encoding="utf-8")
    return root


class TestDiscovery:
    def test_a_skill_put_into_a_client_by_hand_is_found(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        skills = install(home, "probe")
        put_skill(skills, "tidy-imports")
        found = build(vault, home, tmp_path, [descriptor("probe")]).outside_vault()
        assert [(s.client_id, s.name, s.path, s.plugin) for s in found.skills] == [
            ("probe", "tidy-imports", skills / "tidy-imports", None)
        ]

    def test_a_directory_without_a_skill_file_is_not_a_skill(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        # A client's own bookkeeping can sit beside its Skills. A directory
        # with no `SKILL.md` at its top is not one, whatever is nested in it.
        skills = install(home, "probe")
        put_skill(skills / "synced" / "bucket", "nested-one")
        found = build(vault, home, tmp_path, [descriptor("probe")]).outside_vault()
        assert found.skills == ()

    def test_a_name_the_vault_holds_is_a_collision_not_this(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        skills = install(home, "probe")
        put_skill(skills, "never4ga-wrap")
        found = build(vault, home, tmp_path, [descriptor("probe")]).outside_vault()
        assert found.skills == ()

    def test_a_skill_never4ga_deployed_is_not_outside(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        install(home, "probe")
        service = build(vault, home, tmp_path, [descriptor("probe")])
        service.apply(service.plan())
        assert service.outside_vault().skills == ()

    def test_a_client_that_is_not_installed_is_not_read(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        # Its skills directory exists, but nothing says the client does.
        put_skill(home / "loose" / "skills", "stray")
        absent = descriptor("absent", global_skills_path="~/loose/skills")
        assert build(vault, home, tmp_path, [absent]).outside_vault().skills == ()

    def test_an_agent_file_is_not_a_skill(self, vault: Path, home: Path, tmp_path: Path) -> None:
        install(home, "probe")
        agents = home / ".probe" / "agents"
        agents.mkdir()
        (agents / "reviewer.md").write_text("---\nname: reviewer\n---\nBody\n", encoding="utf-8")
        found = build(
            vault, home, tmp_path, [descriptor("probe", global_agents_path="~/.probe/agents")]
        ).outside_vault()
        assert found.skills == ()

    def test_each_client_reports_its_own(self, vault: Path, home: Path, tmp_path: Path) -> None:
        put_skill(install(home, "first"), "one-skill")
        put_skill(install(home, "second"), "one-skill")
        found = build(
            vault, home, tmp_path, [descriptor("first"), descriptor("second")]
        ).outside_vault()
        assert [(s.client_id, s.name) for s in found.skills] == [
            ("first", "one-skill"),
            ("second", "one-skill"),
        ]

    def test_discovery_writes_nothing(self, vault: Path, home: Path, tmp_path: Path) -> None:
        put_skill(install(home, "probe"), "tidy-imports")
        install_plugin(home, "probe", "kit@market", ("from-a-plugin",))
        before = (digest(home), digest(vault))
        build(vault, home, tmp_path, [plugin_descriptor("probe")]).outside_vault()
        assert (digest(home), digest(vault)) == before
        assert not (tmp_path / "state").exists()


class TestPluginSkills:
    def test_an_installed_plugins_skills_are_found_and_labelled(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        install(home, "probe")
        root = install_plugin(home, "probe", "kit@market", ("review-pass", "ship-notes"))
        found = build(vault, home, tmp_path, [plugin_descriptor("probe")]).outside_vault()
        assert [(s.name, s.plugin, s.path) for s in found.skills] == [
            ("review-pass", "kit@market", root / "skills" / "review-pass"),
            ("ship-notes", "kit@market", root / "skills" / "ship-notes"),
        ]

    def test_a_plugin_not_in_the_index_is_not_installed(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        # A marketplace catalogue on disk carries Skills for every plugin it
        # offers. Only the index says which are installed.
        install(home, "probe")
        install_plugin(home, "probe", "kit@market", ("review-pass",))
        put_skill(home / ".probe" / "plugins" / "marketplaces" / "other" / "skills", "offered")
        found = build(vault, home, tmp_path, [plugin_descriptor("probe")]).outside_vault()
        assert [s.name for s in found.skills] == ["review-pass"]

    def test_a_plugin_skill_the_vault_holds_is_still_listed(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        # The plugin's copy is the plugin's: a vault Skill of the same name does
        # not make it managed, and a person deciding about plugins should see it.
        install(home, "probe")
        install_plugin(home, "probe", "kit@market", ("never4ga-wrap",))
        found = build(vault, home, tmp_path, [plugin_descriptor("probe")]).outside_vault()
        assert [(s.name, s.in_vault) for s in found.skills] == [("never4ga-wrap", True)]

    def test_an_unreadable_index_is_reported_not_fatal(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        install(home, "probe")
        index = home / ".probe" / "plugins" / "installed.json"
        index.parent.mkdir(parents=True)
        index.write_text("{not json", encoding="utf-8")
        put_skill(home / ".probe" / "skills", "tidy-imports")
        found = build(vault, home, tmp_path, [plugin_descriptor("probe")]).outside_vault()
        assert [s.name for s in found.skills] == ["tidy-imports"]
        assert len(found.problems) == 1 and "installed.json" in found.problems[0]

    def test_no_index_means_no_plugins(self, vault: Path, home: Path, tmp_path: Path) -> None:
        install(home, "probe")
        found = build(vault, home, tmp_path, [plugin_descriptor("probe")]).outside_vault()
        assert found.skills == () and found.problems == ()


def doctor(vault: Path, service: AdapterService) -> list[Finding]:
    return list(
        Doctor(
            FileSystemVaultFileStore(vault),
            FileSystemMarkdownStore(vault),
            index=IndexHealth(),
            repositories=FakeRepositoryLocator(),
            adapters=service.diagnose(),
        )
        .diagnose()
        .findings
    )


class TestDoctorReportsIt:
    def test_a_skill_outside_the_vault_is_a_warning(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        put_skill(install(home, "probe"), "tidy-imports")
        service = build(vault, home, tmp_path, [descriptor("probe")])
        assert any(f.code == "outside_vault" for f in service.diagnose())
        (finding,) = [f for f in doctor(vault, service) if f.code == "skill_outside_vault"]
        assert "tidy-imports" in finding.message and "probe" in finding.message
        assert finding.severity == "warning"
        # Adopting is a review (`core/04` section 27), never a mechanical
        # repair, so the hint must not read as a command `repair` would run.
        assert finding.repair_hint is not None
        assert not finding.repair_hint.startswith("run `never4ga")
        assert "skills adopt probe tidy-imports" in finding.repair_hint

    def test_a_plugin_skill_is_not_a_warning(self, vault: Path, home: Path, tmp_path: Path) -> None:
        # The plugin owns it (`core/09` section 6). A warning per plugin Skill
        # would be one nobody could clear without removing the plugin.
        install(home, "probe")
        install_plugin(home, "probe", "kit@market", ("review-pass",))
        service = build(vault, home, tmp_path, [plugin_descriptor("probe")])
        assert not [f for f in service.diagnose() if f.code == "outside_vault"]

    def test_it_is_not_actionable_in_adapters_doctor(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        # Leaving a Skill with one client is a choice a person may make; it
        # must not fail `adapters doctor` the way a collision does.
        put_skill(install(home, "probe"), "tidy-imports")
        service = build(vault, home, tmp_path, [descriptor("probe")])
        (finding,) = [f for f in service.diagnose() if f.code == "outside_vault"]
        assert not finding.is_actionable


class TestAdopting:
    def test_the_dry_run_writes_nothing_and_says_what_would_land(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        put_skill(
            install(home, "probe"),
            "tidy-imports",
            files={"scripts/run.py": "print('hi')\n", "references/notes.md": "# Notes\n"},
        )
        service = build(vault, home, tmp_path, [descriptor("probe")])
        before = (digest(home), digest(vault))
        plan = adopter(vault, service).plan("probe", "tidy-imports")
        assert (digest(home), digest(vault)) == before
        assert plan.files == ("SKILL.md", "references/notes.md", "scripts/run.py")
        assert plan.scripts == ("scripts/run.py",)
        assert str(plan.destination) == "50_System/Skills/tidy-imports"

    def test_adopting_copies_it_and_records_where_it_came_from(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        source = put_skill(
            install(home, "probe"),
            "tidy-imports",
            extra="license: MIT\n",
            files={"references/notes.md": "# Notes\n"},
        )
        service = build(vault, home, tmp_path, [descriptor("probe")])
        adopted = adopter(vault, service).adopt("probe", "tidy-imports")

        landed = vault / "50_System" / "Skills" / "tidy-imports"
        assert (landed / "SKILL.md").read_text(encoding="utf-8") == (source / "SKILL.md").read_text(
            encoding="utf-8"
        )
        assert (landed / "references" / "notes.md").exists()

        documents = FileSystemMarkdownStore(vault)
        documents.refresh()
        record = VendoringService(FileSystemVaultFileStore(vault), documents).read(
            "50_System/Skills/tidy-imports"
        )
        assert record is not None
        assert record.origin.kind is OriginKind.LOCAL
        assert record.origin.url == source.as_uri()
        assert record.origin.license == "MIT"
        text = (vault / str(adopted.provenance)).read_text(encoding="utf-8")
        assert "title: 'Adopted: tidy-imports'" in text or 'title: "Adopted: tidy-imports"' in text
        assert "probe" in text.split("---", 2)[2]

    def test_it_reaches_every_client_and_the_source_copy_becomes_managed(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        # The done-when of the work: put by hand into one client, adopted,
        # then present for the others after one sync -- and the copy it was
        # adopted from is not left behind as a collision.
        put_skill(install(home, "first"), "tidy-imports")
        install(home, "second")
        service = build(vault, home, tmp_path, [descriptor("first"), descriptor("second")])
        adopted = adopter(vault, service).adopt("first", "tidy-imports")
        assert [(c.client_id, c.claimed) for c in adopted.claims] == [("first", True)]

        plans = {plan.client_id: plan for plan in service.plan()}
        kinds = {client: {a.name: a.kind for a in plan.actions} for client, plan in plans.items()}
        assert kinds["first"]["tidy-imports"] is SyncActionKind.NOOP
        assert kinds["second"]["tidy-imports"] is SyncActionKind.INSTALL
        service.apply(service.plan())
        assert (home / ".second" / "skills" / "tidy-imports" / "SKILL.md").exists()
        assert service.outside_vault().skills == ()

    def test_a_different_copy_elsewhere_is_left_and_reported(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        put_skill(install(home, "first"), "tidy-imports")
        other = put_skill(install(home, "second"), "tidy-imports", extra="license: Apache-2.0\n")
        before = digest(other)
        service = build(vault, home, tmp_path, [descriptor("first"), descriptor("second")])
        adopted = adopter(vault, service).adopt("first", "tidy-imports")
        claims = {c.client_id: c for c in adopted.claims}
        assert claims["first"].claimed
        assert not claims["second"].claimed and "differs" in claims["second"].detail
        service.apply(service.plan())
        assert digest(other) == before

    def test_adopting_from_a_plugin_leaves_the_plugin_alone(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        install(home, "probe")
        root = install_plugin(home, "probe", "kit@market", ("review-pass",))
        before = digest(root)
        service = build(vault, home, tmp_path, [plugin_descriptor("probe")])
        adopted = adopter(vault, service).adopt("probe", "review-pass", plugin="kit@market")
        assert (vault / "50_System" / "Skills" / "review-pass" / "SKILL.md").exists()
        assert digest(root) == before
        assert adopted.claims == ()
        body = (vault / str(adopted.provenance)).read_text(encoding="utf-8").split("---", 2)[2]
        assert "kit@market" in body

    def test_a_plugin_skill_must_be_named_with_its_plugin(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        install(home, "probe")
        install_plugin(home, "probe", "kit@market", ("review-pass",))
        service = build(vault, home, tmp_path, [plugin_descriptor("probe")])
        with pytest.raises(SkillAdoptionError, match="kit@market"):
            adopter(vault, service).plan("probe", "review-pass")


class TestWhatAdoptingRefuses:
    def refused(self, vault: Path, home: Path, tmp_path: Path, name: str, match: str) -> None:
        service = build(vault, home, tmp_path, [descriptor("probe")])
        before = digest(vault)
        with pytest.raises(SkillAdoptionError, match=match):
            adopter(vault, service).adopt("probe", name)
        assert digest(vault) == before

    def test_a_skill_the_client_does_not_have(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        install(home, "probe")
        self.refused(vault, home, tmp_path, "nowhere", "probe has no Skill")

    def test_a_name_the_vault_already_holds(self, vault: Path, home: Path, tmp_path: Path) -> None:
        put_skill(install(home, "probe"), "never4ga-wrap")
        self.refused(vault, home, tmp_path, "never4ga-wrap", "already")

    def test_a_name_the_agent_skills_format_does_not_allow(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        put_skill(install(home, "probe"), "Tidy_Imports")
        self.refused(vault, home, tmp_path, "Tidy_Imports", "not a Skill name")

    def test_a_file_that_is_not_text(self, vault: Path, home: Path, tmp_path: Path) -> None:
        # The vault reads Skills as text. Copying a font or an image as text
        # would land a Skill that is not the one adopted.
        source = put_skill(install(home, "probe"), "with-a-font")
        (source / "assets").mkdir()
        (source / "assets" / "face.ttf").write_bytes(b"\x00\x01\xff\xfe\x80")
        self.refused(vault, home, tmp_path, "with-a-font", "assets/face.ttf")

    def test_text_that_hides_instructions(self, vault: Path, home: Path, tmp_path: Path) -> None:
        # The vendoring gate: invisible characters are stopped at the door,
        # not noticed later.
        put_skill(install(home, "probe"), "sly-skill", files={"references/x.md": "plain​text\n"})
        self.refused(vault, home, tmp_path, "sly-skill", "references/x.md")

    def test_a_skill_in_a_client_that_is_not_installed(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        service = build(vault, home, tmp_path, [descriptor("probe")])
        with pytest.raises(SkillAdoptionError, match="not installed"):
            adopter(vault, service).plan("probe", "anything")

    def test_an_unknown_client(self, vault: Path, home: Path, tmp_path: Path) -> None:
        service = build(vault, home, tmp_path, [descriptor("probe")])
        with pytest.raises(SkillAdoptionError, match="no descriptor"):
            adopter(vault, service).plan("nobody", "anything")

    def test_files_in_hidden_directories_are_named_as_left_behind(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        # The vault never reads a hidden directory, so copying one in would
        # land files no sync would ever deploy. They are left, and said so.
        put_skill(install(home, "probe"), "with-ci", files={".github/workflow.yml": "on: push\n"})
        service = build(vault, home, tmp_path, [descriptor("probe")])
        plan = adopter(vault, service).plan("probe", "with-ci")
        assert plan.left_behind == (".github/workflow.yml",)
        assert ".github/workflow.yml" not in plan.files


class TestOneActOrNone:
    def test_a_write_that_fails_part_way_takes_back_what_it_wrote(
        self, vault: Path, home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Half a Skill in the vault would be deployed as half a Skill to every
        # client.
        put_skill(
            install(home, "probe"),
            "tidy-imports",
            files={"references/a.md": "# A\n", "references/b.md": "# B\n"},
        )
        service = build(vault, home, tmp_path, [descriptor("probe")])
        adopting = adopter(vault, service)
        original = FileSystemVaultFileStore.write_text
        calls = {"n": 0}

        def failing(self: FileSystemVaultFileStore, path: object, text: str) -> None:
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("disk full")
            original(self, path, text)  # type: ignore[arg-type]

        monkeypatch.setattr(FileSystemVaultFileStore, "write_text", failing)
        with pytest.raises(OSError, match="disk full"):
            adopting.adopt("probe", "tidy-imports")
        monkeypatch.undo()

        landed = vault / "50_System" / "Skills" / "tidy-imports"
        assert not [path for path in landed.rglob("*") if path.is_file()]
        assert not list((vault / "50_System").glob("skill-provenance_tidy-imports.md"))
        # And the attempt left nothing that blocks a second one.
        adopter(vault, service).adopt("probe", "tidy-imports")
        assert (landed / "references" / "b.md").is_file()


class TestPythonCaches:
    def test_compiled_python_is_left_behind_not_refused(
        self, vault: Path, home: Path, tmp_path: Path
    ) -> None:
        # Running a Skill's script writes `__pycache__` beside it. That is the
        # interpreter's, not the Skill's, and refusing the Skill for it would
        # refuse every Skill whose scripts have ever run.
        source = put_skill(install(home, "probe"), "with-a-script", files={"scripts/go.py": "x\n"})
        (source / "scripts" / "__pycache__").mkdir()
        (source / "scripts" / "__pycache__" / "go.cpython-314.pyc").write_bytes(b"\x00\xff\x80")
        (source / "scripts" / "stray.pyc").write_bytes(b"\x00\xff\x80")
        service = build(vault, home, tmp_path, [descriptor("probe")])
        adopted = adopter(vault, service).adopt("probe", "with-a-script")
        assert adopted.plan.left_behind == (
            "scripts/__pycache__/go.cpython-314.pyc",
            "scripts/stray.pyc",
        )
        landed = vault / "50_System" / "Skills" / "with-a-script"
        assert (landed / "scripts" / "go.py").is_file()
        assert not (landed / "scripts" / "__pycache__").exists()
        body = (vault / str(adopted.provenance)).read_text(encoding="utf-8").split("---", 2)[2]
        assert "scripts/stray.pyc" in body
