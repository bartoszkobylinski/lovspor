"""The date and number of an act: as a citation writes them, and as its document id holds them.

A name alone does not always say which act is meant. ``straffeloven av 22. mai 1902 nr. 10``
is not the act that is called so today, and the document id of that one, ``nl-20050520-028``,
shows it.
"""

import re
from typing import NamedTuple

_MONTHS = {
    **{"jan": 1, "feb": 2, "mar": 3, "apr": 4, "mai": 5, "may": 5, "jun": 6, "jul": 7},
    **{"aug": 8, "sep": 9, "okt": 10, "oct": 10, "nov": 11, "des": 12, "dec": 12},
}
_IN_WORDS = rf"(\d{{1,2}})\.?\s+({'|'.join(_MONTHS)})[a-z]*\.?\s+(\d{{4}})"
_IN_FIGURES = r"(\d{1,2})\.(\d{1,2})\.(\d{4})"
_ISO = r"(\d{4})-(\d{2})-(\d{2})(?:-(\d+))?"
_YEAR = r"\b(?:1[6-9]|20)\d\d\b(?!-)"

ACT_NUMBER = r"\bn[ro]\.?\s*(\d+)"
"""``nr. 14``, the number an act has in its year."""

DATED = re.compile(
    rf"""(?<![^\W\d_]-)  # part of a slug: endringslov-til-skatteloven-2026
         (?P<kind>(?<![\w-])(?:(?:lov|forskrift)[\s/-]+|for-))?
         (?:\b(?:av|fr[aå]|of)\s+)?
         (?P<said>(?:{ACT_NUMBER}\s+(?:av|of)\s+)?
                  (?:(?P<full>(?<!\d)(?:{_IN_WORDS}|{_IN_FIGURES}|{_ISO})(?!\d))|{_YEAR})
                  (?:,?\s+{ACT_NUMBER})?)""",
    re.IGNORECASE | re.VERBOSE,
)
"""``lov av 26. mars 1999 nr. 14``, ``LOV-1999-03-26-14``, ``(26.03.1999 nr 14)``, ``av 1999``."""

_DOC_ID = re.compile(r"(nl|sf)-(\d{4})(\d{2})(\d{2})-(\d+)")


class ActDate(NamedTuple):
    """What identifies an act beside its name. ``None`` is a part that was not given."""

    year: int | None
    month: int | None
    day: int | None
    number: int | None
    is_law: bool | None = None
    """``False`` for a regulation, which may have the date and number of a law."""

    def agrees_with(self, own: "ActDate") -> bool:
        """Whether every part that was given is the same in ``own``."""
        return all(given in (None, part) for given, part in zip(self, own, strict=True))

    def __str__(self) -> str:
        date = f"{self.year}-{self.month:02}-{self.day:02}"
        kind = "law" if self.is_law else "regulation"
        return f"the {kind} of {date}" + (f" nr. {self.number}" if self.number else "")


def act_date(doc_id: str) -> ActDate | None:
    """The date and number in a document id; an act without a number has the number 0."""
    parts = _DOC_ID.match(doc_id)
    if parts is None:
        return None
    kind, year, month, day, number = parts.groups()
    return ActDate(int(year), int(month), int(day), int(number), kind == "nl")


def date_said(words: str, kind: str | None = None) -> ActDate:
    """The date and number in the words of a citation, ``nr. 14`` alone included.

    ``kind`` is the word before them, ``lov`` or ``forskrift``, if there is one.
    """
    is_law = kind.lower().startswith("lov") if kind else None
    return _date_said(words)._replace(is_law=is_law)


def _date_said(words: str) -> ActDate:
    number = re.search(ACT_NUMBER, words, re.IGNORECASE)
    given = int(number[1]) if number else None
    if found := re.search(_IN_WORDS, words, re.IGNORECASE):
        return ActDate(int(found[3]), _MONTHS[found[2].lower()], int(found[1]), given)
    if found := re.search(_IN_FIGURES, words):
        return ActDate(int(found[3]), int(found[2]), int(found[1]), given)
    if found := re.search(_ISO, words):
        year, month, day = map(int, found.groups()[:3])
        return ActDate(year, month, day, int(found[4]) if found[4] else given)
    year_alone = re.search(_YEAR, words)
    return ActDate(int(year_alone[0]) if year_alone else None, None, None, given)
