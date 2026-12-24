"""What the words directly beside a ``§`` say about the act it belongs to.

Lovdata links its references. A ``§`` that is left without a link is often about something
else than the act it stands in: the number a section had before (``tidligere § 32``), or a
section of an act named in words (``regnskapsloven § 2-7``, ``§ 3-6 i forskrift om opptak``,
in a regulation ``lovens § 16``). This module reads those words and no more. It does not say
which act a name means: ``straffeloven`` may be the one of 1902.
"""

import re
from collections.abc import Sequence
from typing import Literal, NamedTuple

from lovspor.slug_index import slugs_named

LINK = (
    r"\[(?P<text>(?:\[[^\[\]]*\]|[^\[\]])*)\]"  # the text may hold a mark like [^1]
    r"\((?:(?P<act>(?:lov|forskrift)/\d{4}-\d{2}-\d{2}(?:-\d+)?)(?:/§(?P<section>[^/()\s]+))?)?"
    r"[^()\s]*\)"
)
"""A whole link: its text, and the act and the section that its target names."""

_LINK_OR_NOTE = re.compile(rf"\[\^\w+\]|{LINK}")

_REACH = 240
"""Characters read on each side of a ``§``. In the corpus of December 2026, 160 cut
31 titles short and 400 found one more."""

_DOC_ID = {"lov": ("nl", 3), "forskrift": ("sf", 4)}

_KIND = r"(?:lov|forskrift|reglement|regulativ|instruks|vedtekt|vedtak|avtale)"
_WORD = (
    r"(?<![\w.-])(?:[\w.-]+-\s+(?:og|eller)\s+)?"  # kjøre- og hviletidsforskriften
    rf"[\w.-]*{_KIND}(?:en|et|a|er|ene|n)?s?(?![\w-])(?:\s+her\b)?"
)
_ABBREVIATION = (
    r"(?<![\w.-])(?!(?:inkl|ekskl|tidl|evtl|sml|kl|bl)\b)"
    r"(?:(?:[\w-]*[^\W\d_aeiouyæøål]|mva|husl)l\b\.?\d*|forskr\.)(?![\w-])"
)
"""``asl.``, ``pbl.85``: a consonant and the l of ``lov``."""

_LEAD = (
    r"(?:(?:denne|dette|desse|disse|nærværende|den|det|samme|nevnte|nye?|gamle|tidligere"
    r"|tidlegare|midlertidig|mellombels|Stortingets|lov|forskrift)\s+){0,3}"
)
_DATE = (
    r"(?:\d{1,2}\.?\s*(?:jan|feb|mars?|apr|mai|jun|jul|aug|sep|okt|nov|des)[a-z]*\.?"
    r"(?:\s+\d{2,4})?|\d{1,2}\.\d{1,2}\.\d{2,4}|(?:1[6-9]|20)\d\d)(?![\w-])"
)
_MORE = rf"(?:,?\s+(?:(?:av|fra|frå)\s+)?{_DATE}|,?\s+nr\.?\s*\d+|\s+kapittel\s+\d+|\s*\([^()]*\))"

_NAME_BEFORE = re.compile(
    rf"(?P<name>{_LEAD}(?:{_WORD}|{_ABBREVIATION}){_MORE}{{0,4}}|\b(?:artikkel|art\.)\s+\d+\w*)$",
    re.IGNORECASE,
)
"""``avtaleloven av 31 mai 1918 nr. 4``. A § of an article is a treaty's, not the act's."""

_NAME_IN_BRACKETS = re.compile(rf"\((?P<name>{_LEAD}{_WORD})\)$", re.IGNORECASE)

_TITLE = re.compile(
    rf""".*(?<![\w-])(?P<name>{_LEAD}(?:lov|forskrift|reglement|regulativ|instruks|vedtekt)
         (?:en|et|a|er)?{_MORE}{{0,3}}\s+(?:om|for|til|angående)\s(?:[^()]|\([^()]*\))*)$""",
    re.IGNORECASE | re.DOTALL | re.VERBOSE,
)
_TITLE_END = re.compile(
    r"""(?!(?:i|etter|av|og|eller|til|fra|frå|med|for|på|om|jf|jfr|se|under|som|at|gjelder|gjeld
          |skal|kan|er|unntatt|mot|ved|enn|når)\b)
        (?<!\w)(?:[^\W\d_]+|m\.\s?[mv]\.|mv\.|\d+\w?)[»"]?(?:\s*\([^()]*\))?$""",
    re.IGNORECASE | re.VERBOSE,
)
"""The words before the ``§`` can end a title: not ``forskrift om unntak fra § 5``."""

_NAME_AFTER = re.compile(
    rf"""(?<!\bog)(?<!\beller)(?<!\bsamt)          # not "etter § 5 og i forskrift om …"
         \s*i\s+(?P<name>{_LEAD}(?:{_WORD}|{_ABBREVIATION}){_MORE}{{0,3}}
         (?:\s+(?:om|for|til|av|frå|fra|etter)\s+[\w/-]+)?)""",
    re.IGNORECASE | re.VERBOSE,
)

_CHANGED_FROM = ("fra", "frå")
_EARLIER = re.compile(
    r"\b(?:tidligere|tidlegare|tidl\.?|dagjeldende|endr(?:et|a)(?:\s+paragrafnummer)?\s+fr[aå])$",
    re.IGNORECASE,
)

_SENTENCE_END = re.compile(r"\n|;|:\s|(?:[^\W\d_]{2}|\))[.!?]\s+(?=[A-ZÆØÅ«(])")

_PARTS = re.compile(
    r"""(?:\s*(?:
          (?:og/eller|og|eller|samt|til(?:\s+og\s+med)?|første|fyrste|andre|annet|anna|annen
            |tredje|fjerde|femte|sjette|sjuende|sjuande|syvende|åttende|åttande|niende|niande
            |tiende|tiande|siste|sista|ledd(?:et|a)?|punktum|punkt|setning|strekpunkt
            |alternativ|avsnitt|kapittel)\b
         |(?:jfr?|nr|kap|pkt|flg|ff)\b\.?
         |(?:bokstav(?:ene|en|er)?|litra)\b(?:\s+[a-zæøå](?![\w-])\)?)?
         |\(?\d+(?:[-.]\d+)*\s?[a-hj-z]?(?![\w-])[.)]?
         |\(?[a-hj-zæøå](?![\w-])\)?
         |[§,\u2013-]))*""",
    re.IGNORECASE | re.VERBOSE,
)
"""What may stand between a ``§`` and the next one, or the name of its act:
``annet ledd bokstav a, jf.``. The letter ``i`` is left out, for it is the preposition."""

_THIS_ACT = re.compile(
    rf"(?:denne|dette|desse|disse|nærværende)\b|.*{_KIND}\w*\s+her\b", re.IGNORECASE
)
_BARE_WORD = {True: re.compile(r"lov(?:en|a)s?"), False: re.compile(r"forskrift(?:en|a|ene)s?")}
"""``loven`` in a law is that law. In a regulation it is the law it was made under."""


class ThisAct(NamedTuple):
    """The act a text stands in. No link names a local regulation: it has no ``doc_id``."""

    slug: str
    doc_id: str | None
    is_law: bool


class Beside(NamedTuple):
    """The words beside one ``§``, and what they say about it."""

    meaning: Literal["this act", "another act", "earlier number"]
    words: str
    after_i: bool = False
    """The number was read with the preposition (``3 i`` in ``§ 3 i loven``)."""


def doc_id_of(act: str) -> str:
    """``lov/1969-06-13-26`` is ``nl-19690613-026``; an act without a number has ``-000``."""
    kind, _, date_and_number = act.partition("/")
    prefix, width = _DOC_ID[kind]
    year, month, day, *number = date_and_number.split("-")
    return f"{prefix}-{year}{month}{day}-{''.join(number).zfill(width)}"


def acts_beside(body: str, marks: Sequence[re.Match[str]], this: ThisAct) -> list[Beside | None]:
    """What stands beside each of the marks; ``None`` where no act and no earlier number does.

    The marks are the links and the ``§`` signs of the body. One act counts for a whole list:
    ``regnskapsloven § 3 og § 5``, ``§ 3, § 5 og § 7 i lov om …``, and also when a link names it.
    """
    gaps = _gaps(body, marks, this)
    found: list[Beside | None] = []
    previous: Beside | None = None
    for mark, gap, after in zip(marks, gaps, _named_behind(marks, gaps, this), strict=False):
        if mark["text"] is None:
            previous = _named_before(gap, this) or after or _in_one_list(gap, previous)
        else:
            previous = _linked_act(mark, this)
        found.append(previous)
    return found


def _gaps(body: str, marks: Sequence[re.Match[str]], this: ThisAct) -> list[str]:
    """The words before each mark and after the last one.

    Other links are words like any other, a link to this act the words ``denne loven``. So is
    a mark that begins with a name: ``§ 3 i [forskrift etter jordlova § 11](forskrift/…)``.
    """

    def words(link: re.Match[str]) -> str:
        act = _linked_act(link, this)
        if act is not None and act.meaning == "this act":
            return "denne loven"
        return link["text"] or ""

    ends = [mark.start() if _begins_with_sign(mark) else mark.end() for mark in marks]
    starts = [0, *(mark.end() for mark in marks)]
    return [
        _LINK_OR_NOTE.sub(words, body[start:end])
        for start, end in zip(starts, [*ends, len(body)], strict=True)
    ]


def _begins_with_sign(mark: re.Match[str]) -> bool:
    return (mark["text"] or "§").lstrip().startswith("§")


def _named_behind(
    marks: Sequence[re.Match[str]], gaps: Sequence[str], this: ThisAct
) -> list[Beside | None]:
    """The act named after each mark, or after the list that goes on behind it."""
    behind: list[Beside | None] = [None] * (len(marks) + 1)
    for idx in reversed(range(len(marks))):
        mark, gap = marks[idx], gaps[idx + 1]
        if mark["text"] is None:
            behind[idx] = _named_after(mark[0], gap, this) or _in_one_list(gap, behind[idx + 1])
        else:
            behind[idx] = _linked_act(mark, this)
    return behind


def _linked_act(link: re.Match[str], this: ThisAct) -> Beside | None:
    if link["act"] is None:
        return None
    is_this = doc_id_of(link["act"]) == this.doc_id
    return Beside("this act" if is_this else "another act", link["act"])


def _in_one_list(gap: str, neighbour: Beside | None) -> Beside | None:
    """The neighbour's act, if nothing but parts of a section stands between the two."""
    # In "endret fra § 3 til § 7" the second number is the one of today.
    if neighbour is None or neighbour.words.endswith(_CHANGED_FROM) or "\n" in gap:
        return None
    only_parts = not _PARTS.sub("", gap, count=1).strip()
    return neighbour._replace(after_i=False) if only_parts else None


def _named_before(gap: str, this: ThisAct) -> Beside | None:
    text = _SENTENCE_END.split(gap[-_REACH:])[-1].rstrip(" \u00a0\t§,")
    earlier = _EARLIER.search(text)
    if earlier is not None:
        return Beside("earlier number", earlier[0].lower())
    name = _NAME_BEFORE.search(text) or _NAME_IN_BRACKETS.search(text)
    if name is None and _TITLE_END.search(text):
        name = _TITLE.match(text)
    return None if name is None else _named(name["name"], this)


def _named_after(sign: str, gap: str, this: ThisAct) -> Beside | None:
    for taken in ("", " i") if re.search(r"\si$", sign) else ("",):
        text = f"{taken}{gap}".partition("\n")[0][:_REACH]
        parts = len(text) - len(_PARTS.sub("", text, count=1))
        name = _NAME_AFTER.match(text, parts)
        if name is not None:
            return _named(name["name"], this)._replace(after_i=bool(taken))
    return None


def _named(words: str, this: ThisAct) -> Beside:
    words = " ".join(words.split())
    return Beside("this act" if _is_this_act(words.lower(), this) else "another act", words)


def _is_this_act(name: str, this: ThisAct) -> bool:
    if _THIS_ACT.match(name) or _BARE_WORD[this.is_law].fullmatch(name):
        return True
    return any(slugs_named([this.slug], form) for form in (name, name.removesuffix("s")))
