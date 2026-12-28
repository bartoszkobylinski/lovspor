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

EDGES = " ,;:?!|«»\"'`“”\u2018\u2019\u2013\u2014*_#>-"
SLUG_CHARACTER = r"[a-z0-9æøåäöü-]"
NAME = re.compile(rf"{SLUG_CHARACTER}+(?:\.(?:-{SLUG_CHARACTER}+)?)?", re.IGNORECASE)
"""One word that may name an act: ``arveloven``, ``strl.``, ``strl.-forskriften``."""

NO_WORD = rf"(?:[^\w{ACT}{SECTION}]|_)*"
OPENING = r"(?:[\[`'«\"“”„\u2018\u2019*_]|<[a-z][^<>]*>)*"
PART = r"(?:pkt\.|(?:ledd|punktum|punkt|pkt|setning|strekpunkt|avsnitt)\b)"

OF_TODAY = r"(?:(?:den|det|the)\s+)?(?:(?:nye|norske|gjeldende)\s+)?"
"""What may stand before the name of an act that is no other one: ``den nye ACT``."""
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
AND_MORE = r"\bm\.?\s?[mv]\b"
"""``mv.``, ``m.m.``"""
MORE_AT_THE_END = rf"(?:\W*{AND_MORE})+\.?"
_KIND_OR_END = re.compile(rf"^(lov|forskr)(?:en|a|ift(?:en|a)?)?\b|{MORE_AT_THE_END}$")

_LAST_CHANGE = re.compile(
    rf",?\s*(?:som\s+)?(?:sist\s+)?\bendret\s+(?:ved\s+)?(?:{DATED.pattern}),?", DATED.flags
)
"""``ACT, sist endret ved lov 17. juni 2016 nr. 71, § 1``: the date of no other source."""
_SET_APART = (
    re.compile(r"\[(?P<said>[^\[\]]*)\]\([^()]*\)"),
    re.compile(r"<(?P<tag>[a-z]\w*)\b[^<>]*>(?P<said>[^<>]*)</(?P=tag)>", re.IGNORECASE),
    re.compile(r"(?P<sign>[*_`])(?P<said>[^*_`]+)(?P=sign)"),
)
"""``[name](address)``, ``<i>name</i>``, ``*name*``: what markup sets apart is one name."""
_MARKUP = re.compile(r"\[\^\w+\]|</?[^\W\d_][^<>]*>|[*_`¹²³]+")
"""The mark of a footnote, and what is left of ``<i>`` and ``**``."""
_BEGINS_WITH_THE_ACT = re.compile(rf"\W*{OF_TODAY}{ACT}", re.IGNORECASE)
_NO_QUOTE = re.compile(r"(?<=\s)[«»\"“”„'`\u2018\u2019](?=\s)")
"""``Lover » ACT » § 1``: between two blanks it is a sign like ``|``."""
_QUOTE = re.compile(rf"(?P<opens>(?<![\w{ACT}{SECTION}])[«“„\"'\u2018](?=\S))|[»”“\"'\u2019](?!\w)")
"""One that opens has no word before it and no blank behind it. An apostrophe is neither."""
_QUOTE_SIGN = re.compile(r"[«»“”„\"'\u2018\u2019]")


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


def title_words(title: str) -> list[str]:
    """The words of a title. ``Loven om arv m.m.`` has the same as ``Lov om arv``."""
    return re.findall(r"[^\W_]+", _KIND_OR_END.sub(r"\1", title.lower()))


def without_markup(text: str) -> str:
    """``text`` without what marks it up. A name of another text that it sets apart stands in
    quotes: ``[Håndbok til ACT](address) § 1``, ``*Håndbok til ACT* § 1``."""

    def name(marked: re.Match[str]) -> str:
        said = marked["said"]
        return f"«{_QUOTE_SIGN.sub('', said)}»" if _is_anothers(said) else said

    for apart in _SET_APART:
        text = apart.sub(name, text)
    return _NO_QUOTE.sub("|", _MARKUP.sub("", text))


def with_quotes_parted(marked: str) -> str:
    """``«Håndbok til ACT»| § 1``: a sign behind the name of another text that holds the one of
    the act parts the act from the ``§``. The name can hold quotes: ``«Håndbok "A" til ACT»``."""
    opened: list[int] = []
    pieces, read_to = [], 0
    for quote in _QUOTE.finditer(marked):
        if quote["opens"]:
            opened.append(quote.end())
        elif opened and _is_anothers(marked[opened.pop() : quote.start()]):
            pieces.append(marked[read_to : quote.end()])
            read_to = quote.end()
    return "|".join([*pieces, marked[read_to:]])


def _is_anothers(name: str) -> bool:
    """Whether ``name``, set apart from the rest, is the one of another text about the act."""
    return ACT in name and _BEGINS_WITH_THE_ACT.match(_QUOTE_SIGN.sub("", name)) is None
