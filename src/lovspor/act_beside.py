"""What the words directly beside a ``§`` say about the act it belongs to.

Lovdata links its references. A ``§`` that is left without a link is often about something
else than the act it stands in: the number a section had before (``tidligere § 32``), or a
section of an act named in words (``regnskapsloven § 2-7``, ``§ 3-6 i forskrift om opptak``,
in a regulation ``lovens § 16``). This module reads those words and no more. It does not say
which act a name means: ``straffeloven`` may be the one of 1902. Only a link on the name does.
"""

import re
from collections.abc import Sequence
from typing import Literal, NamedTuple

from lovspor.headings import RUNNING_SECTION_ID
from lovspor.slug_index import slugs_named

LINK = (
    r"\[(?P<text>(?:\[[^\[\]]*\]|[^\[\]])*)\]"  # the text may hold a mark like [^1]
    r"\((?:(?P<act>(?:lov|forskrift)/\d{4}-\d{2}-\d{2}(?:-\d+)?)(?:/§(?P<section>[^/()\s]+))?)?"
    r"[^()\s]*\)"
)
"""A whole link: its text, and the act and the section that its target names."""

_LINK_OR_NOTE = re.compile(rf"\[\^\w+\]|{LINK}")
_SIGN = re.compile(rf"§\s*{RUNNING_SECTION_ID.pattern}")

_REACH = 240
"""Characters read on each side of a ``§``. In the corpus of December 2026, 160 cut
31 titles short and 400 found one more."""

_DOC_ID = {"lov": ("nl", 3), "forskrift": ("sf", 4)}

_KIND = r"(?:lov|forskrift|reglement|regulativ|instruks|vedtekt|vedtak|avtale)"
_ENDING = r"(?:en|et|a|er|ene|n)?s?"
_WORD = (
    r"(?<![\w.-])(?:[\w.-]+-\s+(?:og|eller)\s+)?"  # kjøre- og hviletidsforskriften
    rf"[\w.-]*{_KIND}{_ENDING}(?![\w-])(?:\s+her\b)?"
)
_ABBREVIATION = (
    r"(?<![\w.-])(?!(?:inkl|ekskl|evtl|sml)\b)"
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
_ORDINAL = (
    r"(?:første|fyrste|andre|annet|anna|tredje|fjerde|femte|sjette|sjuende|sjuande|syvende"
    r"|åttende|åttande|niende|tiende|siste)"
)
_MORE = (
    rf"(?:,?\s+(?:(?:av|fra|frå)\s+)?{_DATE}|,?\s+nr\.?\s*\d+|\s*\([^()]*\)"
    rf"|\s+(?:kapittel\s+\d+|{_ORDINAL}\s+kapittel)|,?\s+«[^«»]*»)"
)

_NAME_BEFORE = re.compile(
    rf"(?P<name>{_LEAD}(?:{_WORD}|{_ABBREVIATION}){_MORE}{{0,4}}|\b(?:artikkel|art\.)\s+\d+\w*)$",
    re.IGNORECASE,
)
"""``avtaleloven av 31 mai 1918 nr. 4``. A § of an article is a treaty's, not the act's."""

_NAME_IN_BRACKETS = re.compile(rf"\((?P<name>{_LEAD}{_WORD})\)$", re.IGNORECASE)

_TITLE = re.compile(
    rf""".*(?<![\w-])(?P<name>{_KIND}{_ENDING}{_MORE}{{0,3}}
         \s+(?:om|for|til|angående)\s(?:[^()]|\([^()]*\))*)$""",
    re.IGNORECASE | re.DOTALL | re.VERBOSE,
)
_TITLE_END = re.compile(
    r"""(?!(?:i|etter|av|og|eller|til|fra|frå|med|for|jf|jfr|se|under|som|at|gjelder|gjeld
          |skal|er|unntatt|enn)\b)
        (?<!\w)(?:[^\W\d_]+|m\.\s?[mv]\.|mv\.|\d+\w?)[»"]?(?:\s*\([^()]*\))?$""",
    re.IGNORECASE | re.VERBOSE,
)
"""The words before the ``§`` can end a title: not ``forskrift om unntak fra § 5``."""

_OPENED = re.compile(rf"(?P<act>{_KIND}(?:en|et|a|ene|n)|[)»])\s*\([\s§]*$", re.IGNORECASE)
"""``regnskapsloven (§ 5)``. In ``reglene i forskrift (§ 5)`` no certain act is named."""

_ABOUT = r"\s+(?:om|for|til|etter)\s+"
_NAME_AFTER = re.compile(
    rf"""(?<!\bog)(?<!\beller)(?<!\bsamt)          # not "etter § 5 og i forskrift om …"
         \s*i\s+(?P<name>{_LEAD}(?:{_WORD}|{_ABBREVIATION}){_MORE}{{0,3}}
         (?:{_ABOUT}[\w/-]+)?)""",
    re.IGNORECASE | re.VERBOSE,
)

_TITLE_WORDS = re.compile(_ABOUT, re.IGNORECASE)
"""Behind the name proper: the link in ``forskrift til [skatteloven](…)`` is no regulation."""

_CHANGED_FROM = ("fra", "frå")
_EARLIER = re.compile(
    r"\b(?:(?:tidligere|tidlegare|tidl\.?)(?:\s+(?:til|del\s+av))?|dagjeldende"
    r"|endr(?:et|a)(?:\s+paragrafnummer)?\s+fr[aå])$",
    re.IGNORECASE,
)

_SENTENCE_END = re.compile(r"\n|;|:\s|(?:[^\W\d_]{2}|\))[.!?]\s+(?=[A-ZÆØÅ«(])")

_PARTS = re.compile(
    rf"""(?:\s*(?:
          (?:og/eller|og|eller|samt|til(?:\s+og\s+med)?|{_ORDINAL}|ledd(?:et)?|punktum|punkt
            |setning|strekpunkt|alternativ|avsnitt|kapittel)\b
         |(?:jfr?|nr|kap|pkt|flg|ff)\b\.?
         |(?:bokstav(?:ene|er)?|litra)\b(?:\s+[a-zæøå](?![\w-])\)?)?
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

    def is_linked_by(self, act: str) -> bool:
        """Whether a link to ``act`` in this act means itself. The two texts of the Constitution
        share a date, and the Nynorsk one, ``nl-18140517-000-nn``, links to itself by it."""
        return self.doc_id is not None and self.doc_id.removesuffix("-nn") == doc_id_of(act)


class Beside(NamedTuple):
    """The words beside one ``§``, and what they say about it."""

    meaning: Literal["this act", "another act", "earlier number"]
    words: str
    act: str | None = None
    """Where a link on the name of another act points: ``lov/1967-02-10``."""
    after_i: bool = False
    """The number was read with the preposition (``3 i`` in ``§ 3 i loven``)."""


class _Gap(NamedTuple):
    """The words between two marks, and which of them are a link to another act."""

    words: str
    links: Sequence[tuple[int, int, str]]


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
            beside = _named_before(gap, this) or after or _in_one_list(gap, previous)
            previous = beside or _named_before_bracket(gap, this)
        else:
            previous = _said_by_link(mark, gap, this)
        found.append(previous)
    return found


def sign_in(mark: re.Match[str], this: ThisAct) -> str | None:
    """The ``§`` to look for when no target names a section: the mark itself, or the one in the
    text of a link to its act, ``[våpenlova § 17](lov/2018-04-20-7)``.

    The ``§`` of ``[forskrift etter jordlova § 11](forskrift/…)`` is a section of another act
    than the one the link names, and gives ``None``.
    """
    if mark["text"] is None:
        return mark[0]
    sign = None if mark["section"] else _SIGN.search(mark["text"])
    if sign is None:
        return None
    before = " ".join(mark["text"][: sign.start()].split()).rstrip("§ ")
    name = _named_before(_Gap(before, ()), this)
    return sign[0] if not before or (name is not None and name.words == before) else None


def _said_by_link(link: re.Match[str], gap: _Gap, this: ThisAct) -> Beside | None:
    """What a link says about the ``§`` in its text, and about a list that goes on behind it."""
    linked = _linked_act(link, this)
    if linked is None or link["section"]:
        return linked
    if sign_in(link, this) is None:
        return linked._replace(act=None)
    before = _named_before(gap, this)
    return before if before is not None and before.meaning == "earlier number" else linked


def _gaps(body: str, marks: Sequence[re.Match[str]], this: ThisAct) -> list[_Gap]:
    """The words before each mark and after the last one.

    A mark that begins with a name is one of these words, as any other link is:
    ``§ 3 i [forskrift etter jordlova § 11](forskrift/…)``.
    """
    ends = [mark.start() if _begins_with_sign(mark) else mark.end() for mark in marks]
    starts = [0, *(mark.end() for mark in marks)]
    return [
        _gap(body[start:end], this) for start, end in zip(starts, [*ends, len(body)], strict=True)
    ]


def _gap(text: str, this: ThisAct) -> _Gap:
    """``text`` with the words of its links, and ``denne loven`` for a link to this act."""
    links: list[tuple[int, int, str]] = []
    shift = 0

    def words(link: re.Match[str]) -> str:
        nonlocal shift
        act = _linked_act(link, this)
        said = link["text"] or ""
        if act is not None and act.meaning == "this act":
            said = "denne loven"
        elif act is not None:
            start = link.start() + shift
            links.append((start, start + len(said), link["act"]))
        shift += len(said) - len(link[0])
        return said

    return _Gap(_LINK_OR_NOTE.sub(words, text), links)


def _begins_with_sign(mark: re.Match[str]) -> bool:
    return (mark["text"] or "§").lstrip().startswith("§")


def _named_behind(
    marks: Sequence[re.Match[str]], gaps: Sequence[_Gap], this: ThisAct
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
    if this.is_linked_by(link["act"]):
        return Beside("this act", link["act"])
    return Beside("another act", link["act"], act=link["act"])


def _in_one_list(gap: _Gap, neighbour: Beside | None) -> Beside | None:
    """The neighbour's act, if nothing but parts of a section stands between the two."""
    # In "endret fra § 3 til § 7" the second number is the one of today.
    if neighbour is None or neighbour.words.endswith(_CHANGED_FROM) or "\n" in gap.words:
        return None
    only_parts = not _PARTS.sub("", gap.words, count=1).strip()
    return neighbour._replace(after_i=False) if only_parts else None


def _named_before(gap: _Gap, this: ThisAct) -> Beside | None:
    sentence = _SENTENCE_END.split(gap.words[-_REACH:])[-1]
    text = sentence.rstrip(" \u00a0\t§,")
    earlier = _EARLIER.search(text)
    if earlier is not None:
        return Beside("earlier number", earlier[0].lower())
    name = _NAME_BEFORE.search(text) or _NAME_IN_BRACKETS.search(text)
    if name is None and _TITLE_END.search(text):
        name = _TITLE.match(text)
    return None if name is None else _named(name, gap, len(gap.words) - len(sentence), this)


def _named_before_bracket(gap: _Gap, this: ThisAct) -> Beside | None:
    opened = _OPENED.search(gap.words)
    if opened is None:
        return None
    return _named_before(gap._replace(words=gap.words[: opened.end("act")]), this)


def _named_after(sign: str, gap: _Gap, this: ThisAct) -> Beside | None:
    for taken in ("", " i") if re.search(r"\si$", sign) else ("",):
        text = f"{taken}{gap.words}".partition("\n")[0][:_REACH]
        parts = len(text) - len(_PARTS.sub("", text, count=1))
        name = _NAME_AFTER.match(text, parts)
        if name is not None:
            return _named(name, gap, -len(taken), this)._replace(after_i=bool(taken))
    return None


def _named(name: re.Match[str], gap: _Gap, offset: int, this: ThisAct) -> Beside:
    """What a name says that was found in the words of ``gap`` from ``offset`` on."""
    words = " ".join(name["name"].split())
    start = offset + name.start("name")
    end = start + len(_TITLE_WORDS.split(name["name"], maxsplit=1)[0])
    for link_start, link_end, act in gap.links:
        if link_start < end and start < link_end:
            return Beside("another act", words, act=act)
    return Beside("this act" if _is_this_act(words.lower(), this) else "another act", words)


def _is_this_act(name: str, this: ThisAct) -> bool:
    if _THIS_ACT.match(name) or _BARE_WORD[this.is_law].fullmatch(name):
        return True
    return any(slugs_named([this.slug], form) for form in (name, name.removesuffix("s")))
