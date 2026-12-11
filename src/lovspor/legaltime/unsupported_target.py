"""The provisions an unsupported instruction names, so their own state says why (#1265).

An instruction outside the grammar has no address: the replay files it at act level (ADR-0020
D7). Its sentence often still names where it was aimed, ``§ 12-7 andre og nytt tredje ledd
skal lyde:`` or ``Kapittel 10 skal lyde:``. Those provisions carry the problem as well, never
instead. Marking a provision the sentence names only in passing adds a problem and takes none
away, so every § label is read (with the text grammar) and every provision of a named chapter.
"""

import re
from collections.abc import Mapping

from lovspor.legaltime.document import Document
from lovspor.legaltime.instructions import Operation
from lovspor.legaltime.text import chapter_key, section_key

_CHAPTER = re.compile(r"\b[Kk]apit(?:te)?l\s+\d+(?:\s*[A-Za-z](?![\wæøå]))?")


def named_targets[T](op: Operation, baseline: Document, provisions: Mapping[str, T]) -> list[T]:
    """Its addressed provision, if any, then those its sentence names by § label or chapter."""
    sentence = op.instruction
    sections = {section_key("§" + rest) for rest in sentence.split("§")[1:]}
    chapters = {chapter_key(m.group(0)) for m in _CHAPTER.finditer(sentence)} - {None}
    in_chapters = {p.key for p in baseline.provisions if p.chapter in chapters}
    keys = [op.address.section, op.destination]
    keys += [p.key for p in baseline.provisions if p.key in sections | in_chapters]
    keys += sorted(k for k in sections if k is not None)  # inserted since enactment
    return [provisions[key] for key in dict.fromkeys(keys) if key and key in provisions]
