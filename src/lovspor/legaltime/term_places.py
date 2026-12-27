"""Where a section-scoped term substitution reaches, and its whole-word replacement.

Moved out of ``replay`` unchanged (#1196 Stage B needed the room); ``replay`` re-exports them.
"""

import re

from lovspor.legaltime.text import ORDINAL_ALT, ordinal

_SECTION_REF = re.compile(r"§\s*(\d+(?:[A-Z]|\s[A-Z](?=-))?(?:-\d+)?)\s*([a-hj-zæøå](?![a-zæøå]))?")
_LEDD_REF = re.compile(
    rf"\b((?:{ORDINAL_ALT})(?:\s*,\s*(?:{ORDINAL_ALT}))*(?:\s+(?:og|til)\s+(?:{ORDINAL_ALT}))?)\s+ledd\b",
    re.I,
)
_ORDINAL_WORD = re.compile(ORDINAL_ALT, re.I)


def _locations(text: str) -> list[tuple[str, frozenset[int]]]:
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


def _word_pattern(word: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\wæøåÆØÅ]){re.escape(word)}(?![\wæøåÆØÅ])")


def _replace_words(value: str, old: str, new: str) -> str:
    """Whole-word replacement of ``old`` and its capitalised form, outside markup tags."""
    pairs = ((old, new), (old[:1].upper() + old[1:], new[:1].upper() + new[1:]))
    pieces = re.split(r"(<[^>]*>)", value)
    for index, piece in enumerate(pieces):
        if piece.startswith("<"):
            continue
        replaced = piece
        for before, after in pairs:
            replaced = _word_pattern(before).sub(after, replaced)
        pieces[index] = replaced
    return "".join(pieces)
