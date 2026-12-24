"""Reading one citation: its act, its ``§``, and the words left over.

``validate_citation`` looks up one act and one ``§``. This module says which
two those are. A citation that names more than that (a second provision, a
range, a chapter, an act on each side of the ``§``) or gives the act the date
of another one is refused, and words beside the ``§`` that nothing looks up
(``første ledd``) are handed back, so that a confirmed citation never covers
more than was checked.
"""

import re
from collections.abc import Callable, Collection
from typing import Any, NamedTuple

from lovspor.act_date import ACT_NUMBER, DATED, ActDate, act_date, date_said
from lovspor.headings import RUNNING_SECTION_ID, canonical_section_id
from lovspor.rendering.slug import derive_slug
from lovspor.slug_index import ENDS_LIKE_AN_ACT, CitedNames, as_a_word, slugs_named

DocIdOf = Callable[[str], str | None]

Lookup = Callable[..., tuple[str, dict[str, Any] | None, str | None]]
"""The first of the numbers that an act has, with its section, or why there is none."""

MAX_CITATION_CHARS = 1_000
"""Every act is looked for in the citation, so its length is bounded. The
longest title of a current act had 538 characters on 2026-12-23, the longest
slug 198."""

# Stand where the act and the § were read, and before an "i" that is no letter of the
# number. Control characters, which _PLAIN removes from the citation itself.
_ACT = "\x00"
_SECTION = "\x01"
_IN = "\x02"

_PLAIN = {0: " ", 1: " ", 2: " ", 0x2010: "-", 0x2011: "-", 0xAD: None}
"""Hyphens a word processor writes: ``5\u201112`` is ``5-12``, not § 5."""

_DASHED_NUMBER = re.compile(
    r"(?:§|\bparagraf(?:en)?\b)\s*\d+(?:\s?[a-z])?(?:[\u2013\u2212-]\d+[a-z]?)+", re.IGNORECASE
)
"""``§ 14\u20139``: § 14-9 with a dash for its hyphen, or §§ 14 to 9. The act decides."""

_WORD_OF_A_NAME = re.compile(r"[^\s,;:.()\[\]§«»\"“”'`*]+")
_NO_WORD_OF_A_NAME = r"[^\W\d_]|av|etter|for|iht|innen|lar|om|se|som|til"
"""``forskrift til skatteloven`` describes an act and is the name of none, and ``se loven``
is no ``se-loven``. A single letter is part of the number before it: ``§ 6 a``."""
_LONGEST_NAME = 5
"""Words in the longest name of the corpus of December 2026 that has none of those."""

_SLUG_CHARACTER = r"[a-z0-9æøåäöü-]"
_SLUG = re.compile(rf"{_SLUG_CHARACTER}+")
_NAME = re.compile(rf"{_SLUG_CHARACTER}+\.?", re.IGNORECASE)
"""One word that may name an act, cut as :mod:`lovspor.slug_index` cuts it."""

_CITED_SECTION = re.compile(
    rf"(?:§|\bparagraf(?:en)?\b)\s*({RUNNING_SECTION_ID.pattern})", re.IGNORECASE
)

_BESIDE = re.compile(rf"{_ACT}[\W_]*{_SECTION}|{_SECTION}[\W_]*(?:i\s+)?{_ACT}", re.IGNORECASE)
"""``ACT § 1``, ``§ 1 ACT`` and ``§ 1 i ACT``."""

_NO_WORD = rf"(?:[^\w{_ACT}{_SECTION}]|_)*"
_BEHIND_A_PAUSE = re.compile(
    rf"^(?!.*{_ACT}{_NO_WORD}{_SECTION})(.*?){_SECTION}{_NO_WORD}[,;:.]{_NO_WORD}{_ACT}"
)
"""``§ 1, ACT``. The ``§`` can be one of another act that is named before it."""
_WORD_BESIDE = re.compile(
    rf"(?<!{_SLUG_CHARACTER})({_NAME.pattern})(?={_NO_WORD}{_SECTION})"
    rf"|{_SECTION}{_NO_WORD}(?:i\s+)?(?:{_SLUG_CHARACTER}+-\s+(?:og|eller)\s+)?({_NAME.pattern})",
    re.IGNORECASE,
)
"""The word directly before the ``§``, and the one directly behind it. Of ``plan- og
bygningsloven`` it is the second, which has the ending of both."""

_HALF_A_NAME = re.compile(rf"(?<!\w)([^\W\d_]+-\s+(?:og|eller)){_NO_WORD}{_ACT}", re.IGNORECASE)
"""``aksje- og allmennaksjeloven``: two acts. A name that has the form is one word by now."""

_ACT_WORD = re.compile(
    r"(?P<name>.*[^\W_]-?(?:lov|forskrift|reglement|instruks))(?:en|et|a)?s?\.?", re.IGNORECASE
)
"""``ekteskapslovens``: the name of an act by its ending, unlike ``lovens`` alone."""
_THE_LAW = re.compile(r"lov(?:en|a)s?", re.IGNORECASE)
_THE_REGULATION = re.compile(r"(?:forskrift(?:en|a)|reglementet|instruksen)s?", re.IGNORECASE)

_POWER_TO_REGULATE = re.compile(
    r"\b(?:gis?|gje|fastset(?:tes?|je)|vedtas?"
    r"|(?:kongen|kommunen|[^\W\d_]+(?:mentet|oratet))\s+(?:gir|gjev|fastset(?:ter)?))"
    r"\s+(?:[^\W\d_]+e\s+)?[^\W\d_]*(?-i:forskrift)(?:er)?\b",
    re.IGNORECASE,
)
"""``Kongen kan gi nærmere forskrifter om gebyr etter ACT § 1``: the ``§`` that gives the power.
Not ``I tillegg gir forskrift til ACT § 1``, where the regulation gives something, nor one that
``er fastsatt``."""

_TRANSITION = r"overgangs(?:regl|bestemmels|føresegn)[^\W\d_]*"
_TITLE_OF_A_REGULATION = re.compile(
    rf"""(?<!\w)(?P<title>
            (?:{_TRANSITION}(?=\s+etter\b)
              |(?:[^\W\d_]*forskrift(?:ene(?=\s+til\b)|en|er|a)?|forskr\.?|{_TRANSITION})
               (?:\s+(?:(?:av|nr\.?)\s+)?\d[^;,(){_ACT}{_SECTION}]{{0,40}}?  # its own date, number
                 |\s+\([^(){_ACT}{_SECTION}]{{0,40}}\))?
               \s+(?:om|til|for)\b)
            (?:(?!\b(?:jfr?|se|hjemmel|heimel|hjemlet|hjemla|heimla
                      |gitt|gjeve|gjevne|fastsatt|fastsett)\b
                 |[.!?]\s+(?-i:[A-ZÆØÅ])|[^\W\d_]{{4}}[.!?]\s+{_ACT})
               [^;{_ACT}{_SECTION}])*
         )(?<!\bog\ )(?<!\beller\ )(?<!\bsamt\ ){_ACT}(?:\s*\({_ACT}\))*""",
    re.IGNORECASE | re.VERBOSE,
)
"""``Forskrift til ACT``, ``Forskrift om gebyr etter ACT``: the regulation has a ``§`` 1 too,
and the title does not say what the act is called. Not ``forskrift etter ACT § 1`` or
``gitt med hjemmel i ACT § 1``, where the ``§`` is the one of the law it is made under."""

_BEHIND_THE_ACT = re.compile(rf"{_ACT}[^\w{_SECTION}]*$")
_IN_FRONT = re.compile(
    rf"(?:^{_NO_WORD}(?:(?:i|jfr?|etter|iht|ifølge|se|see|under)\b{_NO_WORD})?"
    rf"|{_SECTION}{_NO_WORD}(?:i\s+)?)$",
    re.IGNORECASE,
)
"""Where ``lov 20. mai 2005 nr. 28`` names the act of the citation: before a title or a name."""
_SECTION_BEHIND = re.compile(rf"(?:\s+om\s[^(),\d{_ACT}{_SECTION}]*)?\s*{_SECTION}")
"""And right before the ``§``, which is then one of the act of that date."""
_NAME_BEHIND = re.compile(
    rf"(?:[^()\d{_ACT}{_SECTION}]*\({_NO_WORD}(?:(?:heretter|også|kalt)\b{_NO_WORD})*|{_NO_WORD})"
    rf"{_ACT}",
    re.IGNORECASE,
)
"""And before the name in brackets or right before it, if that is an act of the same kind. The
law in ``Forskrift til lov 24. mars 2000 nr. 16 (…forskriften)`` is not the regulation."""
_TITLE_BEFORE = re.compile(
    rf"(?<![\w-])(lov|forskrift)\s+om\s(?:(?!\b(?:lov|forskrift)\b"
    rf"|(?:lov(?:en|a)|avtale|konvensjon|overenskomst|res\.)\s+(?:av\s+)?$)"
    rf"[^()\d{_ACT}{_SECTION}])*$",
    re.IGNORECASE,
)
"""``Lov om arv m.m.`` before ``av 3. mars 1972 nr. 5``, not ``Forskrift om gjennomføring av
nordisk konvensjon``: that date is the one of the convention. One without a number can be, too."""
_NUMBER_OF_THE_ACT = re.compile(
    rf"(?<={_ACT} )(?P<said>{ACT_NUMBER})(?= ?{_SECTION})", re.IGNORECASE
)

_PART = r"(?:ledd|punktum|punkt|setning|strekpunkt|avsnitt)\b"
_JOINT = (
    r"(?:[,;/&+\u2013\u2014\u2212-]"
    r"|\b(?:og|eller|samt|and|or|to|til(?:\s+og\s+med)?|jfr?)\b\.?)"
)
_LEDD_NUMBERS = rf"\d+\.?(?:\s*{_JOINT}\s*\d+\.?)*\s*{_PART}"

_OPENING = r"[\[`'«\"“”„\u2018\u2019*_]*"
_PREPOSITION = (
    rf"i(?:\.[^\W\d_]\b|\s+{_OPENING}(?:{_ACT}|(?:1[6-9]|20)\d\d\b(?!\.?\s*{_PART})"
    rf"|(?!i\b|(?:\S+\s+)?{_PART}|(?:nr|bokstav\w*|litra|flg|ff)\b|{_JOINT})[^\W\d_]))"
)
"""An ``i`` before the act, a year or another word, or in ``i.f.``. Before anything else it
is a letter of the number: ``§ 28 i``, ``§ 28 i første ledd``, ``§ 28 i (ACT)``."""
_BEFORE_PREPOSITION = re.compile(rf"(?<=\d)(\s+)(?={_PREPOSITION})", re.IGNORECASE)
_NUMBER_THEN_IN = re.compile(rf"{_SECTION}\s+{_IN}i\s+{_OPENING}({_ACT})?", re.IGNORECASE)

_LAST_I = re.compile(rf"(?<!\S){_IN}?i[\W_]*$", re.IGNORECASE)
_LETTER_I = re.compile(
    r"(?:\b(?:bokstav\w*|litra)|(?<![^\W_])[a-zæøå]\)?(?:,|\s*[/\u2013-]|\s+(?:og|eller|til|samt)))"
    r"\s+i[\W_]*$",
    re.IGNORECASE,
)
"""``bokstav i``, ``bokstav h og i``: a letter too, though the act follows."""

_CHAPTER = r"(?:kapit(?:t?el|l)|kap\b|artikk?(?:el|l)|art\b\.?\s*\d|vedlegg)"
_NUMBER = r"(?<![^\W_])(?<!-)\d"

_SECOND_PROVISION = re.compile(
    rf"""{_SECTION}[\s{_ACT}]*(?:
            (?:flg|ff)\b
            # § 5-12 og 5-13, but not § 5-12, 1. og 2. ledd
            |{_JOINT}\s*(?!{_LEDD_NUMBERS})\d
            # § 43 a og b, but not § 43 a - i ACT
            |(?:[\u2013-]|\b(?:og|eller|samt|til)\b)\s*(?!{_PREPOSITION})[a-z](?![\w-])
         )
         # § 5-12 første ledd og 5-13
         |\b(?:og|eller|samt|and|or|jfr?)\b\.?\s*(?:{_CHAPTER}|\d{{1,3}}[a-z]?-\d)""",
    re.IGNORECASE | re.VERBOSE,
)

_PROVISION_WITHOUT_SIGN = re.compile(
    rf"""{_ACT}.*{_NUMBER}                    # ACT nr. 5
         |{_NUMBER}+[\s.,:)]*(?:{_IN}i\s+)?{_ACT}  # 5 i ACT
         |{_NUMBER}{{1,3}}\s?[a-z]?-\d         # 5-12
         |\b(?:{_CHAPTER}|paragraf|(?:ledd|punktum)(?:et)?\b|bokstav(?:en)?\b
              |(?:section|sec|chapter|article)s?\b)""",
    re.IGNORECASE | re.VERBOSE | re.DOTALL,
)
"""A number that stands in the title before the act's name is no provision."""

_JOINING_WORD = re.compile(
    r"(?:av|og|jfr?|etter|iht|ifølge|per|se|in|of|the|under|see|and)?", re.IGNORECASE
)
"""What only joins an act and a ``§``, an empty word included: nothing to report. The
``i`` does so only right before the act (:data:`_LAST_I`)."""

_EDGES = " ,;:?!«»\"'`“”\u2018\u2019\u2013\u2014-"
_ONE_AT_A_TIME = "check one act and one § at a time"
_SEVERAL_PROVISIONS = f"the citation names more than one provision; {_ONE_AT_A_TIME}"


class CitedText(NamedTuple):
    """A citation, and the text it is read in: there each name of an act is one word."""

    citation: str
    text: str
    names: dict[str, str]
    """How the citation writes each name that ``text`` spells otherwise."""


class CitationRead(NamedTuple):
    """One citation, read: its act and ``§``, or why it cannot be checked."""

    slug: str | None = None
    section_ids: tuple[str, ...] = ()
    """The number of the ``§``, and where it can be read in two ways the likeliest first."""
    refusal: str | None = None
    not_checked: str = ""
    otherwise: str | None = None
    """The refusal if the act has none of the numbers; ``None`` leaves it to the act."""
    rival: str | None = None
    """A number the text may mean just as well. If the act has it too, nothing is confirmed."""

    @property
    def section_id(self) -> str | None:
        """The likeliest number of the ``§``."""
        return next(iter(self.section_ids), None)


def spelled(citation: str, slugs: Collection[str]) -> CitedText:
    """``citation`` with each name of several words spelled as in a slug, if one of ``slugs``
    has that name.

    ``Plan- og bygningsloven`` becomes ``plan-og-bygningsloven``, one word like any other
    name. A single word is spelled anew if a slug cannot hold it: ``medisinfôrforskriften``.
    Of a citation too long to be checked nothing is read.
    """
    if len(citation) > MAX_CITATION_CHARS:
        return CitedText(citation, "", {})
    text = " ".join(citation.translate(_PLAIN).split())
    names: dict[str, str] = {}
    words = list(_WORD_OF_A_NAME.finditer(text))
    for last in reversed(range(len(words))):
        name = _name_that_ends_in(text, words[: last + 1], slugs)
        if name is not None:
            start, as_slug = name
            names[as_slug] = text[start : words[last].end()]
            text = text[:start] + as_slug + text[words[last].end() :]
    return CitedText(citation, text, names)


def read_citation(cited: CitedText, names: CitedNames, doc_id_of: DocIdOf) -> CitationRead:
    """What ``cited`` names, by what its ``names`` mean in one corpus state.

    ``slug`` is ``None`` when no single act can be told; ``refusal`` is then
    set only if there is more to say than that. ``section_ids`` is empty
    for an act alone, and for a citation that is refused with its act known.
    """
    refusal = _unreadable(cited.citation)
    if refusal is not None:
        return CitationRead(refusal=refusal)
    text = _DASHED_NUMBER.sub(lambda number: re.sub(r"[\u2013\u2212]", "-", number[0]), cited.text)
    slug, refusal = _cited_act(text, names, doc_id_of)
    marked = _BEFORE_PREPOSITION.sub(rf"\1{_IN}", _mark_act(text, slug, names))
    sections: list[str] = _CITED_SECTION.findall(marked)
    rest = _mark_sections(marked)
    if slug is None:
        return CitationRead(section_ids=tuple(sections[:1]), refusal=refusal)
    rest, refusal = _without_own_date(rest, slug, act_date(doc_id_of(slug) or ""))
    if refusal is not None:
        return CitationRead(slug=slug, refusal=refusal)
    read = _read_provision(slug, sections, _as_written(rest, cited.names))
    return read if text == cited.text else read._replace(otherwise=_SEVERAL_PROVISIONS)


def look_up(read: CitationRead, resolve: Lookup) -> tuple[str | None, str | None, str | None]:
    """The number and the heading of the cited ``§``, or a reason why it is not confirmed.

    An act alone has none of the three.
    """
    if not read.section_ids:
        return None, None, None
    section_id, section, reason = resolve(read.slug, *read.section_ids)
    if section is None:
        return (None, None, read.otherwise) if read.otherwise else (section_id, None, reason or "")
    if read.rival is not None and resolve(read.slug, read.rival)[1] is not None:
        unclear = (
            f"ambiguous citation: {read.slug!r} has both § {section_id} and § {read.rival}, "
            f"and the text does not say which is meant; {_ONE_AT_A_TIME}"
        )
        return section_id, None, unclear
    return section_id, section["heading"], None


def no_act_reason(citation: str, section_id: str | None) -> str:
    """Why a citation that names no act is invalid: nothing to read, or a § without its act."""
    dated = any(date["kind"] or date["full"] for date in DATED.finditer(citation))
    by_name = "an act is looked up by its slug or short name, not by its date and number"
    if section_id is None:
        no_act = f", and {by_name}" if dated else ""
        return f"could not parse citation {citation!r}: no § id and no known slug found{no_act}"
    no_act = f", but {by_name}" if dated else " but no act identifier"
    return f"ambiguous citation: § {section_id} found{no_act}; many acts have a section by that id"


def _unreadable(citation: str) -> str | None:
    if len(citation) > MAX_CITATION_CHARS:
        return (
            f"the citation is {len(citation)} characters long and at most "
            f"{MAX_CITATION_CHARS} can be checked; {_ONE_AT_A_TIME}"
        )
    if "§§" in citation:
        return "range citations (§§) are not supported; cite a single § section instead"
    return None


def _name_that_ends_in(
    text: str, words: list[re.Match[str]], slugs: Collection[str]
) -> tuple[int, str] | None:
    """The longest name whose last word is the last of ``words``: its start and its slug form."""
    last, end = words[-1][0].lower(), words[-1].end()
    if last != "forretningsorden" and not ENDS_LIKE_AN_ACT.search(last):
        return None
    starts = [end]
    for word in reversed(words[-_LONGEST_NAME:]):
        joined = len(starts) == 1 or text[word.end() : starts[-1]] == " "
        if not joined or re.fullmatch(_NO_WORD_OF_A_NAME, word[0], re.IGNORECASE):
            break
        starts.append(word.start())
    for start in reversed(starts[1:]):
        as_slug = derive_slug(text[start:end], "", "")
        if as_slug != text[start:end].lower() and slugs_named(slugs, as_slug):
            return start, as_slug
    return None


def _as_written(rest: str, names: dict[str, str]) -> str:
    return _SLUG.sub(lambda name: names.get(name[0], name[0]), rest) if names else rest


def _cited_act(text: str, names: CitedNames, doc_id_of: DocIdOf) -> tuple[str | None, str | None]:
    """The act the citation is about; ``None`` and the refusal when it names several.

    Of several acts the one beside the ``§`` counts, unless another name stands on its
    other side: ``ekteskapsloven § 5, arveloven``. The names are asked again, because the
    first lookup stops at slugs and does not say that another act was named by its short name.
    """
    acts, refusal = names.acts_in(text.lower())
    if not acts:
        return None, refusal
    beside = [slug for slug in acts if _BESIDE.search(_undated(text, slug, names))]
    slug = beside[0] if len(beside) == 1 else acts[0]
    marked = _undated(text, slug, names)
    words = [before or behind for before, behind in _WORD_BESIDE.findall(marked)]
    rest = _mark_act(text, slug, names)
    if len(beside) == 1:
        behind_a_pause = _BEHIND_A_PAUSE.search(marked)
        rest = " ".join(words) if behind_a_pause is None else behind_a_pause[1]
    others, unclear = names.acts_in(rest.lower())
    if others:
        named = ", ".join(sorted([slug, *others]))
        unclear = f"ambiguous citation: it names more than one act ({named}); {_ONE_AT_A_TIME}"
    if unclear is None:
        unclear = _another_act_beside(words, slug, doc_id_of(slug) or "")
    if unclear is None:
        unclear = _another_act_before(_mark_sections(_mark_act(text, slug, names)), slug, doc_id_of)
    return (slug if unclear is None else None), unclear


def _undated(text: str, slug: str, names: CitedNames) -> str:
    """``text`` with the act and the ``§`` marked, and no date between the two."""
    return DATED.sub(" ", _mark_sections(_mark_act(text, slug, names)))


def _another_act_beside(words: list[str], slug: str, doc_id: str) -> str | None:
    """Why a word beside the ``§`` that means an act unsettles ``slug``."""
    for word in words:
        act = _ACT_WORD.fullmatch(word)
        if act is not None and f"-{act['name'].lower()}" not in f"-{slug}":
            why = f"the slug {slug!r} does not carry that name"
        elif doc_id.startswith("nl-") and _THE_REGULATION.fullmatch(word):
            why = f"{slug!r} is a law"
        elif doc_id.startswith("sf-") and _THE_LAW.fullmatch(word):
            why = f"{slug!r} is a regulation"
        else:
            continue
        return f"ambiguous citation: {word!r} stands beside the §, and {why}; {_ONE_AT_A_TIME}"
    return None


def _another_act_before(marked: str, slug: str, doc_id_of: DocIdOf) -> str | None:
    """Why the words before the name of ``slug`` mean another act than ``slug`` alone."""
    half = _HALF_A_NAME.search(marked)
    if half is not None:
        return (
            f"ambiguous citation: {half[1]!r} before {slug!r} names another act too; "
            f"{_ONE_AT_A_TIME}"
        )
    marked = _POWER_TO_REGULATE.sub(" ", marked)
    title = _TITLE_OF_A_REGULATION.search(marked)
    if title is None or not (doc_id_of(slug) or "").startswith("nl-"):
        return None
    # "skatteloven § 5-12, jf. forskrift til skatteloven" names the law beside the § as well.
    rest = DATED.sub(" ", _TITLE_OF_A_REGULATION.sub(" ", marked))
    if _BESIDE.search(rest) or (_SECTION not in rest and _ACT in rest):
        return None
    return (
        f"ambiguous citation: {title['title'].strip(_EDGES + '([')!r} before {slug!r} can begin "
        "the title of a regulation; cite the regulation by its slug or short name, or the law alone"
    )


def _mark_act(text: str, slug: str | None, names: CitedNames) -> str:
    """``text`` with every name of the act replaced by :data:`_ACT`.

    The names go first: in ``§ 6 a-opplysningsloven`` the ``a`` is not part
    of the section id.
    """
    of_the_act = [name for name, acts in names.acts.items() if slug in acts]
    # The dot behind a slug ends the sentence, and the one of an abbreviation is its own.
    words = [name.rstrip(".") if name in names.slugs else name for name in of_the_act]
    either = "|".join(as_a_word(word) for word in sorted(words, key=len, reverse=True))
    return re.sub(either, _ACT, text, flags=re.IGNORECASE) if words else text


def _mark_sections(text: str) -> str:
    return _CITED_SECTION.sub(_SECTION, text)


def _without_own_date(rest: str, slug: str, own: ActDate | None) -> tuple[str, str | None]:
    """``rest`` without the date and number the act has, or why they are those of another."""
    if own is None:
        return rest, None
    dates = [date for date in DATED.finditer(rest) if _is_of_the_act(rest, date, own)]
    said = [*dates, *_NUMBER_OF_THE_ACT.finditer(rest)]
    # From the last to the first, so that no cut moves the next one.
    for date in sorted(said, key=re.Match.start, reverse=True):
        kind = date.groupdict().get("kind")
        # tolltariffen-2026 is the tariff of 2026, though it was adopted in 2025.
        same = date_said(date["said"], kind).agrees_with(own)
        if not same and date["said"] not in slug.split("-"):
            words = date[0] if kind else date["said"]
            other = f"the citation says {words!r}, but {slug!r} is {own}"
            return rest, f"{other}; check which act is meant"
        rest = rest[: date.start()] + rest[date.end() :]
    return rest, None


def _is_of_the_act(rest: str, date: re.Match[str], own: ActDate) -> bool:
    start, kind = date.start(), date["kind"]
    if kind is None and re.search(ACT_NUMBER, date["said"], re.IGNORECASE):
        title = _TITLE_BEFORE.search(rest, 0, start)
        start, kind = (title.start(), title[1]) if title else (start, None)
    behind = _BEHIND_THE_ACT.search(rest, 0, start)
    if behind is not None:
        # "skatteloven, 1999" is not the way to write the year of an act.
        return bool(kind or date["full"]) or "," not in behind[0]
    if kind is None:
        return False
    if _IN_FRONT.search(rest, 0, start) or _SECTION_BEHIND.match(rest, date.end()):
        return True
    same_kind = date_said(date["said"], kind).is_law == own.is_law
    return same_kind and _NAME_BEHIND.match(rest, date.end()) is not None


def _read_provision(slug: str, sections: list[str], rest: str) -> CitationRead:
    not_checked = _words_left(rest)
    refusal = _provision_refusal(sections, rest, not_checked)
    if refusal is not None:
        return CitationRead(slug=slug, refusal=refusal)
    numbers, then_in = tuple(sections[:1]), _NUMBER_THEN_IN.search(rest)
    if then_in is None:
        return CitationRead(slug=slug, section_ids=numbers, not_checked=not_checked)
    lettered = f"{numbers[0]} i"
    if then_in[1]:
        return CitationRead(slug, (*numbers, lettered), not_checked=not_checked)
    return CitationRead(slug, numbers, not_checked=not_checked, rival=lettered)


def _provision_refusal(sections: list[str], rest: str, unread: str) -> str | None:
    """Why the provision cannot be checked, or ``None``."""
    named = DATED.sub(" ", rest)
    distinct = {canonical_section_id(section) for section in sections}
    if len(distinct) > 1 or _SECOND_PROVISION.search(named):
        return _SEVERAL_PROVISIONS
    if "§" in rest or (not sections and _PROVISION_WITHOUT_SIGN.search(named)):
        return (
            f"only an act and one § can be checked, and {unread!r} was not read; "
            "write the provision as § and its number, or cite the act alone"
        )
    return None


def _words_left(rest: str) -> str:
    """The words nothing looked up, as written, each run between the act and the § by itself."""
    pieces = re.split(rf"([{_ACT}{_SECTION}])", rest)
    marks = [*pieces[1::2], ""]
    runs = [_trimmed(run, mark == _ACT) for run, mark in zip(pieces[::2], marks, strict=True)]
    return "; ".join(run for run in runs if run)


def _trimmed(run: str, before_the_act: bool) -> str:
    if before_the_act and not _LETTER_I.search(run):
        run = _LAST_I.sub("", run)
    words = run.replace(_IN, "").split()
    while words and _joins(words[0]):
        words.pop(0)
    while words and _joins(words[-1]):
        words.pop()
    return " ".join(words).strip(_EDGES)


def _joins(word: str) -> bool:
    return _JOINING_WORD.fullmatch(word.strip(_EDGES + ".()[]")) is not None
