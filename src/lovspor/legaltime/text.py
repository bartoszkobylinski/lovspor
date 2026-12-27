"""Text grammar shared by the replay: ordinals, dates, act citations, sentences.

Every function here is deterministic and pure. Nothing guesses: an ordinal
word outside the table, a date outside the month table, or a citation without
a day-month-year is ``None`` to the caller, which then records a gap.
"""

import re
from datetime import date

ORDINALS: dict[str, int] = {
    "første": 1, "fyrste": 1, "annet": 2, "andre": 2, "tredje": 3, "fjerde": 4,
    "femte": 5, "sjette": 6, "sjuende": 7, "syvende": 7, "åttende": 8, "niende": 9,
    "tiende": 10, "ellevte": 11, "tolvte": 12, "trettende": 13, "fjortende": 14,
    "femtende": 15, "sekstende": 16, "syttende": 17, "attende": 18, "nittende": 19,
    "tjuende": 20,
}  # fmt: skip
ORDINAL_ALT = "|".join(sorted(ORDINALS, key=len, reverse=True))

MONTHS: dict[str, int] = {
    "januar": 1, "februar": 2, "mars": 3, "april": 4, "mai": 5, "juni": 6,
    "juli": 7, "august": 8, "september": 9, "oktober": 10, "november": 11,
    "desember": 12,
}  # fmt: skip
_MONTH_ALT = "|".join(sorted(MONTHS, key=len, reverse=True))
DATE = re.compile(rf"\b(\d{{1,2}})\.\s*({_MONTH_ALT})\s+(\d{{4}})\b", re.I)
ACT_CITATION = re.compile(
    rf"\blov\s+(\d{{1,2}})\.\s*({_MONTH_ALT})\s+(\d{{4}})(?:\s+nr\.\s*(\d+))?", re.I
)
_SECTION_LABEL = re.compile(
    r"§\s*(\d+(?:[A-Z]|\s[A-Z](?=-))?(?:-\d+)?)\s*([a-hj-zæøå](?![a-zæøå]))?"
)
_CHAPTER_LABEL = re.compile(r"\b[Kk]apit(?:te)?l\s+(\d+)\s*([A-Za-z])?(?![\wæøå])")
_ABBREVIATIONS = frozenset(
    {
        "jf",
        "nr",
        "mv",
        "bl.a",
        "f.eks",
        "kap",
        "pkt",
        "mfl",
        "osv",
        "ca",
        "evt",
        "dvs",
        "m.m",
        "m.v",
    }
)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-ZÆØÅ«§(\d])")
_ITEM_NUMBER = re.compile(r"\d{1,3}\.")  # ``23.`` opening a numbered intro is not a sentence
_DOTS_ONLY = re.compile(r"\.+")  # a form's fill-in line has no word to end a sentence (#937)
_WHITESPACE = re.compile(r"\s+")


def collapse(text: str) -> str:
    """Whitespace-collapse and strip; the only normalisation applied to text."""
    return _WHITESPACE.sub(" ", text).strip()


def ordinal(word: str) -> int | None:
    return ORDINALS.get(word.lower())


def parse_date(text: str) -> date | None:
    """The first ``D. måned YYYY`` in ``text``; None when there is none or it is no calendar day.

    None does not mean "no date": ``31. februar 2025`` is written but unreadable (#1120), so
    a caller asking whether a sentence states a date asks ``names_date``.
    """
    match = DATE.search(text)
    if match is None:
        return None
    try:
        return date(int(match.group(3)), MONTHS[match.group(2).lower()], int(match.group(1)))
    except ValueError:
        return None


def names_date(text: str) -> bool:
    """Whether ``text`` writes a ``D. måned YYYY`` at all, readable as a calendar day or not."""
    return DATE.search(text) is not None


def act_refid(text: str) -> str | None:
    """``lov/YYYY-MM-DD[-N]`` for the first act citation in ``text``."""
    match = ACT_CITATION.search(text)
    if match is None:
        return None
    day, month, year, number = match.groups()
    refid = f"lov/{int(year):04d}-{MONTHS[month.lower()]:02d}-{int(day):02d}"
    return refid if number is None else f"{refid}-{int(number)}"


def section_key(label: str) -> str | None:
    """``"§ 88 a"`` → ``"§88a"``, the ``data-name`` form the documents use."""
    match = _SECTION_LABEL.search(label)
    if match is None:
        return None
    number, letter = match.groups()
    return f"§{number.replace(' ', '')}{letter or ''}"  # ``§ 9 A-1`` is keyed ``§9A-1``


def section_key_of(label: str) -> str:
    """``section_key`` for a label the caller's own grammar already matched."""
    key = section_key(label)
    if key is None:
        raise ValueError(f"not a section label: {label!r}")
    return key


def chapter_key(text: str) -> str | None:
    """``"Kapittel 9 A. Ettervern"`` → ``"kap9a"``, the ``data-name`` form of a chapter section."""
    match = _CHAPTER_LABEL.search(text)
    if match is None:
        return None
    number, letter = match.groups()
    return f"kap{number}{(letter or '').lower()}"


_CHAPTER_RANGE = re.compile(r"\b(\d+)\s+til\s+(\d+)\b(?!\s*[A-Za-zÆØÅæøå]\b)")


def chapter_in_range(sentence: str, chapter: str) -> bool:
    """``kap22`` inside ``Nye kapitler 21 til 23``; a lettered or unread range proves nothing."""
    match = _CHAPTER_RANGE.search(sentence)
    number = chapter.removeprefix("kap")
    if match is None or not number.isdigit():
        return False
    return int(match.group(1)) <= int(number) <= int(match.group(2))


def section_sort_key(key: str) -> tuple[int, int, str]:
    """Order ``§88`` < ``§88a`` < ``§89``; chapter-numbered ``§8-7`` by both parts."""
    match = re.fullmatch(r"§(\d+)([A-Z]?)(?:-(\d+))?([a-zæøå]?)", key)
    if match is None:
        return (10**9, 0, key)
    first, capital, second, letter = match.groups()
    return (int(first), int(second or 0), f"{capital}{letter}")


def _ends_with_abbreviation(sentence: str) -> bool:
    last = sentence.rstrip(".").split()[-1].lower()
    return last in _ABBREVIATIONS


def _joins_next(piece: str) -> bool:
    """A leading dots-only piece or item number, or an abbreviation, proves no boundary."""
    if _DOTS_ONLY.fullmatch(piece) or _ITEM_NUMBER.fullmatch(piece):
        return True
    return _ends_with_abbreviation(piece)


def split_sentences(text: str) -> list[str]:
    """Split a ledd into punktum; abbreviations, ordinals, item numbers and dots never split."""
    parts: list[str] = []
    for piece in _SENTENCE_END.split(collapse(text)):
        if parts and _joins_next(parts[-1]):
            parts[-1] = f"{parts[-1]} {piece}"
        else:
            parts.append(piece)
    return parts
