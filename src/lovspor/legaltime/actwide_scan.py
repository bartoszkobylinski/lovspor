"""The text rules of a term substitution across listed acts (ADR-0020 Addendum 1, rule 2).

Only the old forms the statute quotes are replaced, character for character, as whole words:
the character before and after is not a letter or a digit. Another capital, an inflection or
an alias is an *unlisted form*, found by a closed scan of stems the owner accepted for the
exact pair list (Addendum 1, owner acceptance 2026-12-10). A pair list with no accepted scan
cannot prove that it found every form, so it is never applied (``closed_scan`` is None).
"""

import re

from lovspor.legaltime import actwide
from lovspor.legaltime.document import Frozen

Pairs = tuple[tuple[str, str], ...]

_LOV_2022_06_10_39_II: Pairs = (
    ("friskolelova", "privatskolelova"),
    (
        "lov 4. juli 2003 nr. 84 om frittståande skolar",
        "lov 4. juli 2003 nr. 84 om private skolar med rett til statstilskot (privatskolelova)",
    ),
    ("friskolelovas", "privatskolelovas"),
    ("frittstående skoler", "skoler godkjent etter privatskolelova"),
    ("friskolar", "skolar godkjent etter privatskolelova"),
)
_ACCEPTED: dict[Pairs, tuple[str, ...]] = {_LOV_2022_06_10_39_II: ("friskol", "frittst")}
_QUOTE = re.compile(r"«([^«»]+)»")
_TAG = re.compile(r"(<[^>]*>)")


class Hits(Frozen):
    """What one text holds: occurrences per pair, unlisted forms, listed ones inside «…»."""

    listed: tuple[int, ...]
    unlisted: tuple[str, ...]
    quoted: int


def pairs(instruction: str) -> Pairs:
    """The «old» → «new» pairs of an intro Stage A reads whole; ``()`` for any other text."""
    if actwide.GRAMMAR.match(instruction) is None:
        return ()
    terms = _QUOTE.findall(instruction)
    return tuple(zip(terms[::2], terms[1::2], strict=True))


def closed_scan(listed: Pairs) -> tuple[str, ...] | None:
    """The stems the owner accepted as a closed scan for exactly this pair list, or None."""
    return _ACCEPTED.get(listed)


def _listed_pattern(listed: Pairs) -> re.Pattern[str]:
    olds = sorted({old for old, _ in listed}, key=len, reverse=True)
    return re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, olds)) + r")(?!\w)")


def scan(text: str, listed: Pairs, stems: tuple[str, ...]) -> Hits:
    """Count each listed form, and every stem hit that no listed occurrence accounts for."""
    index = {old: k for k, (old, _) in enumerate(listed)}
    counts = [0] * len(listed)
    spans: list[tuple[int, int]] = []
    for match in _listed_pattern(listed).finditer(text):
        counts[index[match.group(0)]] += 1
        spans.append(match.span())
    quoted = _quoted(text, spans)
    stem = re.compile(r"\w*(?:" + "|".join(map(re.escape, stems)) + r")\w*", re.I)
    unlisted = tuple(
        m.group(0)
        for m in stem.finditer(text)
        if not any(s[0] <= m.start() and m.end() <= s[1] for s in spans)
    )
    return Hits(listed=tuple(counts), unlisted=unlisted, quoted=quoted)


def _quoted(text: str, spans: list[tuple[int, int]]) -> int:
    """Occurrences inside «…», nested ones included; every one when the quotes do not balance.

    A quotation that opens in one ledd and closes in another leaves both unbalanced, so an
    occurrence in either can never be taken for the act's own words.
    """
    depth, before = 0, []
    for char in text:
        before.append(depth)
        depth += (char == "«") - (char == "»")
        if depth < 0:
            return len(spans)
    if depth:
        return len(spans)
    return sum(1 for start, _ in spans if before[start] > 0)


def replace(text: str, listed: Pairs, markup: bool = False) -> tuple[str, tuple[int, ...]]:
    """Every listed form replaced at once, never a replacement's own output; counts per pair.

    With ``markup`` only text between tags is touched: a form split by a tag is not matched,
    and the caller's count comparison shows it.
    """
    index = {old: k for k, (old, _) in enumerate(listed)}
    counts = [0] * len(listed)
    pattern = _listed_pattern(listed)

    def swap(match: re.Match[str]) -> str:
        counts[index[match.group(0)]] += 1
        return listed[index[match.group(0)]][1]

    pieces = _TAG.split(text) if markup else [text]
    out = "".join(p if p.startswith("<") and markup else pattern.sub(swap, p) for p in pieces)
    return out, tuple(counts)
