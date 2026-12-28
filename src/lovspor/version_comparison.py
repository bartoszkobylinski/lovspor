"""What kind of difference lies between two versions of an act, and what no section holds.

``diff_law_versions`` compares ``§`` sections, and a list of sections alone misleads
twice. It is silent about text that stands directly under a chapter heading, where
annexes and their tables are. And it lists every section that a new renderer lays out
anew, although the source document stayed the same.

The hash of the source document tells the law from its rendering. It stands in the
front matter of every rendered act; the renderer stands in the manifest of the day.
"""

import collections
import difflib
import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import Any, Literal

from pydantic import BaseModel, JsonValue

from lovspor.embeddings.sections import strip_frontmatter
from lovspor.headings import ANY_HEADING, block_id, parse_section_heading
from lovspor.rendering.frontmatter import read_frontmatter

MAX_DIFF_CHARS = 20_000
"""Room for the diff of the text outside sections. Of 372 changes of such text between two
neighbouring versions of a current act in lovverk (2026-04-26 to 2026-12-23) 351 fit; an
annex that is replaced as a whole runs to six figures."""

_NOT_METADATA = frozenset({"retrieved_at", "xml_hash"})
"""When the corpus fetched the source is no property of the act; the hash has its own fields."""

_CHAPTER = "## "

ComparisonKind = Literal["identical", "metadata_only", "rendering_only", "source_changed"]

_SAME = "The two versions do not differ."
_RENDERED = (
    "The source document is the same: only its rendering in the corpus changed, not the law."
)
_LEFT_OUT = "Either version may show text that the other left out."
_CHANGED = "The source document changed."
_ONLY_HEADER = "The text is the same; only the header fields in metadata_changes differ."
_NOT_RECORDED = "The text differs; whether the source document does is not recorded."
_NOT_SHOWN = (
    "The source document changed, but in nothing the corpus shows: "
    "the text and the header fields are the same."
)
_ARRANGED = (
    "The text differs only in its arrangement: where a section stands, "
    "the level of a heading, or blank lines."
)
_MAYBE_RENDERED = (
    "The two versions were not both written by one known renderer, so listed differences, "
    "added and removed sections included, may come from the rendering and not from the law."
)
"""Older renderers left text out: 24 sections that ``skattebetalingsforskriften`` seems to have
got since April 2026 came with a new renderer, over the same source."""


class MetadataChange(BaseModel):
    """One header field on both dates, ``None`` where the header says nothing."""

    before: JsonValue
    after: JsonValue


class OutsideText(BaseModel):
    """How the text no section holds differs: the counts are complete, the diff may be cut."""

    lines_removed: int
    lines_added: int
    unified_diff: str
    truncated: bool


class VersionComparison(BaseModel):
    """How two versions of one act differ; the wire contract stands in ``docs/mcp.md``."""

    kind: ComparisonKind
    explanation: str = ""
    source_hash_a: str | None
    source_hash_b: str | None
    renderer_version_a: int | None
    renderer_version_b: int | None
    renderer_changed: bool | None
    doc_id_a: str | None
    doc_id_b: str | None
    metadata_changes: dict[str, MetadataChange]
    text_outside_sections: OutsideText
    rendering_differences: int | None


@dataclass(frozen=True)
class Version:
    """One version of an act: its file as the corpus held it, and the renderer that wrote it."""

    markdown: str
    renderer: int | None

    @cached_property
    def header(self) -> dict[str, JsonValue]:
        return read_frontmatter(self.markdown)

    @cached_property
    def text(self) -> str:
        """Everything below the header, the title line included."""
        return strip_frontmatter(self.markdown)

    def named(self, field: str) -> str | None:
        """The header's ``field`` when it is a string."""
        value = self.header.get(field)
        return value if isinstance(value, str) else None


def with_comparison(diff: dict[str, Any], before: Version, after: Version) -> dict[str, Any]:
    """``diff``, the section diff of two versions, led by the ``comparison`` that explains it.

    Sections that only look different are no change of the law: their number takes the
    place of the list.
    """
    comparison = compare_versions(before, after, len(diff["sections"]))
    if comparison.kind == "rendering_only":
        diff = {"summary": dict.fromkeys(diff["summary"], 0), "sections": []}
    return {"comparison": comparison.model_dump(), **diff}


def compare_versions(before: Version, after: Version, differing_sections: int) -> VersionComparison:
    """How ``after`` differs from ``before``, whose section lists differ in so many entries."""
    changes = _metadata_changes(before.header, after.header)
    kind = _kind(before, after, header_moved=bool(changes))
    rendering_only = kind == "rendering_only"
    outside = _outside_difference(before, after, shown=not rendering_only)
    comparison = VersionComparison(
        kind=kind,
        source_hash_a=before.named("xml_hash"),
        source_hash_b=after.named("xml_hash"),
        renderer_version_a=before.renderer,
        renderer_version_b=after.renderer,
        renderer_changed=_differ(before.renderer, after.renderer),
        doc_id_a=before.named("id"),
        doc_id_b=after.named("id"),
        metadata_changes=changes,
        text_outside_sections=outside,
        rendering_differences=differing_sections if rendering_only else None,
    )
    listed = bool(differing_sections or changes or outside.lines_removed or outside.lines_added)
    words = _explanation(comparison, listed=listed, text_moved=before.text != after.text)
    return comparison.model_copy(update={"explanation": words})


def _explanation(comparison: VersionComparison, *, listed: bool, text_moved: bool) -> str:
    """The comparison in words, for a caller who sees the answer and not its documentation.

    A changed source with nothing listed reads like a mistake, or like a change of the
    law, and is neither.
    """
    recorded = None not in (comparison.source_hash_a, comparison.source_hash_b)
    if comparison.kind == "identical":
        return _SAME
    if comparison.kind == "rendering_only":
        return f"{_RENDERED} {_LEFT_OUT}" if text_moved else _RENDERED
    if comparison.kind == "metadata_only":
        return f"{_CHANGED} {_ONLY_HEADER}" if recorded else _ONLY_HEADER
    if not listed:
        return _ARRANGED if text_moved else _NOT_SHOWN
    words = _CHANGED if recorded else _NOT_RECORDED
    return words if comparison.renderer_changed is False else f"{words} {_MAYBE_RENDERED}"


def _kind(before: Version, after: Version, *, header_moved: bool) -> ComparisonKind:
    """The source decides first: over an unchanged source every difference is rendering.

    Where a hash is missing that is not known, and a difference counts as a change. A
    source that changed in something the file does not show is named as well.
    """
    source_moved = _differ(before.named("xml_hash"), after.named("xml_hash"))
    text_moved = before.text != after.text
    if not (text_moved or header_moved):
        return "source_changed" if source_moved else "identical"
    if source_moved is False:
        return "rendering_only"
    return "source_changed" if text_moved else "metadata_only"


def _differ(before: object, after: object) -> bool | None:
    """Whether two recorded values differ, ``None`` when one of them is not recorded."""
    return None if before is None or after is None else before != after


def _metadata_changes(
    before: dict[str, JsonValue], after: dict[str, JsonValue]
) -> dict[str, MetadataChange]:
    was, now = _said(before), _said(after)
    return {
        name: MetadataChange(before=was.get(name), after=now.get(name))
        for name in was | now
        if was.get(name) != now.get(name)
    }


def _said(header: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """The header fields that say something about the act.

    A field left out, ``null`` and an empty list say the same, nothing: a field that a
    later renderer began to write is no change while it is empty.
    """
    return {
        name: value
        for name, value in header.items()
        if name not in _NOT_METADATA and value not in (None, "", [])
    }


def _outside_difference(before: Version, after: Version, *, shown: bool) -> OutsideText:
    lines = diff_lines(_outside_sections(before.text), _outside_sections(after.text))
    kept = _whole_lines_that_fit(lines) if shown else []
    marks = collections.Counter(line[0] for line in lines[2:])
    return OutsideText(
        lines_removed=marks["-"],
        lines_added=marks["+"],
        unified_diff="\n".join(kept),
        truncated=len(kept) < len(lines),
    )


def _whole_lines_that_fit(lines: Sequence[str]) -> list[str]:
    ends = itertools.accumulate(len(line) + 1 for line in lines)
    return [line for line, end in zip(lines, ends, strict=True) if end - 1 <= MAX_DIFF_CHARS]


def _outside_sections(text: str) -> list[str]:
    """The lines no section holds, blank ones left out.

    These are the title, the chapter headings, and whatever stands before the first
    section or directly under a chapter heading. The rules are those of
    ``lovspor.mcp._parse_sections``; a test holds the two together.
    """
    outside: list[str] = []
    inside = False
    for line in text.split("\n"):
        if ANY_HEADING.match(line):
            inside = _opens_section(line)
        if not inside and line.strip():
            outside.append(line)
    return outside


def _opens_section(heading: str) -> bool:
    if parse_section_heading(heading) is not None:
        return True
    return not heading.startswith(_CHAPTER) and block_id(heading) != ""


def diff_lines(before: Sequence[str], after: Sequence[str]) -> list[str]:
    """The lines of a deterministic unified diff, none when both sides are the same."""
    return list(difflib.unified_diff(before, after, fromfile="before", tofile="after", lineterm=""))
