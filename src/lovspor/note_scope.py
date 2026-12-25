"""Which heading an amendment note belongs to, decided when an answer is made.

A note belongs to the nearest heading above it, of any kind. The parser
(:mod:`lovspor.temporal`) leaves a section only at the next ``§``, or at a ``##`` heading that
begins with ``Kapittel``, ``Kap.`` or ``Del``, so a note under ``### Kapittel 16. (Opphevet)``
has the label of the last section before that chapter, and the repeal of the chapter reads as
the repeal of that section.

The parser stays as it is: its version, and the attestations recorded for it (ADR-0012),
stand for the notes and events it finds, and those are the same here. Only the label they
are served under changes, in two places:
:func:`lovspor.temporal_events.derive_served_layer` and :func:`lovspor.temporal.build_notice`.
"""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, NamedTuple, Protocol, Self

from lovspor.headings import (
    ANY_HEADING,
    block_id,
    canonical_section_id,
    is_block_id,
    parse_section_heading,
)

__all__ = [
    "DOCUMENT_LEVEL",
    "PROVISION_RULE",
    "Heading",
    "headings_by_line",
    "relabelled",
    "section_label",
]

DOCUMENT_LEVEL = "(document)"
"""The label of a note above the first heading: the title itself was amended."""

PROVISION_RULE = "nearest_heading"
"""How an answer says which rule made its labels. Answers without it have the parser's."""


class Heading(NamedTuple):
    """One heading: the label of the notes under it, and its id in ``list_sections``.

    A ``##`` heading that is not a ``§`` has no id there, so none here.
    """

    label: str
    section_id: str | None


class _Labelled(Protocol):
    """An event, a never-in-force marker or a problem."""

    provision: str
    source_line: int

    def model_copy(self, *, update: Mapping[str, Any]) -> Self: ...


def headings_by_line(markdown: str, start: str = DOCUMENT_LEVEL) -> list[Heading]:
    """The heading every line stands under, itself included; ``start`` labels the lines
    above the first one."""
    heading = Heading(start, None)
    headings: list[Heading] = []
    for line in markdown.splitlines():
        if ANY_HEADING.match(line):
            heading = _heading(line)
        headings.append(heading)
    return headings


def relabelled[T: _Labelled](items: Iterable[T], headings: Sequence[Heading]) -> list[T]:
    """The items, each with the label of the heading its line stands under."""
    return [
        item.model_copy(update={"provision": headings[item.source_line - 1].label})
        for item in items
    ]


def section_label(section: Mapping[str, Any]) -> str:
    """The label of one section as ``get_section`` returns it."""
    section_id: str = section["section_id"]
    return _label(section["heading"]) if is_block_id(section_id) else f"§ {section_id}"


def _heading(line: str) -> Heading:
    text = line.partition(" ")[2].strip()
    section = parse_section_heading(line)
    if section is not None:
        return Heading(_label(text), canonical_section_id(section[0]))
    return Heading(_label(text), None if line.startswith("## ") else block_id(text) or None)


def _label(heading: str) -> str:
    """The words of a heading; of a ``§`` heading those before the first dot, as in the
    parser's own label."""
    return heading.partition(".")[0] if heading.startswith("§") else heading
