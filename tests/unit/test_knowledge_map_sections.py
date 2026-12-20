"""A knowledge Map carries one generated section per tag its domain uses.

A Base groups a list property by the whole list, so grouping by `tags` would
file a note tagged `bitcoin` and `taxes` under "bitcoin, taxes" and under
neither tag. One Base per tag, filtered on `file.hasTag`, lists it under both.
The sections live in a managed block, so prose around them is never touched
and `doctor` can see when they drift from the notes.
"""

from __future__ import annotations

from typing import Any

from never4ga.adapters.fakes import InMemoryVaultFileStore
from never4ga.domain.document import StoredDocument, VaultPath
from never4ga.domain.identity import ConceptId
from never4ga.domain.views import without_views
from never4ga.services.knowledge_maps import (
    BEGIN,
    END,
    UNTAGGED,
    block_for,
    matches,
    missing,
    outdated,
    refresh,
    sections_of,
    spliced,
    tags_of,
)

NOTES = "30_Knowledge/Notes"
MAPS = "30_Knowledge/Maps"


def doc(path: str, concept_type: str, body: str = "", **frontmatter: Any) -> StoredDocument:
    return StoredDocument(
        concept_id=ConceptId.new(),
        path=VaultPath.parse(path),
        frontmatter={"type": concept_type, "schema": "never4ga/0.1", **frontmatter},
        body=body,
    )


def note(name: str, domains: list[str], tags: list[str] | None = None) -> StoredDocument:
    fields: dict[str, Any] = {"domains": domains}
    if tags is not None:
        fields["tags"] = tags
    return doc(f"{NOTES}/{name}.md", "knowledge", **fields)


def a_map(name: str, domains: list[str] | None) -> StoredDocument:
    fields: dict[str, Any] = {} if domains is None else {"domains": domains}
    return doc(f"{MAPS}/{name}.md", "map", **fields)


MAP_TEXT = """# Finance

Intro prose the generator must never touch.

## Start here

- [First](../Notes/first.md)

## Related maps

- [Technology](technology.md)
"""


class TestWhichSections:
    def test_a_note_with_two_tags_gives_both_sections(self) -> None:
        sections = sections_of(["finance"], [note("btc", ["finance"], ["bitcoin", "taxes"])])
        assert sections.tags == ("bitcoin", "taxes")

    def test_sections_sort_alphabetically_whatever_order_notes_come_in(self) -> None:
        notes = [note("a", ["finance"], ["taxes"]), note("b", ["finance"], ["Banking", "crypto"])]
        assert sections_of(["finance"], notes).tags == ("Banking", "crypto", "taxes")

    def test_another_domains_tags_stay_off_the_map(self) -> None:
        notes = [note("a", ["finance"], ["taxes"]), note("b", ["technology"], ["linux"])]
        assert sections_of(["finance"], notes).tags == ("taxes",)

    def test_a_note_in_two_domains_counts_on_both_maps(self) -> None:
        notes = [note("a", ["finance", "technology"], ["bitcoin"])]
        assert sections_of(["finance"], notes).tags == ("bitcoin",)
        assert sections_of(["technology"], notes).tags == ("bitcoin",)

    def test_an_untagged_note_gives_an_untagged_section(self) -> None:
        sections = sections_of(["finance"], [note("a", ["finance"])])
        assert sections.tags == ()
        assert sections.untagged

    def test_an_archived_note_is_not_counted(self) -> None:
        archived = doc("90_Archive/Knowledge/old.md", "knowledge", domains=["finance"], tags=["x"])
        assert sections_of(["finance"], [archived]).tags == ()

    def test_a_tag_spelled_two_ways_is_one_section(self) -> None:
        notes = [note("a", ["finance"], ["Bitcoin"]), note("b", ["finance"], ["bitcoin"])]
        assert sections_of(["finance"], notes).tags == ("Bitcoin",)

    def test_a_leading_hash_is_not_part_of_the_tag(self) -> None:
        assert tags_of(note("a", ["finance"], ["#bitcoin"])) == ("bitcoin",)


class TestWhatTheBlockCarries:
    def test_each_tag_gets_a_heading_and_a_base_filtered_on_it(self) -> None:
        block = block_for(sections_of(["finance"], [note("a", ["finance"], ["bitcoin", "taxes"])]))
        assert block.startswith(BEGIN)
        assert block.endswith(END)
        assert "### bitcoin" in block
        assert "### taxes" in block
        assert '- file.hasTag("bitcoin")' in block
        assert '- file.hasTag("taxes")' in block
        assert block.count("```base") == 2

    def test_every_base_is_scoped_to_knowledge_notes_in_the_domain(self) -> None:
        block = block_for(sections_of(["finance"], [note("a", ["finance"], ["bitcoin"])]))
        assert '- type == "knowledge"' in block
        assert '- file.inFolder("30_Knowledge/Notes")' in block
        assert '- domains.contains("finance")' in block

    def test_a_map_over_two_domains_lists_either(self) -> None:
        block = block_for(sections_of(["finance", "technology"], [note("a", ["finance"], ["x"])]))
        assert "    - or:" in block
        assert '        - domains.contains("finance")' in block
        assert '        - domains.contains("technology")' in block

    def test_untagged_is_none_of_the_tags_above(self) -> None:
        notes = [note("a", ["finance"], ["bitcoin"]), note("b", ["finance"])]
        block = block_for(sections_of(["finance"], notes))
        assert f"### {UNTAGGED}" in block
        assert '        - file.hasTag("bitcoin")' in block
        assert block.index("### bitcoin") < block.index(f"### {UNTAGGED}")

    def test_untagged_with_no_tags_at_all_lists_every_note(self) -> None:
        block = block_for(sections_of(["finance"], [note("a", ["finance"])]))
        assert "not:" not in block
        assert "hasTag" not in block

    def test_an_empty_domain_says_so(self) -> None:
        block = block_for(sections_of(["finance"], []))
        assert "```base" not in block
        assert "arrive" in block

    def test_a_tag_with_a_quote_is_escaped(self) -> None:
        block = block_for(sections_of(["finance"], [note("a", ["finance"], ['say"hi'])]))
        assert '- file.hasTag("say\\"hi")' in block


class TestSplicing:
    def test_a_map_without_a_block_gets_one_before_related_maps(self) -> None:
        block = block_for(sections_of(["finance"], [note("a", ["finance"], ["bitcoin"])]))
        text = spliced(MAP_TEXT, block)
        assert text.index("## Start here") < text.index(BEGIN) < text.index("## Related maps")
        assert "Intro prose the generator must never touch." in text
        assert text.endswith("- [Technology](technology.md)\n")

    def test_prose_outside_the_markers_survives_byte_for_byte(self) -> None:
        old = block_for(sections_of(["finance"], []))
        new = block_for(sections_of(["finance"], [note("a", ["finance"], ["bitcoin"])]))
        before = spliced(MAP_TEXT, old)
        after = spliced(before, new)
        assert after.replace(new, "") == before.replace(old, "")

    def test_markers_a_person_placed_are_where_the_block_goes(self) -> None:
        text = MAP_TEXT.replace("## Start here", f"{BEGIN}\n{END}\n\n## Start here")
        block = block_for(sections_of(["finance"], []))
        result = spliced(text, block)
        assert result.index(BEGIN) < result.index("## Start here")
        assert result.count(BEGIN) == 1

    def test_a_map_with_no_related_maps_heading_gets_it_at_the_end(self) -> None:
        block = block_for(sections_of(["finance"], []))
        assert spliced("# Finance\n", block).endswith(f"{END}\n")


class TestRefresh:
    def setup_method(self) -> None:
        self.files = InMemoryVaultFileStore()
        self.finance = a_map("finance", ["finance"])
        self.files.write_text(self.finance.path, MAP_TEXT)

    def test_refresh_writes_the_sections_and_then_has_nothing_to_do(self) -> None:
        corpus = [self.finance, note("a", ["finance"], ["bitcoin", "taxes"])]
        assert missing(self.files, corpus) == [self.finance.path]
        assert refresh(self.files, corpus) == 1
        text = self.files.read_text(self.finance.path)
        assert text is not None
        assert "### bitcoin" in text and "### taxes" in text
        assert refresh(self.files, corpus) == 0
        assert missing(self.files, corpus) == []
        assert outdated(self.files, corpus) == []

    def test_a_new_tag_is_drift_until_refreshed(self) -> None:
        corpus = [self.finance, note("a", ["finance"], ["bitcoin"])]
        refresh(self.files, corpus)
        corpus.append(note("b", ["finance"], ["taxes"]))
        assert outdated(self.files, corpus) == [self.finance.path]
        refresh(self.files, corpus)
        text = self.files.read_text(self.finance.path)
        assert text is not None and "### taxes" in text

    def test_a_tag_no_longer_used_loses_its_section(self) -> None:
        refresh(self.files, [self.finance, note("a", ["finance"], ["bitcoin"])])
        refresh(self.files, [self.finance, note("a", ["finance"], ["taxes"])])
        text = self.files.read_text(self.finance.path)
        assert text is not None
        assert "### bitcoin" not in text
        expected = block_for(sections_of(["finance"], [note("a", ["finance"], ["taxes"])]))
        assert matches(text, expected)

    def test_a_map_with_no_domains_is_never_written(self) -> None:
        reference = a_map("reference", None)
        self.files.write_text(reference.path, MAP_TEXT)
        assert refresh(self.files, [reference, note("a", ["finance"], ["x"])]) == 0
        assert self.files.read_text(reference.path) == MAP_TEXT

    def test_a_bounded_refresh_touches_only_maps_in_those_domains(self) -> None:
        technology = a_map("technology", ["technology"])
        self.files.write_text(technology.path, MAP_TEXT)
        corpus = [self.finance, technology, note("a", ["finance"], ["x"])]
        assert refresh(self.files, corpus, domains={"finance"}) == 1
        assert self.files.read_text(technology.path) == MAP_TEXT


class TestNeverInAContextPack:
    def test_the_block_is_left_out_of_what_a_pack_reads(self) -> None:
        block = block_for(sections_of(["finance"], [note("a", ["finance"], ["bitcoin"])]))
        text = spliced(MAP_TEXT, block)
        read, skipped = without_views(text)
        assert skipped is not None
        assert "```base" not in read
        assert "Intro prose the generator must never touch." in read
