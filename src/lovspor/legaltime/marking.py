"""Which provisions an operation is aimed at, and which ones its failure marks.

An operation with an address is aimed at the provisions it names: its section,
its destination, or the locations a term substitution lists. An operation the
grammar could not read has no address, but its sentence may still open with
the unit it is aimed at (``§ 12-7 andre og nytt tredje ledd skal lyde:``,
``Kapittel 10 skal lyde:``). When such an operation fails, those provisions are
marked too, so none of them can verify on its own merits (#1098). The marking
only ever adds problems: it never decides what applies.
"""

import re
from collections.abc import Mapping

from lovspor.legaltime.instructions import Operation
from lovspor.legaltime.text import ORDINAL_ALT, chapter_key, ordinal

_SECTION_REF = re.compile(r"§\s*(\d+(?:[A-Z]|\s[A-Z](?=-))?(?:-\d+)?)\s*([a-hj-zæøå](?![a-zæøå]))?")
_LEDD_REF = re.compile(
    rf"\b((?:{ORDINAL_ALT})(?:\s*,\s*(?:{ORDINAL_ALT}))*(?:\s+(?:og|til)\s+(?:{ORDINAL_ALT}))?)\s+ledd\b",
    re.I,
)
_ORDINAL_WORD = re.compile(ORDINAL_ALT, re.I)
_OPENS_WITH_SECTION = re.compile(r"^(?:I\s+)?§")
_OPENS_WITH_CHAPTER = re.compile(r"^(?:I\s+)?[Kk]apit(?:te)?l\s+\d")
_HEADING = re.compile(r"overskrift", re.I)  # a chapter heading is not its sections' text


def locations(text: str) -> list[tuple[str, frozenset[int]]]:
    """``§ 14 andre ledd tredje punktum og sjette ledd, § 15`` → [(§14, {2, 6}), (§15, {})]."""
    places: list[tuple[str, frozenset[int]]] = []
    chunks = list(_SECTION_REF.finditer(text))
    for index, match in enumerate(chunks):
        tail = text[match.end() : chunks[index + 1].start() if index + 1 < len(chunks) else None]
        ledd = frozenset(n for phrase in _LEDD_REF.findall(tail) for n in _ledd_numbers(phrase))
        places.append((f"§{match.group(1).replace(' ', '')}{match.group(2) or ''}", ledd))
    return places


def _ledd_numbers(phrase: str) -> list[int]:
    """``tredje og fjerde`` → [3, 4]; ``andre til femte`` → [2, 3, 4, 5]."""
    numbers = [n for word in _ORDINAL_WORD.findall(phrase) if (n := ordinal(word)) is not None]
    bounds = 2  # "andre til femte" names the two ends of a range
    if " til " in phrase and len(numbers) == bounds:
        return list(range(numbers[0], numbers[1] + 1))
    return numbers


def target_keys(op: Operation) -> list[str]:
    """The section keys an operation's address is aimed at, present in the state or not."""
    if op.kind == "substitute_term":
        return [k for k, _ in locations(op.locations)]
    return [k for k in (op.address.section, op.destination) if k]


def named(op: Operation) -> bool:
    """The operation names the provision it is aimed at, present in the state or not."""
    if op.kind == "substitute_term":
        return bool(locations(op.locations))
    return bool(op.address.section or op.destination)


def stated_keys(op: Operation, chapters: Mapping[str, str | None]) -> list[str]:
    """The keys of ``chapters`` (section key → chapter) an address-less sentence opens by naming.

    ``§ X …`` names every section the sentence cites; ``Kapittel N skal lyde:`` names
    every section of chapter N. A chapter heading instruction names no section text,
    and an operation with an address names nothing here: its address already does.
    """
    if named(op):
        return []
    sentence = op.instruction.strip()
    if _OPENS_WITH_SECTION.match(sentence):
        cited = {k for k, _ in locations(sentence)}
        return [k for k in chapters if k in cited]
    if _OPENS_WITH_CHAPTER.match(sentence) and not _HEADING.search(sentence):
        chapter = chapter_key(sentence)
        return [k for k, c in chapters.items() if chapter is not None and c == chapter]
    return []
