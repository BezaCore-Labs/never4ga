"""A workspace page's generated views are not reading (core/07 section 10).

The block between the views markers is regenerated for Obsidian and says
nothing to an agent. A pack leaves it out of the body it carries, keeps one
line in its place, and names the file lines it spans so a reader of the file
can skip them.
"""

from __future__ import annotations

from never4ga.domain.views import BEGIN, END, SkippedLines, without_views

BLOCK = f"{BEGIN}\n\n## Plans\n\n```base\nfilters: x\n```\n\n{END}"
BODY = f"# Page\n\n## Purpose\n\nWhat it is.\n\n{BLOCK}\n\n## Notes\n\nAfter.\n"


class TestWithoutViews:
    def test_a_body_with_no_block_is_unchanged(self) -> None:
        assert without_views("# Page\n\nText.\n") == ("# Page\n\nText.\n", None)

    def test_the_block_is_left_out_and_the_rest_kept(self) -> None:
        body, _ = without_views(BODY)
        assert BEGIN not in body
        assert END not in body
        assert "filters: x" not in body
        assert body.startswith("# Page\n\n## Purpose\n\nWhat it is.\n\n")
        assert body.endswith("\n\n## Notes\n\nAfter.\n")

    def test_the_lines_are_counted_in_the_file(self) -> None:
        # The body starts after the frontmatter: with four lines before it,
        # the body's seventh line is the file's eleventh.
        _, skipped = without_views(BODY, body_offset=4)
        lines = BODY.splitlines()
        first = lines.index(BEGIN) + 1 + 4
        last = lines.index(END) + 1 + 4
        assert skipped == SkippedLines(first=first, last=last)

    def test_one_line_stands_in_for_it_and_names_those_lines(self) -> None:
        body, skipped = without_views(BODY, body_offset=4)
        assert skipped is not None
        (stand_in,) = [line for line in body.splitlines() if "views" in line]
        assert f"lines {skipped.first} to {skipped.last}" in stand_in

    def test_a_block_with_no_close_is_not_a_block(self) -> None:
        # The dashboard reads an unclosed block the same way: treating it as
        # one would let a truncated file swallow everything after it.
        text = f"# Page\n\n{BEGIN}\n\nstill content\n"
        assert without_views(text) == (text, None)
