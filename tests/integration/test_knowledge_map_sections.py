"""A knowledge Map's tag sections follow its notes, end to end on a real vault.

A Map created with a domain starts with the block, a note written in that
domain adds its tags, a Map written by hand gains the block from `map refresh`
with its prose intact, and `doctor` sees a tag edited by hand until the next
refresh. A life area's page carries the cards of the workspaces under it.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from never4ga.cli import EXIT_OK, main
from never4ga.domain.views import BEGIN, END

MAP_BY_HAND = """---
type: map
id: 01a2942e-2a3e-73da-bef3-eddafad5fb9f
schema: never4ga/0.1
title: Gardening
created_at: "2026-01-01T00:00:00Z"
authority: informational
domains:
  - gardening
---
# Gardening

Written by hand, and kept exactly as written.

## Start here

- [Soil](../Notes/soil.md)

## Related maps

- [Cooking](cooking.md)
"""

Run = Callable[..., Any]


class Result:
    def __init__(self, code: int, out: str) -> None:
        self.code = code
        self.out = out

    @property
    def json(self) -> Any:
        return json.loads(self.out)


@pytest.fixture
def run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Run:
    def invoke(*arguments: str, as_json: bool = False) -> Result:
        argv = ["--vault", str(tmp_path), *(["--json"] if as_json else []), *arguments]
        code = main(argv)
        return Result(code, capsys.readouterr().out)

    invoke("init")
    return invoke


def read(root: Path, path: str) -> str:
    return (root / path).read_text(encoding="utf-8")


def codes(run: Run) -> list[str]:
    return [finding["code"] for finding in run("doctor", as_json=True).json["findings"]]


class TestMapsFollowNotes:
    def test_a_map_created_with_a_domain_gets_the_block(self, run: Run, tmp_path: Path) -> None:
        assert run("map", "create", "Gardening", "--domain", "gardening").code == EXIT_OK
        text = read(tmp_path, "30_Knowledge/Maps/gardening.md")
        assert text.index("## Start here") < text.index(BEGIN) < text.index("## Related maps")
        assert "## Notes by tag" in text

    def test_a_note_in_the_domain_adds_its_tags_to_the_map(self, run: Run, tmp_path: Path) -> None:
        run("map", "create", "Gardening", "--domain", "gardening")
        run(
            "knowledge", "create", "Compost", "--domain", "gardening",
            "--tag", "soil", "--tag", "recycling",
        )  # fmt: skip
        text = read(tmp_path, "30_Knowledge/Maps/gardening.md")
        assert "### recycling" in text
        assert "### soil" in text
        assert text.index("### recycling") < text.index("### soil")

    def test_a_map_with_no_domain_stays_as_written(self, run: Run, tmp_path: Path) -> None:
        run("map", "create", "Reference")
        assert BEGIN not in read(tmp_path, "30_Knowledge/Maps/reference.md")

    def test_map_refresh_fills_a_hand_written_map_and_keeps_its_prose(
        self, run: Run, tmp_path: Path
    ) -> None:
        run("knowledge", "create", "Soil", "--domain", "gardening", "--tag", "soil")
        path = tmp_path / "30_Knowledge/Maps/gardening.md"
        path.write_text(MAP_BY_HAND, encoding="utf-8")
        run("index")
        assert "map_sections_missing" in codes(run)

        result = run("map", "refresh", as_json=True)
        assert result.code == EXIT_OK
        assert result.json["maps_written"] == 1
        text = path.read_text(encoding="utf-8")
        assert "### soil" in text
        before, _, rest = text.partition(BEGIN)
        _, _, after = rest.partition(END)
        head, _, tail = MAP_BY_HAND.partition("## Related maps")
        assert before.rstrip() == head.rstrip()
        assert after.strip() == ("## Related maps" + tail).strip()
        assert run("map", "refresh", as_json=True).json["maps_written"] == 0

    def test_a_tag_edited_by_hand_is_drift_until_repaired(self, run: Run, tmp_path: Path) -> None:
        run("map", "create", "Gardening", "--domain", "gardening")
        run("knowledge", "create", "Soil", "--domain", "gardening", "--tag", "soil")
        note = tmp_path / "30_Knowledge/Notes/soil.md"
        note.write_text(
            note.read_text(encoding="utf-8").replace("- soil", "- loam"), encoding="utf-8"
        )
        run("index")
        assert "map_sections_outdated" in codes(run)

        assert run("repair", "--apply").code == EXIT_OK
        run("index")
        assert "map_sections_outdated" not in codes(run)
        assert "### loam" in read(tmp_path, "30_Knowledge/Maps/gardening.md")


class TestLifeAreaWorkspaces:
    def test_a_new_life_area_shows_its_workspaces_as_cards(self, run: Run, tmp_path: Path) -> None:
        assert run("life-area", "create", "Garden").code == EXIT_OK
        text = read(tmp_path, "20_Life/Garden/area.md")
        assert text.index("## Current State") < text.index("## Workspaces")
        assert "- note.parent == this.id" in text
        assert "type: cards" in text

    def test_the_template_has_the_heading_and_no_base(self, run: Run, tmp_path: Path) -> None:
        text = read(tmp_path, "50_System/Templates/life-area.md")
        assert "## Workspaces" in text
        assert "```base" not in text
