"""When a temporary amending law's parts lapse, as its own clause states it (#1116).

``Del I til X i loven oppheves 1. juli 2023.`` (lov/2022-06-10-35 XI) ends the wording those
parts announced. It dates no commencement, so it leaves the law's commencement readable, and
every operation of a part it names carries the day it lapses (``lapsed`` owes it from then on).

The shape is closed: whole parts of the law itself, and one full date. A part the law does not
have, an impossible or missing date, or any tail is not read (``ends_itself``): the sentence stays
one outside the grammar, which leaves every operation of the law unresolved.
"""

import re
from datetime import date

from lovspor.legaltime.document import Document
from lovspor.legaltime.instructions import Operation
from lovspor.legaltime.scopes import _PART_LIST, _ROMAN, _part_labels
from lovspor.legaltime.text import parse_date, split_sentences

_SUNSET = re.compile(
    rf"^(?:\(\d+\)\s*)?Del\s+{_PART_LIST}\s+i\s+(?:loven|lova)(?:\s+her)?\s+"
    r"(?:oppheves|opphevast|blir\s+oppheva|vert\s+oppheva)\s+"
    r"(?P<when>\d{1,2}\.\s*[a-zæøå]+\s+\d{4})\.?$",
    re.I,
)
_ENDS_ITSELF = re.compile(
    r"^(?:\(\d+\)\s*)?(?:Del\s[^.:]*?\si\s+)?(?:loven|lova)(?:\s+her)?\s+"
    r"(?:oppheves|opphevast|blir\s+oppheva|vert\s+oppheva)\b",
    re.I,
)


def ends_itself(sentence: str) -> bool:
    """The law, or parts of it, stop applying: never prose, whether or not a day is stated."""
    return _ENDS_ITSELF.match(sentence) is not None


def sunset(document: Document, sentence: str) -> dict[str, date]:
    """The day each part the sentence names lapses; empty when the sentence is not read."""
    match = _SUNSET.match(sentence)
    when = parse_date(match.group("when")) if match else None
    if match is None or when is None:
        return {}
    labels = _part_labels(match.group("parts"))
    printed = {p.upper() for p in re.findall(_ROMAN, match.group("parts"))}
    known = {part.label.upper() for part in document.parts}
    if not printed <= set(labels) or not set(labels) <= known:
        return {}  # a run the part order does not reach, or a part the law does not have
    return dict.fromkeys(labels, when)


def commencing(document: Document, sentences: list[str]) -> list[str]:
    """The clause sentences left to read for commencement: all but the sunsets read here."""
    return [sentence for sentence in sentences if not sunset(document, sentence)]


def lapses(
    document: Document, clauses: tuple[str, ...], operations: tuple[Operation, ...]
) -> dict[str, date]:
    """Operation id → the day its part lapses; the earliest when two sentences name the part."""
    ends: dict[str, date] = {}
    for sentence in (s for clause in clauses for s in split_sentences(clause)):
        for part, when in sunset(document, sentence).items():
            ends[part] = min(when, ends.get(part, when))
    return {op.id: ends[op.part.upper()] for op in operations if op.part.upper() in ends}
