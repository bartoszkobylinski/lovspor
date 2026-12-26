"""Whether the ``§`` of a citation is one of the act that the citation names.

What can have a ``§`` 1 is no closed list: an agreement, a handbook, a decision, an act that the
corpus does not have. What may stand between an act and its ``§`` is one. The citation comes here
marked (:mod:`lovspor.marked_text`), and there are two cases.

* The act stands right at its ``§``: ``ACT § 1``, ``§ 1 i ACT``, and ``§ 1 ACT`` when nothing is
  named before that. The ``§`` is one of it, whatever else the citation names.
* A sign parts the two, ``ACT, § 1``, or a word that goes on from the act to the ``§``, ``ACT,
  særlig § 1``. The ``§`` can then be one of anything else that is named, so nothing else may be:
  only words that speak of citing, a place in the act, its title and the heading of the ``§``.

Any other word between the two parts them.
"""

import re
from collections.abc import Callable, Container
from itertools import chain
from typing import NamedTuple

from lovspor.marked_text import (
    ACT,
    GONE,
    IN,
    KIND_OF_ACT,
    NAME,
    NO_WORD,
    OPENING,
    PART,
    SECTION,
    SLUG_CHARACTER,
    TITLE,
    WORD,
)

_ORDINAL = (
    r"(?:første|fyrste|andre|anna|annen|annet|tredje|fjerde|femte|sjette"
    r"|(?:sju|syv|ått|ni|ti)[ea]nde|siste)"
)
_LETTER = r"\(?[a-zæøå]\b\)?"
_PARTS = (
    rf"(?:[^\w«»\"“”{ACT}{SECTION}]*(?:(?:og|eller|til|samt|inkl{WORD}\.|jfr?\.?|i)\s+)?"
    rf"(?:(?:bokstav\w*|litra)\s+{_LETTER}(?:(?:,|\s(?:og|eller|til|samt))\s{_LETTER})*"
    rf"|{PART}|(?:{_ORDINAL}|nr|\d{{1,3}}|[ivx]{{2,}}|[a-hj-zæøå](?!-\w\w))\b"
    r"|\([a-zæøå]\)|i\.f\b\.?)\)?)*+"
)
"""``første ledd``, ``bokstav a og i``, ``(1)``, ``i.f.``: what may follow the number of a ``§``.
An ``i`` is a letter only behind another or behind ``bokstav``."""
_PLACE = (
    r"(?:kap(?:itt?el)?|del|avdeling|avsnitt|vedlegg)\b\.?\s*(?:\d+\s?[a-z]?|[ivx]+|[a-z])\b\.?"
)

_BLANK = rf"\s{IN}«»\"“”„'`\u2018\u2019"
"""Quotes part no more than blanks do."""
_OPENED = rf"(?:[{_BLANK}]|[(\[](?:\s*[)\]])?)"
_WITH_THE_ACT = rf"(?:[(\[][\s,]*[)\]]|\b(?:{_PLACE}|nye?\b))"
"""What may stand between ``ACT`` and its ``§``: a place in it, and the brackets of a date that
is gone. Not an open one: ``ACT (§ 1 i avtalen)``."""
_PREPOSITION = r"\b(?:i|in|of|av)\s+(?:(?:den|det|the)\s+)?(?:(?:nye|norske|gjeldende)\s+)?"
_RIGHT_AT_IT = re.compile(
    rf"{ACT}(?:{_WITH_THE_ACT}|[{_BLANK}])*+{SECTION}"
    rf"|{SECTION}{_PARTS}{_OPENED}*+{_PREPOSITION}{_OPENED}*{ACT}",
    re.IGNORECASE,
)
_RIGHT_BEHIND_IT = re.compile(rf"{SECTION}{_PARTS}{_OPENED}*{ACT}", re.IGNORECASE)

_GOES_ON = (
    r"(?:særlig|herunder|bl\.?\s?a\b\.?|blant\s+annet|f\.?\s?eks\b\.?|nemlig"
    r"|nærmere\s+bestemt|dvs\b\.?|se|jfr?\b\.?)"
)
_CITING = (
    r"(?:etter|iht|i|av|til|med|medhold|henhold|ifølge|hjemmel|rettsgrunnlag|kilde|slug"
    r"|gjelder)"
)
"""Words that speak of citing and name nothing that has a ``§``. One that is missing costs a
refusal, so only those that are written often are here."""
_FROM_THE_ACT = re.compile(
    rf"{_WITH_THE_ACT}|(?<![\w-])(?:{_GOES_ON}|i|sin|dens|m\.?\s?[vm]\b\.?|med\s+unntak\s+av)"
    r"(?![\w-])",
    re.IGNORECASE,
)
_TO_THE_ACT = re.compile(rf"{_PREPOSITION}(?={_OPENED}*$)", re.IGNORECASE)
_ELSEWHERE = re.compile(rf"(?<![\w-])(?:{_PLACE}|{_GOES_ON}|{_CITING})(?![\w-])", re.IGNORECASE)
_PARTS_FIRST = re.compile(rf"^{_PARTS}", re.IGNORECASE)
_SIGNS = rf"{_BLANK}()\[\],:|\u2013\u2014\-"
_LOOSELY = re.compile(rf"{ACT}[{_SIGNS};/]*{SECTION}|{SECTION}[{_SIGNS}]*{ACT}")
"""``ACT, § 1``, once all that may stand between the two is gone."""
_BETWEEN_THEM = re.compile(
    rf"(?<={ACT})[^{ACT}{SECTION}]*(?={SECTION})|(?<={SECTION})[^{ACT}{SECTION}]*(?={ACT})"
)
_OTHER_SIGN = re.compile(rf"[^{_SIGNS}]")
_LEFT = re.compile(rf"\w(?:[^,;:()\[\]«»\"“”{ACT}{SECTION}]*\w)?")

_ACT_WORD = re.compile(
    rf"(?P<name>.*[^\W_]\.?-?{KIND_OF_ACT}|{KIND_OF_ACT}-.+|(?:nl|sf)-\d+-\d+)"
    r"(?:en|et|a)?s?(?:-.+)?\.?",
    re.IGNORECASE,
)
"""``ekteskapslovens``, ``ekteskapsloven-ekt``, ``forskrift-om-skifte``, ``strl.-forskriften``: a
word that names an act whether the corpus has it or not, unlike ``lovens`` alone."""
_BEHIND = rf"{SECTION}{_PARTS}{NO_WORD}(?:{_PREPOSITION}{OPENING})?"
_WORD_BESIDE = re.compile(
    rf"(?<!{SLUG_CHARACTER})({NAME.pattern})(?={NO_WORD}{SECTION})|{_BEHIND}"
    rf"(?:{SLUG_CHARACTER}+-\s+(?:og|eller)\s+)?({NAME.pattern})",
    re.IGNORECASE,
)
"""Of ``plan- og bygningsloven`` it is the second word, which has the ending of both."""
_TITLE_BESIDE = re.compile(
    rf"({TITLE}(?:(?!\b(?:jfr?|cf|se)\b)[^;{ACT}{SECTION}])*+){SECTION}"
    rf"|{_BEHIND}({TITLE}[^,;(){ACT}{SECTION}]*)",
    re.IGNORECASE,
)
"""``Lov om ekteskap § 1``, ``§ 1 i den nye loven om ekteskap``, but ``jf. § 1`` goes on from it."""


class CitedAct(NamedTuple):
    """An act that a citation names, and what else the corpus calls it."""

    slug: str
    doc_id: str
    title: str

    @property
    def is_law(self) -> bool:
        return self.doc_id.startswith("nl-")

    def is_called(self, word: str, known: Container[str]) -> bool:
        """Whether ``word`` is its name in another form, ``skattelovens`` for skatteloven-sktl,
        and none of the ``known`` ones, each of which means its own act."""
        own, said = map(_ACT_WORD.fullmatch, (self.slug, word.lower()))
        return bool(own and said and own["name"] == said["name"]) and word.lower() not in known


def names_an_act_alone(word: str) -> bool:
    """Whether ``word`` has the form of a name: ``ekteskapsloven``, but not ``loven``."""
    return _ACT_WORD.fullmatch(word) is not None


def words_beside(marked: str) -> list[str]:
    """The word directly before the ``§``, the one directly behind it or behind ``§ 1 i``."""
    return [before or behind for before, behind in _WORD_BESIDE.findall(marked)]


def is_at_the_section(marked: str) -> bool:
    """Whether the act stands right at the ``§``."""
    return any(pattern.search(marked) for pattern in (_RIGHT_AT_IT, _RIGHT_BEHIND_IT))


def why_another(
    marked: str, act: CitedAct, heading: Callable[[], str | None], is_sure: bool
) -> str | None:
    """Why the ``§`` can be one of something else than ``act``; ``None`` if it cannot.

    ``heading`` is asked for the one that the ``§`` has in ``act``. If it has no such ``§``,
    that is ``None``, and the lookup says so. An act is not ``is_sure`` if all that names it in
    the citation is an ordinary word as well.
    """
    if SECTION not in marked or _why(marked, marked, act, is_sure) is None:
        return None
    of_the_section = heading()
    if of_the_section is None:
        return None
    return _why(_without_heading(marked, of_the_section), marked, act, is_sure)


def _without_heading(marked: str, heading: str) -> str:
    """``marked`` without the whole ``heading`` of its ``§``, right behind it, ``§ 1. Formål``, or
    away from it, ``Formål, ACT``. In ``Vedtekter § 1``, ``§ 1 i vedtekter`` and ``Vedtekter
    (ACT)`` it can be the name of another text."""
    words = NO_WORD.join(re.findall(r"[^\W_]+", heading))
    signs = re.escape(re.split(r"[^\W_]", heading.strip())[-1])  # Of "Virkeområde mv.", the dot.
    behind = rf"{SECTION}(?:{_PARTS})?{NO_WORD}"
    away = rf"(?:\A(?=[^{SECTION}(\[]*{ACT})|{ACT}(?=[^{ACT}{SECTION}]*\Z))"
    beside = rf"{away}[^{ACT}{SECTION}]*?"

    def gone(found: re.Match[str]) -> str:
        before = found["before"].replace(f"{SECTION}.", f"{SECTION}{GONE}")
        return before + GONE * (len(found[0]) - len(before))

    whole = rf"(?P<before>{behind}|{beside})\b{words}\b(?:{signs})?"
    return re.sub(whole, gone, marked, flags=re.IGNORECASE)


def _why(rest: str, marked: str, act: CitedAct, is_sure: bool) -> str | None:
    """``rest`` is ``marked`` without the words that are left out, of which each keeps its place."""
    if at := _name_beside(rest):
        name = as_said(marked[at])
        return f"the § can be one of {name!r}, and the slug {act.slug!r} does not carry that name"
    left = _left_over(rest)
    if _has_it(rest, left, is_sure):
        return None
    if _LOOSELY.search(left):
        why = f"it also says {max(_said(marked, left), key=len)!r}"
    else:
        gaps = [*_BETWEEN_THEM.finditer(left)]
        signs = _OTHER_SIGN.findall("".join(gap[0] for gap in gaps))
        parts_them = [said for gap in gaps for said in _said(marked, left, gap)] or signs
        why = f"{max(parts_them, key=len)!r} stands between the § and {act.slug!r}"
    return f"{why}, so the § can be one of another text"


def _said(marked: str, left: str, where: re.Match[str] | None = None) -> list[str]:
    """What ``marked`` says from the first to the last of the words ``left`` between two signs."""
    runs = _LEFT.finditer(left, *(where.span() if where else ()))
    return [as_said(marked[slice(*run.span())]) for run in runs]


def _has_it(marked: str, left: str, is_sure: bool) -> bool:
    if is_sure and _RIGHT_AT_IT.search(marked):
        return True
    behind = _RIGHT_BEHIND_IT.search(marked) if is_sure else None
    named = re.search(r"\w", left[: behind.start()] if behind else left)
    return named is None and _LOOSELY.search(left) is not None


def _left_over(marked: str) -> str:
    """``marked`` without what may stand beside an act and its ``§``. All else keeps its place."""
    runs = re.split(rf"([{ACT}{SECTION}])", marked)
    for at in range(0, len(runs), 2):
        before, behind = runs[at - 1] if at else "", "".join(runs[at + 1 : at + 2])
        run = _PARTS_FIRST.sub(_gone, runs[at]) if before == SECTION else runs[at]
        allowed = {(ACT, SECTION): _FROM_THE_ACT, (SECTION, ACT): _TO_THE_ACT}
        runs[at] = allowed.get((before, behind), _ELSEWHERE).sub(_gone, run)
    return "".join(runs)


def _gone(found: re.Match[str]) -> str:
    return GONE * len(found[0])


def _name_beside(marked: str) -> slice | None:
    """Where what has the form of another act's name or title stands right beside the ``§``."""
    words = _WORD_BESIDE.finditer(marked)
    names = (word for word in words if names_an_act_alone(word[word.lastindex or 0]))
    first = next(chain(names, _TITLE_BESIDE.finditer(marked)), None)
    return slice(*first.span(first.lastindex or 0)) if first else None


def as_said(words: str) -> str:
    said = " ".join(re.sub(rf"[{IN}{WORD}]", "", words).split()).strip(" .,(«»\"'")
    return said if "(" in said else said.rstrip(") ")
