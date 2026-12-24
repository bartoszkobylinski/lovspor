"""Reading one citation: its act, its ``§``, and the words left over.

``validate_citation`` looks up one act and one ``§``. This module says which
two those are. A citation that names more than that (a second provision, a
range, a chapter) is refused, and words beside the ``§`` that nothing looks up
(``første ledd``) are handed back, so that a confirmed citation never covers
more than was checked.
"""

import re
from collections.abc import Callable
from typing import NamedTuple

from lovspor.headings import RUNNING_SECTION_ID, canonical_section_id
from lovspor.slug_index import slugs_named

ActsIn = Callable[[str], tuple[list[str], str | None]]
"""The acts a lowercased text names in one corpus state, or why that is unclear."""

MAX_CITATION_CHARS = 1_000
"""Every act is looked for in the citation, so its length is bounded. The
longest title of a current act had 538 characters on 2026-12-23, the longest
slug 198."""

# Stand where the act and the § were read. Control characters, which
# _PLAIN removes from the citation itself.
_ACT = "\x00"
_SECTION = "\x01"

_PLAIN = {0: " ", 1: " ", 0x2010: "-", 0x2011: "-", 0xAD: None}
"""Hyphens a word processor writes: ``5\u201112`` is ``5-12``, not § 5."""

_SLUG_CHARACTER = r"[a-z0-9æøåäöü-]"
_NAME = re.compile(rf"{_SLUG_CHARACTER}+\.?", re.IGNORECASE)
"""One word that may name an act, cut as :mod:`lovspor.slug_index` cuts it."""

_CITED_SECTION = re.compile(
    rf"(?:§|\bparagraf(?:en)?\b)\s*({RUNNING_SECTION_ID.pattern})", re.IGNORECASE
)

_PREPOSITION = re.compile(rf"\s+i(?=\s+{_ACT})", re.IGNORECASE)
"""The ``i`` right before the act, which may look like a letter of the number: ``§ 28 i ACT``."""

_BESIDE = re.compile(rf"{_ACT}[\W_]*{_SECTION}|{_SECTION}[\W_]*(?:i\s+)?{_ACT}", re.IGNORECASE)
"""``ACT § 1``, ``§ 1 ACT`` and ``§ 1 i ACT``."""

_ACT_NUMBER = re.compile(
    r"""(?:\d{1,2}\.?\s+[a-z]{3,9}\.?\s+\d{4}     # 26. mars 1999
        |\d{1,2}\.\d{1,2}\.\d{4}                  # 26.03.1999
        |\d{4}-\d{2}-\d{2}(?:-\d+)?               # 1999-03-26-14
        |\b(?:1[6-9]|20)\d\d\b(?!-))              # 1999
        (?:,?\s+nr\.?\s*\d+)?""",
    re.IGNORECASE | re.VERBOSE,
)
"""The date and number of an act. They name the act, never a provision of it."""

_JOINT = r"(?:[,;/&+\u2013\u2014-]|\b(?:og|eller|samt|and|or|to|til(?:\s+og\s+med)?|jfr?)\b\.?)"
_LEDD_NUMBERS = rf"\d+\.?(?:\s*{_JOINT}\s*\d+\.?)*\s*(?:ledd|punktum|setning|strekpunkt|avsnitt)\b"

_CHAPTER = r"(?:kapit(?:t?el|l)|kap\b|artikk?(?:el|l)|art\b\.?\s*\d|vedlegg)"
_NUMBER = r"(?<![^\W_])(?<!-)\d"

_SECOND_PROVISION = re.compile(
    rf"""{_SECTION}[\s{_ACT}]*(?:
            (?:flg|ff)\b
            # § 5-12 og 5-13, but not § 5-12, 1. og 2. ledd
            |{_JOINT}\s*(?!{_LEDD_NUMBERS})\d
            # § 43 a og b, but not § 43 a - i ACT
            |(?:[\u2013-]|\b(?:og|eller|samt|til)\b)\s*(?!i\b)[a-z](?![\w-])
         )
         # § 5-12 første ledd og 5-13
         |\b(?:og|eller|samt|and|or|jfr?)\b\.?\s*(?:{_CHAPTER}|\d{{1,3}}[a-z]?-\d)""",
    re.IGNORECASE | re.VERBOSE,
)

_PROVISION_WITHOUT_SIGN = re.compile(
    rf"""{_ACT}.*{_NUMBER}                    # ACT nr. 5
         |{_NUMBER}+[\s.,:)]*(?:i\s+)?{_ACT}  # 5 i ACT
         |{_NUMBER}{{1,3}}\s?[a-z]?-\d         # 5-12
         |\b(?:{_CHAPTER}|paragraf|(?:ledd|punktum)(?:et)?\b|bokstav(?:en)?\b
              |(?:section|sec|chapter|article)s?\b)""",
    re.IGNORECASE | re.VERBOSE | re.DOTALL,
)
"""A number that stands in the title before the act's name is no provision."""

_JOINING_WORD = re.compile(
    r"(?:i|av|og|jfr?|etter|iht|ifølge|per|se|in|of|the|under|see|and)?", re.IGNORECASE
)
"""What only joins an act and a ``§``, an empty word included: nothing to report."""

_EDGES = " ,;:?!«»\"'“”\u2018\u2019\u2013\u2014-"
_ONE_AT_A_TIME = "check one act and one § at a time"


class CitationRead(NamedTuple):
    """One citation, read: its act and ``§``, or why it cannot be checked."""

    slug: str | None = None
    section_ids: tuple[str, ...] = ()
    """The number of the ``§``, and where it can be read in two ways the likeliest first."""
    refusal: str | None = None
    not_checked: str = ""


def read_citation(citation: str, acts_in: ActsIn) -> CitationRead:
    """What ``citation`` names, by the act lookup of one corpus state.

    ``slug`` is ``None`` when no single act can be told; ``refusal`` is then
    set only if there is more to say than that. ``section_ids`` is empty
    for an act alone, and for a citation that is refused with its act known.
    """
    refusal = _unreadable(citation)
    if refusal is not None:
        return CitationRead(refusal=refusal)
    text = citation.translate(_PLAIN)
    slug, refusal = _cited_act(text, acts_in)
    marked = _mark_act(text, slug)
    sections: list[str] = _CITED_SECTION.findall(marked)
    likeliest: list[str] = _CITED_SECTION.findall(_PREPOSITION.sub("", marked))
    section_ids = tuple(dict.fromkeys((*likeliest[:1], *sections[:1])))
    if slug is None:
        return CitationRead(section_ids=section_ids, refusal=refusal)
    rest = _mark_sections(marked)
    not_checked = _words_left(rest)
    refusal = _provision_refusal(sections, rest, not_checked)
    if refusal is not None:
        return CitationRead(slug=slug, refusal=refusal)
    return CitationRead(slug=slug, section_ids=section_ids, not_checked=not_checked)


def _unreadable(citation: str) -> str | None:
    if len(citation) > MAX_CITATION_CHARS:
        return (
            f"the citation is {len(citation)} characters long and at most "
            f"{MAX_CITATION_CHARS} can be checked; {_ONE_AT_A_TIME}"
        )
    if "§§" in citation:
        return "range citations (§§) are not supported; cite a single § section instead"
    return None


def _cited_act(text: str, acts_in: ActsIn) -> tuple[str | None, str | None]:
    """The act the citation is about; ``None`` and the refusal when it names several.

    Of several acts the one beside the ``§`` counts. Without one, the act is
    asked for again: the first lookup stops at exact slugs and does not say
    that another act was named by its short name.
    """
    acts, refusal = acts_in(text.lower())
    beside = [slug for slug in acts if _BESIDE.search(_mark_sections(_mark_act(text, slug)))]
    if len(beside) == 1 or not acts:
        return (beside[0] if beside else None), refusal
    others, unclear = acts_in(_mark_act(text, acts[0]).lower())
    if not others:
        return (None if unclear else acts[0]), unclear
    named = ", ".join(sorted([acts[0], *others]))
    return None, f"ambiguous citation: it names more than one act ({named}); {_ONE_AT_A_TIME}"


def _mark_act(text: str, slug: str | None) -> str:
    """``text`` with every name of the act replaced by :data:`_ACT`.

    The names go first: in ``§ 6 a-opplysningsloven`` the ``a`` is not part
    of the section id.
    """
    if slug is None:
        return text
    exact = rf"(?<!{_SLUG_CHARACTER}){re.escape(slug)}(?!{_SLUG_CHARACTER})"
    text = re.sub(exact, _ACT, text, flags=re.IGNORECASE)
    return _NAME.sub(lambda word: _ACT if slugs_named([slug], word[0]) else word[0], text)


def _mark_sections(text: str) -> str:
    return _CITED_SECTION.sub(_SECTION, text)


def _provision_refusal(sections: list[str], rest: str, unread: str) -> str | None:
    """Why the provision cannot be checked, or ``None``."""
    named = _ACT_NUMBER.sub(" ", rest)
    distinct = {canonical_section_id(section) for section in sections}
    if len(distinct) > 1 or _SECOND_PROVISION.search(named):
        return f"the citation names more than one provision; {_ONE_AT_A_TIME}"
    if "§" in rest or (not sections and _PROVISION_WITHOUT_SIGN.search(named)):
        return (
            f"only an act and one § can be checked, and {unread!r} was not read; "
            "write the provision as § and its number, or cite the act alone"
        )
    return None


def _words_left(rest: str) -> str:
    """The words nothing looked up, as written, each run between the act and the § by itself."""
    runs = [_trimmed(run) for run in re.split(rf"[{_ACT}{_SECTION}]", rest)]
    return "; ".join(run for run in runs if run)


def _trimmed(run: str) -> str:
    words = run.split()
    while words and _joins(words[0]):
        words.pop(0)
    while words and _joins(words[-1]):
        words.pop()
    return " ".join(words).strip(_EDGES)


def _joins(word: str) -> bool:
    return _JOINING_WORD.fullmatch(word.strip(_EDGES + ".()")) is not None
