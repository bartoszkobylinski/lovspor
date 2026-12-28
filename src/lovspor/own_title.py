"""The title of an act beside its slug: the two together are one name of it.

``Forskrift om rentesats etter folketrygdloven § 22-17 (forskrift-om-rentesats) § 1`` names one
act and one ``§``. The act, the date and the ``§`` that a title names inside are no part of the
citation, if it is the title that the corpus has for the act of that slug, letter for letter.
The ``§ 1`` can stand between the two as well, and the slug can be first.
"""

import re
from collections.abc import Collection, Iterator, Sequence
from typing import NamedTuple

from lovspor.headings import RUNNING_SECTION_ID
from lovspor.marked_text import SLUG_CHARACTER
from lovspor.slug_index import SlugIndex

_WITHOUT_A_WIDTH = (0xAD, 0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF)
"""The soft hyphen, and what a web page has between two characters."""
_PLAIN = {
    **{0: " ", 1: " ", 2: " ", 3: " ", 0x2010: "-", 0x2011: "-"},
    **dict.fromkeys(_WITHOUT_A_WIDTH),
}
"""Hyphens a word processor writes: ``5\u201112`` is ``5-12``, not § 5."""

_LINE = re.compile(
    r"(?P<goes_on>\b(?i:i(?!\s*\n\s*\n)|in|of|av|til|om|for|etter|den|det|the|nye?|gamle|gammel"
    r"|gjeldende|[^\W\d_]+ske|og|eller|jfr?\.?)\s*\n)"
    r"|\n\s*(?:\n\s*|(?=[^\w§\n]*[A-ZÆØÅ§]|[*\u2022\u2013-]\s))"
)
"""Where a line begins anew: behind an empty one, with a capital or a ``§``, whatever signs stand
before it, or with the mark of a list. Before a small letter the one above goes on. So does one
that ends in a word that calls for the next: ``§ 1 i``, ``den gamle``. Before an empty line the
``i`` is the letter of the number."""

_SLUG = re.compile(rf"{SLUG_CHARACTER}+", re.IGNORECASE)
_BETWEEN = " ,:;([\u2013\u2014-"
"""The signs that may stand between the two. A full stop can be the last letter of a title."""
_SIGNS = re.escape(_BETWEEN.strip())
_SECTION = rf"(§ ?{RUNNING_SECTION_ID.pattern})( ?[{_SIGNS}][{_SIGNS} ]*)"
_SECTION_BEFORE = re.compile(_SECTION, re.IGNORECASE)
_SECTION_BEHIND = re.compile(rf"[{_SIGNS} ]*{_SECTION}", re.IGNORECASE)
_NOTHING_MORE = re.compile(r"[)\]]|\.?$")
"""What may follow the title when the slug is first: a longer one can begin with it."""


class _Name(NamedTuple):
    """A title and the slug of its act, where they stand in a text."""

    start: int
    end: int
    slug: str
    written: str
    section: str
    """The ``§`` between the two, which is no part of the name."""


def plain(text: str) -> str:
    """``text`` on one line, with one kind of blank and one kind of hyphen. Between two lines
    stands a ``|``, like the one between the cells of a table."""
    lines = _LINE.sub(lambda line: line["goes_on"] or " | ", text.translate(_PLAIN))
    return " ".join(lines.split())


def joined_with_titles(text: str, states: Sequence[Collection[str]]) -> tuple[str, dict[str, str]]:
    """``text`` with the slug alone where the title of its act stands beside it, and what stood
    there for each such slug.

    ``states`` are the slugs of one or more corpus states. The first that has a slug says what it
    means, and only a slug index knows the title.
    """
    found = [_name_at(text, word, states) for word in _SLUG.finditer(text)]
    names: dict[str, str] = {}
    pieces, read_to = [], 0
    # The longer first: a title can end in the title and the slug of another act.
    for name in sorted(filter(None, found), key=lambda name: (name.start, -name.end)):
        if name.start >= read_to:
            names[name.slug] = name.written
            pieces += [text[read_to : name.start], name.slug, name.section]
            read_to = name.end
    return "".join([*pieces, text[read_to:]]), names


def _name_at(text: str, word: re.Match[str], states: Sequence[Collection[str]]) -> _Name | None:
    """The title that ``word`` stands beside or in, if it is the one of the act of that slug."""
    slug = word[0].lower()
    known = next((slugs for slugs in states if slug in slugs), None)
    if not isinstance(known, SlugIndex):
        return None
    title = plain(known[slug][1].title or "")
    for read, at, section in _readings(text, word, title) if title else ():
        place = _place(read, at, slug, title)
        if place is not None and not known.shares_its_title(slug):
            start, end = place
            return _Name(start, end + len(text) - len(read), slug, read[start:end], section)
    return None


def _readings(text: str, word: re.Match[str], title: str) -> Iterator[tuple[str, int, str]]:
    """``text`` as it is, and without the ``§`` right before ``word`` or right behind it: each
    time with the place of the word in it and the ``§`` that was left out.

    With the one before it left out the word is read in brackets, the ones that ``title`` has
    if it holds the word itself: ``Forskrift til designloven (designforskriften)``.
    """
    start, end = word.span()
    yield text, start, ""
    sign = max(text.rfind("§", 0, start), 0)
    if section := _SECTION_BEFORE.fullmatch(text, sign, start):
        before = text[:sign].rstrip(_BETWEEN)
        rest = text[_closed(text, end, section[2]) :]
        first, last = "[]" if f"[{word[0]}]".lower() in title.lower() else "()"
        yield f"{before} {first}{word[0]}{last}{rest}", len(before) + 2, f" {section[1]}"
    section = _SECTION_BEHIND.match(text, end)
    if section and _NOTHING_MORE.match(text, section.end() + len(title)):
        yield text[:end] + text[section.end(1) :], start, f" {section[1]}"


def _place(text: str, at: int, slug: str, title: str) -> tuple[int, int] | None:
    """Where ``title`` and the slug at ``at`` stand, with no more than signs between the two, or
    where the title does that holds the slug itself: ``Lov om arv (arveloven)``."""
    end_of_slug = at + len(slug)
    before = len(text[:at].rstrip(_BETWEEN))
    behind = len(text) - len(text[end_of_slug:].lstrip(_BETWEEN))
    # Behind the first letter of the slug, where no title begins, if it does not hold the slug.
    around = at - title.lower().find(slug)
    for start in (before - len(title), behind, around):
        end = start + len(title)
        # A hyphen goes on with the word: forvaltningsloven does not end in forvaltningsloven-fvl.
        is_whole = not (text[:start][-1:].isalnum() or re.match(r"[^\W_]|-", text[end:]))
        if start >= 0 and is_whole and text[start:end].lower() == title.lower():
            first, last = min(start, at), max(end, end_of_slug)
            return first, _closed(text, last, text[end:at] + text[end_of_slug:start])
    return None


def _closed(text: str, end: int, between: str) -> int:
    """``end``, or the place behind the bracket there, if ``between`` opens one."""
    opened = re.search(r"[(\[]", between)
    return end + (opened is not None and text[end : end + 1] in {")", "]"})
