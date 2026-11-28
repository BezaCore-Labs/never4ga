"""A doctor finding reaches the next startup in its workspace, through every surface.

`core/07` Stage F, Vault health: diagnosis records findings in the ledger, and
the startup pack of the workspace a finding concerns lists it. Each of the
three composition roots builds its own assembly, so each is held here.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from never4ga.cli import main
from never4ga.mcp.toolbox import Toolbox


class Result:
    def __init__(self, code: int, out: str) -> None:
        self.code = code
        self.out = out

    @property
    def json(self) -> Any:
        return json.loads(self.out)


Run = Callable[..., Result]


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    root = tmp_path / "vault"
    root.mkdir()
    return root


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    root = tmp_path / "Projects" / "client-repo"
    (root / ".git").mkdir(parents=True)
    return root


@pytest.fixture
def run(vault: Path, capsys: pytest.CaptureFixture[str]) -> Run:
    def invoke(*arguments: str) -> Result:
        code = main(["--vault", str(vault), "--json", *arguments])
        captured = capsys.readouterr()
        return Result(code, captured.out)

    return invoke


@pytest.fixture
def workspace(run: Run, vault: Path, repository: Path) -> Path:
    """A mapped workspace, indexed, and returned as its directory on disk."""
    run("init")
    created = run("workspace", "create", "Client Workspace", "--type", "product").json
    run("workspace", "map", str(created["id"]), "--repo", str(repository))
    run("index")
    return Path(vault / str(created["path"])).parent


def break_a_link(run: Run, workspace: Path) -> None:
    """Give the workspace a broken link, and let diagnosis record it."""
    context = workspace / "Context" / "agent-context.md"
    context.write_text(
        context.read_text(encoding="utf-8") + "\nSee [the old notes](../Notes/gone.md).\n",
        encoding="utf-8",
    )
    run("index")
    run("doctor")


def startup_signals(run: Run, repository: Path) -> dict[str, Any]:
    payload = run("context", "startup", "--path", str(repository)).json
    return {signal["kind"]: signal["value"] for signal in payload["signals"]}


def broken_links(signals: dict[str, Any]) -> list[dict[str, Any]]:
    """The listed findings this module creates.

    A scratch repository with no agent pointers has findings of its own, which
    belong to the workspace too; these tests are about the one they create.
    """
    return [item for item in signals.get("vault_health.items", []) if item["rule"] == "broken_link"]


class TestTheLoop:
    def test_a_finding_is_in_the_next_startup(
        self, run: Run, repository: Path, workspace: Path
    ) -> None:
        break_a_link(run, workspace)
        signals = startup_signals(run, repository)
        assert signals["vault_health.findings"] >= 1
        (item,) = broken_links(signals)
        assert item["path"] == "Context/agent-context.md"
        assert item["message"].endswith("Notes/gone.md does not exist")

    def test_a_fixed_finding_is_gone_from_the_next_one(
        self, run: Run, repository: Path, workspace: Path
    ) -> None:
        break_a_link(run, workspace)
        context = workspace / "Context" / "agent-context.md"
        context.write_text(
            context.read_text(encoding="utf-8").replace("[the old notes](../Notes/gone.md)", ""),
            encoding="utf-8",
        )
        run("index")
        run("doctor")
        assert broken_links(startup_signals(run, repository)) == []

    def test_a_healthy_workspace_says_nothing(
        self, run: Run, repository: Path, workspace: Path
    ) -> None:
        run("doctor")
        assert broken_links(startup_signals(run, repository)) == []

    def test_the_text_pack_gives_each_finding_a_line(
        self,
        run: Run,
        vault: Path,
        repository: Path,
        workspace: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        # The startup Skill reads the text pack, so a finding has to be legible
        # there, not only in the JSON.
        break_a_link(run, workspace)
        main(["--vault", str(vault), "context", "startup", "--path", str(repository)])
        out = capsys.readouterr().out
        assert "  finding    [warning] broken_link  Context/agent-context.md: " in out

    def test_the_toolbox_sees_the_same_finding(
        self, run: Run, vault: Path, repository: Path, workspace: Path
    ) -> None:
        break_a_link(run, workspace)
        pack = Toolbox(vault, local=True).context_startup({"cwd": str(repository)})
        by_kind = {signal["kind"]: signal["value"] for signal in pack["signals"]}
        assert len(broken_links(by_kind)) == 1


class TestThroughARunningService:
    """The daemon assembles its own providers; this holds that assembly."""

    def test_the_service_answers_with_the_finding(
        self,
        run: Run,
        vault: Path,
        repository: Path,
        workspace: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from never4ga.config import LocalConfig, ServiceEndpoint
        from never4ga.platform_paths import PlatformPaths
        from never4ga.service import LocalService, ServiceSettings

        break_a_link(run, workspace)
        service = LocalService(
            ServiceSettings(
                vault=vault,
                endpoint=ServiceEndpoint(port=0),
                quiet_period=0.2,
                reconcile_interval=3600.0,
            ),
            paths=PlatformPaths.resolve(),
        )
        service.start()
        service.runtime.tick()
        try:
            host, port = service.bound
            endpoint = ServiceEndpoint(host=host, port=port)
            monkeypatch.setattr(
                LocalConfig,
                "load",
                classmethod(lambda cls, path=None: LocalConfig(service=endpoint)),
            )
            assert len(broken_links(startup_signals(run, repository))) == 1
        finally:
            service.stop()
