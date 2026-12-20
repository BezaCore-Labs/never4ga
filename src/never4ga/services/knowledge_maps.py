"""Generating a knowledge Map's sections, one per tag its domain uses.

A Map (`core/02` section 21.5) that names its `domains` carries a generated
block: one heading and one Obsidian Base per tag the knowledge notes in those
domains carry, sorted alphabetically, and an "Untagged" section when some note
carries none. A note appears under every tag it has.

**Why one Base per tag.** A Base groups a list property by the whole list, so
grouping notes by `tags` puts a note tagged `bitcoin` and `taxes` in one
"bitcoin, taxes" group and in neither of the groups a reader looks under. A
filter on `file.hasTag` per section lists the note in both.

**Presence is the test the Base itself runs.** A section is emitted when a
knowledge note in `30_Knowledge/Notes/` names one of the Map's domains and
carries the tag in its frontmatter. The Base filters on the same three things,
so a section never renders empty and no tag in use is missing one. Notes
outside `30_Knowledge/Notes/`, archived ones above all, are not listed.

The Untagged section is "none of the tags above" rather than "no tags at all",
so a note whose only tags are written inline in its body, which this module
does not read, still appears on the Map.

**The block lives between the same markers the workspace dashboard uses**
(:mod:`never4ga.domain.views`), so a Context Pack leaves it out and does not
count it (`core/07` section 10). Prose outside the markers is preserved byte
for byte. A Map with no block gains one just before its `## Related maps`
heading, where the shape puts it, or at the end when there is no such heading.
A Map that names no domain is hand-kept and is never written.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from typing import Final

from never4ga.domain.document import StoredDocument, VaultPath
from never4ga.domain.views import BEGIN, END
from never4ga.layout import VaultRoot
from never4ga.ports.vault_files import VaultFileStore
from never4ga.services.dashboard import current_block

__all__ = [
    "BEGIN",
    "END",
    "NOTES_FOLDER",
    "UNTAGGED",
    "MapSections",
    "block_for",
    "domains_of",
    "matches",
    "missing",
    "outdated",
    "refresh",
    "sections_of",
    "spliced",
    "tags_of",
]

#: Where knowledge notes live (`core/02` section 21.4). The Bases filter on it
#: as well, so what the block lists and what it was computed from agree.
NOTES_FOLDER: Final = f"{VaultRoot.KNOWLEDGE}/Notes"

#: The heading of the section for notes that carry none of the Map's tags.
UNTAGGED: Final = "Untagged"

#: The heading the generated sections sit under.
HEADING: Final = "Notes by tag"

#: The hand-written heading the block is placed before when a Map has none.
_RELATED_MAPS: Final = "## Related maps"

#: The first column names the note by its title and links to it, as the
#: workspace dashboard's views do.
_DOC_FORMULA: Final = 'file.asLink(if(note.title, note.title, file.name.replace("-", " ").title()))'


def _strings(value: object) -> tuple[str, ...]:
    """A frontmatter list of strings, or a single string, as a tuple."""
    if isinstance(value, str):
        return (value,) if value.strip() else ()
    if isinstance(value, list):
        return tuple(item for item in value if isinstance(item, str) and item.strip())
    return ()


def domains_of(document: StoredDocument) -> tuple[str, ...]:
    """The domains a document names in its frontmatter."""
    return tuple(domain.strip() for domain in _strings(document.frontmatter.get("domains")))


def tags_of(document: StoredDocument) -> tuple[str, ...]:
    """The tags a document carries in its frontmatter, without a leading ``#``.

    Obsidian compares tags without regard to case, so two spellings of one tag
    count once, as the first spelling given.
    """
    seen: dict[str, str] = {}
    for raw in _strings(document.frontmatter.get("tags")):
        tag = raw.strip().lstrip("#").strip()
        if tag:
            seen.setdefault(tag.casefold(), tag)
    return tuple(seen.values())


def _is_listed_note(document: StoredDocument) -> bool:
    folder = VaultPath.parse(NOTES_FOLDER).segments
    return (
        document.frontmatter.get("type") == "knowledge"
        and document.path.segments[: len(folder)] == folder
    )


@dataclass(frozen=True, slots=True)
class MapSections:
    """What one Map's block shows: its domains, the tags in use, and any untagged note."""

    domains: tuple[str, ...]
    tags: tuple[str, ...]
    untagged: bool


def sections_of(domains: Sequence[str], notes: Iterable[StoredDocument]) -> MapSections:
    """The sections a Map over ``domains`` carries, given the corpus's knowledge notes."""
    wanted = set(domains)
    tags: dict[str, str] = {}
    untagged = False
    for note in notes:
        if not _is_listed_note(note) or not wanted.intersection(domains_of(note)):
            continue
        carried = tags_of(note)
        if not carried:
            untagged = True
        for tag in carried:
            existing = tags.get(tag.casefold())
            # The lowest spelling wins, so the block does not depend on the
            # order notes are read in.
            if existing is None or tag < existing:
                tags[tag.casefold()] = tag
    ordered = tuple(sorted(tags.values(), key=lambda tag: (tag.casefold(), tag)))
    return MapSections(tuple(domains), ordered, untagged)


def _quoted(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _base(domains: Sequence[str], clause: list[str], view_name: str) -> str:
    lines = ["```base", "filters:", "  and:"]
    lines.append('    - type == "knowledge"')
    lines.append(f"    - file.inFolder({_quoted(NOTES_FOLDER)})")
    if len(domains) == 1:
        lines.append(f"    - domains.contains({_quoted(domains[0])})")
    else:
        lines.append("    - or:")
        lines.extend(f"        - domains.contains({_quoted(domain)})" for domain in domains)
    lines.extend(clause)
    lines.append("formulas:")
    lines.append(f"  doc: {_DOC_FORMULA}")
    lines.append("properties:")
    lines.append("  formula.doc:")
    lines.append("    displayName: Note")
    lines.append("  note.description:")
    lines.append("    displayName: What it says")
    lines.append("views:")
    lines.append("  - type: table")
    lines.append(f"    name: {_quoted(view_name)}")
    lines.append("    order:")
    lines.append("      - formula.doc")
    lines.append("      - note.description")
    lines.append("    sort:")
    lines.append("      - property: note.title")
    lines.append("        direction: ASC")
    lines.append("```")
    return "\n".join(lines)


def block_for(sections: MapSections) -> str:
    """The managed block for a Map, delimiters included."""
    lines = [BEGIN, "", f"## {HEADING}", ""]
    if not sections.tags and not sections.untagged:
        # Said out loud, as the dashboard says it: a domain with no notes yet
        # is a fact, and a silent block reads like a defect.
        lines.append("_Sections appear here as notes in this domain arrive._")
        lines.append("")
    for tag in sections.tags:
        lines.append(f"### {tag}")
        lines.append("")
        lines.append(
            _base(sections.domains, [f"    - file.hasTag({_quoted(tag)})"], tag),
        )
        lines.append("")
    if sections.untagged:
        clause: list[str] = []
        if sections.tags:
            listed = ", ".join(_quoted(tag) for tag in sections.tags)
            clause = ["    - not:", f"        - file.hasTag({listed})"]
        lines.append(f"### {UNTAGGED}")
        lines.append("")
        lines.append(_base(sections.domains, clause, UNTAGGED))
        lines.append("")
    lines.append(END)
    return "\n".join(lines)


def matches(text: str, block: str) -> bool:
    """Whether the file already carries exactly this block. Byte equality."""
    return current_block(text) == block


def spliced(text: str, block: str) -> str:
    """``text`` with the managed block replaced, or placed if it has none.

    Everything outside the markers is preserved byte for byte. A Map with no
    block gets one before its `## Related maps` heading, or at the end. A stray
    unpaired marker is dropped so a file never ends up with two openings.
    """
    existing = current_block(text)
    if existing is not None:
        return text.replace(existing, block, 1)
    kept = [line for line in text.splitlines() if line.strip() not in {BEGIN, END}]
    for index, line in enumerate(kept):
        if line.rstrip() == _RELATED_MAPS:
            before = "\n".join(kept[:index]).rstrip()
            after = "\n".join(kept[index:])
            ending = "\n" if text.endswith("\n") else ""
            return f"{before}\n\n{block}\n\n{after}{ending}"
    remaining = "\n".join(kept)
    if not remaining.strip():
        return f"{block}\n"
    return f"{remaining.rstrip()}\n\n{block}\n"


def _maps(
    concepts: Sequence[StoredDocument], domains: Collection[str] | None = None
) -> list[tuple[VaultPath, str]]:
    """(Map path, correct block) for every Map that names a domain.

    ``domains`` keeps only the Maps that name one of them.
    """
    notes = [document for document in concepts if _is_listed_note(document)]
    found = []
    for document in concepts:
        if document.frontmatter.get("type") != "map":
            continue
        own = domains_of(document)
        if not own:
            continue
        if domains is not None and not set(own).intersection(domains):
            continue
        found.append((document.path, block_for(sections_of(own, notes))))
    return sorted(found, key=lambda entry: str(entry[0]))


def outdated(files: VaultFileStore, concepts: Sequence[StoredDocument]) -> list[VaultPath]:
    """Maps whose block exists and no longer says what the corpus does."""
    found = []
    for path, block in _maps(concepts):
        text = files.read_text(path)
        if text is None or current_block(text) is None:
            continue
        if not matches(text, block):
            found.append(path)
    return found


def missing(files: VaultFileStore, concepts: Sequence[StoredDocument]) -> list[VaultPath]:
    """Maps that name a domain and carry no generated block at all."""
    found = []
    for path, _block in _maps(concepts):
        text = files.read_text(path)
        if text is not None and current_block(text) is None:
            found.append(path)
    return found


def refresh(
    files: VaultFileStore,
    concepts: Sequence[StoredDocument],
    *,
    domains: Collection[str] | None = None,
) -> int:
    """Rewrite every Map whose block has drifted or is missing. Returns how many.

    ``domains`` bounds which Maps may be written: a creation passes the domains
    of what it wrote and touches only the Maps that list it, while `init`,
    `repair --apply` and `map refresh` sweep. What is rendered is still
    computed from the whole corpus.
    """
    written = 0
    for path, block in _maps(concepts, domains):
        text = files.read_text(path)
        if text is None or matches(text, block):
            continue
        files.write_text(path, spliced(text, block))
        written += 1
    return written
