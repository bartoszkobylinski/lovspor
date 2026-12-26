"""A citation with one sign for each name of its act and for its ``§``, and what the patterns
that read one are made of.

Marked are :data:`ACT` where the act is named, :data:`SECTION` where its ``§`` is, and what is
not what it looks like: an :data:`IN` that is no letter, a :data:`WORD` that is no abbreviation.
"""

import re

from lovspor.act_date import DATED, ActDate, date_said

# Control characters, which are removed from the citation itself.
ACT = "\x00"
SECTION = "\x01"
IN = "\x02"
"""Before an ``i`` that is no letter of the number."""
WORD = "\x03"
"""Before a word that some act has for its abbreviation, and before the dot of it."""
GONE = "\n"
"""For each letter that is taken out, so that the others keep their places. A citation has one
line."""

EDGES = " ,;:?!«»\"'`“”\u2018\u2019\u2013\u2014-"
SLUG_CHARACTER = r"[a-z0-9æøåäöü-]"
NAME = re.compile(rf"{SLUG_CHARACTER}+(?:\.(?:-{SLUG_CHARACTER}+)?)?", re.IGNORECASE)
"""One word that may name an act: ``arveloven``, ``strl.``, ``strl.-forskriften``."""

NO_WORD = rf"(?:[^\w{ACT}{SECTION}]|_)*"
OPENING = r"[\[`'«\"“”„\u2018\u2019*_]*"
PART = r"(?:pkt\.|(?:ledd|punktum|punkt|pkt|setning|strekpunkt|avsnitt)\b)"

KIND_OF_ACT = r"(?:lov|forskr(?:ift)?|reglement|instruks)"
_OF_WHAT = r"\s+(?:om|um|som|til|for|angående|vedrørende)\b"
_NUMBERED = r"(?:\s+(?:nr\.?\s*)?\d[\d./-]*)*"
TITLE = (
    r"(?<![\w-])(?:(?:midlertidig|mellombels)\s+)?"
    rf"(stortingsvedtak|{KIND_OF_ACT})(?:en|et|er|a)?\.?{_NUMBERED}"
    rf"(?:\s+\([^(){ACT}{SECTION}]*\))?{_OF_WHAT}"
)
"""How a title begins: ``Lov om``, ``den nye loven om``, ``lov nr. 47 om``, ``Forskrift til``,
``Forskrift (ordensregler) for``."""
_TITLE_GOES_ON = re.compile(_OF_WHAT, re.IGNORECASE)

_LAST_CHANGE = re.compile(
    rf",?\s*(?:som\s+)?(?:sist\s+)?\bendret\s+(?:ved\s+)?(?:{DATED.pattern}),?", DATED.flags
)
"""``ACT, sist endret ved lov 17. juni 2016 nr. 71, § 1``: the date of no other source."""
_MARKUP = re.compile(r"\[([^\[\]]*)\]\([^()]*\)|\[\^\w+\]|</?[^\W\d_][^<>]*>|[*_`¹²³]+")
"""``[name](target)``, which leaves the name, the mark of a footnote, ``<i>`` and ``**``."""
_NO_QUOTE = re.compile(r"(?<=\s)[«»\"“”„'`\u2018\u2019](?=\s)")
"""``Lover » ACT » § 1``: between two blanks it is a sign like ``|``."""


def without_dates(text: str, own: ActDate | None = None) -> str:
    """``lov 14. juni 2019 nr. 21 om arv`` is the title ``lov om arv`` without its date.

    With ``own``, the date of the act, no other one goes but that of its last change, and all
    of it is a name of the act: ``lov 14. juni 2019 nr. 21 (arveloven)``. Between it and the
    title that follows stands :data:`GONE`. A date that is a part of a number stays: ``NS-EN
    1990:2002``, ``rundskriv nr. 5/2020``.
    """

    text = _LAST_CHANGE.sub("", text)

    def kind(date: re.Match[str]) -> str:
        beside = f"{text[: date.start()][-2:]} {text[date.end() :][:2]}"
        said = date_said(date["said"], date["kind"])
        is_a_number = date["kind"] is None and re.search(r"\w[/:] | [/:]\d", beside)
        if is_a_number or (own and not said.agrees_with(own)):
            return date[0]
        name = f"{ACT}{GONE}" if said == own else " "
        goes_on = date["kind"] and _TITLE_GOES_ON.match(text, date.end())
        return name + date["kind"].rstrip(" /-") if goes_on else name[0]

    return DATED.sub(kind, text)


def without_markup(text: str) -> str:
    return _NO_QUOTE.sub("|", _MARKUP.sub(r"\1", text))
