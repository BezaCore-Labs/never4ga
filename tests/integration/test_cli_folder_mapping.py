"""`workspace map --folder` and `life-area map`, end to end (core/04 section 13).

A plain folder holding repositories maps to a workspace, a folder maps to a
life area, and a session started in either resolves to it. A repository inside
one keeps its own mapping, and an unmapped one is never handed the folder's.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from never4ga.cli import EXIT_FAILED, EXIT_OK, EXIT_USAGE, main


class Result:
    def __init__(self, code: int, out: str, err: str) -> None:
        self.code = code
        self.out = out
        self.err = err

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
def run(vault: Path, capsys: pytest.CaptureFixture[str]) -> Run:
    def invoke(*arguments: str, as_json: bool = False) -> Result:
        argv = ["--vault", str(vault), *(["--json"] if as_json else []), *arguments]
        code = main(argv)
        captured = capsys.readouterr()
        return Result(code, captured.out, captured.err)

    return invoke


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """A plain folder holding one repository and some loose notes."""
    root = tmp_path / "Projects" / "Studio"
    (root / "product" / ".git").mkdir(parents=True)
    (root / "product" / "src").mkdir()
    (root / "notes").mkdir()
    return root


@pytest.fixture
def workspace(run: Run) -> str:
    run("init")
    created = run("workspace", "create", "Studio", "--type", "organization", as_json=True)
    return str(created.json["id"])


@pytest.fixture
def area(run: Run, workspace: str) -> str:
    created = run("life-area", "create", "Garden", as_json=True)
    return str(created.json["id"])


@pytest.fixture
def area_folder(tmp_path: Path) -> Path:
    root = tmp_path / "Life" / "Garden"
    (root / "seed-orders").mkdir(parents=True)
    return root


class TestMappingAPlainFolder:
    def test_mapping_a_folder_reports_what_it_mapped(
        self, run: Run, workspace: str, folder: Path
    ) -> None:
        result = run("workspace", "map", workspace, "--folder", str(folder), as_json=True)
        assert result.code == EXIT_OK
        assert result.json["workspace"] == workspace
        assert result.json["folder"] == str(folder)
        assert result.json["repository_root"] is None

    def test_the_mapping_is_listed_as_a_folder(
        self, run: Run, workspace: str, folder: Path
    ) -> None:
        run("workspace", "map", workspace, "--folder", str(folder))
        (listed,) = run("workspace", "mappings", as_json=True).json["mappings"]
        assert listed["folder"] == str(folder)
        assert listed["repository_root"] is None
        assert listed["kind"] == "workspace"
        assert str(folder) in run("workspace", "mappings").out

    def test_a_folder_inside_a_repository_is_refused(
        self, run: Run, workspace: str, folder: Path
    ) -> None:
        result = run("workspace", "map", workspace, "--folder", str(folder / "product" / "src"))
        assert result.code == EXIT_FAILED
        assert "repository" in result.err

    def test_a_folder_that_does_not_exist_is_refused(
        self, run: Run, workspace: str, folder: Path
    ) -> None:
        assert run("workspace", "map", workspace, "--folder", str(folder / "nope")).code == (
            EXIT_FAILED
        )

    def test_a_repository_and_a_folder_cannot_both_be_named(
        self, run: Run, workspace: str, folder: Path
    ) -> None:
        with pytest.raises(SystemExit) as stopped:
            run("workspace", "map", workspace, "--repo", str(folder), "--folder", str(folder))
        assert stopped.value.code == EXIT_USAGE

    def test_a_refused_repository_names_the_way_to_map_a_folder(
        self, run: Run, workspace: str, folder: Path
    ) -> None:
        result = run("workspace", "map", workspace, "--repo", str(folder))
        assert result.code == EXIT_FAILED
        assert "--folder" in result.err

    def test_a_life_area_is_not_mapped_as_a_workspace(
        self, run: Run, area: str, area_folder: Path
    ) -> None:
        result = run("workspace", "map", area, "--folder", str(area_folder))
        assert result.code == EXIT_FAILED
        assert "life-area map" in result.err


class TestForgettingAFolder:
    def test_unmapping_a_folder_leaves_the_workspace_s_repository_mapped(
        self, run: Run, workspace: str, folder: Path
    ) -> None:
        run("workspace", "map", workspace, "--folder", str(folder))
        run("workspace", "map", workspace, "--repo", str(folder / "product"))
        assert run("workspace", "unmap", workspace, "--folder", str(folder)).code == EXIT_OK
        (left,) = run("workspace", "mappings", as_json=True).json["mappings"]
        assert left["repository_root"] == str(folder / "product")

    def test_unmapping_a_folder_that_is_not_mapped_fails(
        self, run: Run, workspace: str, folder: Path
    ) -> None:
        run("workspace", "map", workspace, "--repo", str(folder / "product"))
        assert run("workspace", "unmap", workspace, "--folder", str(folder)).code == EXIT_FAILED


class TestResolvingFromAPlainFolder:
    def test_a_directory_under_the_folder_resolves(
        self, run: Run, workspace: str, folder: Path
    ) -> None:
        run("workspace", "map", workspace, "--folder", str(folder))
        result = run("workspace", "resolve", "--path", str(folder / "notes"), as_json=True)
        assert result.code == EXIT_OK
        assert result.json["workspace"] == workspace
        assert result.json["folder"] == str(folder)
        assert result.json["kind"] == "workspace"
        assert result.json["reason"]["detail"] == "folder"

    def test_a_mapped_repository_inside_it_resolves_to_its_own_workspace(
        self, run: Run, workspace: str, folder: Path
    ) -> None:
        run("workspace", "map", workspace, "--folder", str(folder))
        child = run(
            "workspace",
            "create",
            "Product",
            "--type",
            "product",
            "--parent",
            workspace,
            as_json=True,
        ).json["id"]
        run("workspace", "map", child, "--repo", str(folder / "product"))
        result = run(
            "workspace", "resolve", "--path", str(folder / "product" / "src"), as_json=True
        )
        assert result.json["workspace"] == child
        assert result.json["folder"] is None

    def test_an_unmapped_repository_inside_it_does_not_resolve(
        self, run: Run, workspace: str, folder: Path
    ) -> None:
        run("workspace", "map", workspace, "--folder", str(folder))
        result = run("workspace", "resolve", "--path", str(folder / "product"))
        assert result.code == EXIT_FAILED
        assert str(folder) in result.err

    def test_a_startup_from_the_folder_gets_the_workspace_s_pack(
        self, run: Run, workspace: str, folder: Path
    ) -> None:
        run("workspace", "map", workspace, "--folder", str(folder))
        run("index")
        result = run(
            "context",
            "startup",
            "--client",
            "test",
            "--cwd",
            str(folder / "notes"),
            as_json=True,
        )
        assert result.code == EXIT_OK
        assert result.json["scope"]["workspace_id"] == workspace
        assert result.json["scope"]["folder"] == str(folder)


class TestMappingALifeArea:
    def test_mapping_an_area_reports_what_it_mapped(
        self, run: Run, area: str, area_folder: Path
    ) -> None:
        result = run("life-area", "map", area, "--folder", str(area_folder), as_json=True)
        assert result.code == EXIT_OK
        assert result.json["life_area"] == area
        assert result.json["area_path"] == "20_Life/Garden/area.md"
        assert result.json["folder"] == str(area_folder)

    def test_the_folder_defaults_to_the_working_directory(
        self, run: Run, area: str, area_folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(area_folder)
        result = run("life-area", "map", area, as_json=True)
        assert result.json["folder"] == str(area_folder)

    def test_a_workspace_is_not_mapped_as_a_life_area(
        self, run: Run, workspace: str, area_folder: Path
    ) -> None:
        result = run("life-area", "map", workspace, "--folder", str(area_folder))
        assert result.code == EXIT_FAILED
        assert "workspace map" in result.err

    def test_a_directory_under_the_area_s_folder_resolves_to_the_area(
        self, run: Run, area: str, area_folder: Path
    ) -> None:
        run("life-area", "map", area, "--folder", str(area_folder))
        result = run(
            "workspace", "resolve", "--path", str(area_folder / "seed-orders"), as_json=True
        )
        assert result.code == EXIT_OK
        assert result.json["workspace"] == area
        assert result.json["kind"] == "life_area"
        assert "life area" in run("workspace", "resolve", "--path", str(area_folder)).out

    def test_the_mapping_is_listed_as_a_life_area(
        self, run: Run, area: str, area_folder: Path
    ) -> None:
        run("life-area", "map", area, "--folder", str(area_folder))
        (listed,) = run("workspace", "mappings", as_json=True).json["mappings"]
        assert listed["kind"] == "life_area"
        assert listed["folder"] == str(area_folder)

    def test_an_area_s_mapping_is_forgotten_like_any_other(
        self, run: Run, area: str, area_folder: Path
    ) -> None:
        run("life-area", "map", area, "--folder", str(area_folder))
        assert run("workspace", "unmap", area).code == EXIT_OK
        assert run("workspace", "resolve", "--path", str(area_folder)).code == EXIT_FAILED

    def test_an_unresolved_folder_is_told_how_to_map_one(
        self, run: Run, area: str, area_folder: Path
    ) -> None:
        result = run("workspace", "resolve", "--path", str(area_folder))
        assert result.code == EXIT_FAILED
        assert "--folder" in result.err
