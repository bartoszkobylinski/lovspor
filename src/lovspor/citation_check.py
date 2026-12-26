"""Reading one citation: its act, its ``§``, and the words left over.

``validate_citation`` looks up one act and one ``§``. This module says which two those are. A
citation that names more than that (a second provision, a range, a chapter, an act on each side
of the ``§``), whose ``§`` stands beside the name of something else, or that gives the act the
date of another one is refused, and words beside the ``§`` that nothing looks up (``første ledd``)
are handed back, so that a confirmed citation never covers more than was checked.
"""

import re
from collections.abc import Callable, Collection
from itertools import chain
from typing import Any, NamedTuple

from lovspor.act_date import ACT_NUMBER, DATED, ActDate, act_date, date_said
from lovspor.headings import RUNNING_SECTION_ID, canonical_section_id
from lovspor.own_title import joined_with_titles, plain
from lovspor.rendering.slug import derive_slug
from lovspor.slug_index import ENDS_LIKE_AN_ACT, CitedNames, SlugEntry, as_a_word, slugs_named
from lovspor.whose_section import (
    ACT,
    ANOTHER_SOURCE,
    BETWEEN,
    EDGES,
    IN,
    KIND_OF_ACT,
    NAME,
    NO_WORD,
    OPENING,
    PART,
    PARTS,
    SAME_SENTENCE,
    SECTION,
    SIGNS,
    SLUG_CHARACTER,
    THE,
    TITLE,
    TITLE_GOES_ON,
    WORD_BESIDE,
    CitedAct,
    another_name,
    before_an_abbreviation,
    listed_with,
    where_else,
)

EntryOf = Callable[[str], SlugEntry | None]

Lookup = Callable[..., tuple[str, dict[str, Any] | None, str | None]]
"""The first of the numbers that an act has, with its section, or why there is none."""

MAX_CITATION_CHARS = 1_000
"""Every act is looked for in the citation, so its length is bounded. The longest title of a
current act had 538 characters on 2026-12-23, the longest slug 198."""

_DASHED_NUMBER = re.compile(
    r"(?:§|\bparagraf(?:en)?\b)\s*\d+(?:\s?[a-z])?(?:[\u2013\u2212-]\d+[a-z]?)+", re.IGNORECASE
)
"""``§ 14\u20139``: § 14-9 with a dash for its hyphen, or §§ 14 to 9. The act decides."""

_WORD_OF_A_NAME = re.compile(r"[^\s,;:.()\[\]§«»\"“”'`*]+")
_NO_WORD_OF_A_NAME = r"[\W_]+|[^\W\d_]|av|etter|for|iht|innen|lar|om|se|som|til"
"""``forskrift til skatteloven`` describes an act and is the name of none, and ``se loven``
is no ``se-loven``. A single letter is part of the number before it: ``§ 6 a``. The dash of
``§ 6 \u2013 skatteloven`` belongs to neither."""
_LONGEST_NAME = 5
"""Words in the longest name of the corpus of December 2026 that has none of those."""

_SLUG = re.compile(rf"{SLUG_CHARACTER}+")
_CITED_SECTION = re.compile(
    rf"(?:§|\bparagraf(?:en)?\b)\s*({RUNNING_SECTION_ID.pattern})", re.IGNORECASE
)

_THEN_IN = rf"{SECTION}{PARTS}{BETWEEN}i\s+{OPENING}"

_BESIDE = re.compile(
    rf"{ACT}(?:(?![;/&+]|[.!?]\s)[\W_])*{SECTION}|{SECTION}[\W_]*(?:i\s+)?{ACT}|{_THEN_IN}{ACT}",
    re.IGNORECASE,
)
"""``ACT § 1``, ``§ 1 ACT`` and ``§ 1 første ledd i ACT``, but not ``Se ACT. § 1 i avtalen``."""

_HALF_A_NAME = re.compile(rf"(?<!\w)([^\W\d_]+-\s+(?:og|eller)){NO_WORD}{ACT}", re.IGNORECASE)
"""``aksje- og allmennaksjeloven``: two acts. A name that has the form is one word by now."""

_FORMER = (
    r"(?:gamle|gammel|gamal|gml\.|tidligere(?:\s+gjeldende)?|tidlegare(?:\s+gjeldande)?"
    r"|tidl\.|forrige|førre|opphevede|opphevet|oppheva|daværende|dåverande|eldre"
    r"|(?:da|den\s?gangs?)\s?gjeldende|(?:då|den\s?gongs?)\s?gjeldande)"
)
_OTHERWISE = (
    rf"(?<![\w-])({_FORMER}"
    r"|(?:(?:lov)?(?:forslag|utkast)|framlegg)(?:et)?\s+til(?:\s+(?:en\s+)?ny(?:e|tt)?)?"
    r"|(?:dansk|svensk|finsk|islandsk|færøysk|tysk|østerriksk|sveitsisk|fransk|belgisk"
    r"|nederlandsk|britisk|engelsk|skotsk|irsk|amerikansk|spansk|italiensk|polsk|estisk|latvisk"
    r"|litauisk|russisk)e?)\s+"
)
"""What makes the name that follows the one of a former act, of a draft or of a foreign act."""
_OF_ITS_KIND = rf"([^\W\d_]*{KIND_OF_ACT}(?:en|et|a)?)(?![\w-])"
_ANOTHER_BY_ONE_WORD = re.compile(
    rf"{_OTHERWISE}{_OF_ITS_KIND}(?:\s+om\s[^,;:()\[\]{ACT}{SECTION}]*)?{NO_WORD}{SECTION}"
    rf"|{_THEN_IN}{THE}{_OTHERWISE}{_OF_ITS_KIND}",
    re.IGNORECASE,
)
"""``eldre arvelov § 1, jf. ACT``, ``§ 1 i dansk arvelov, jf. ACT``."""
_ANOTHER_OF_THE_NAME = re.compile(rf"{_OTHERWISE}{ACT}", re.IGNORECASE)
"""``den gamle ACT § 1``."""

_CHANGE = (
    r"lov\s+om\s+(?:[^\W\d_]+\s+){0,3}"
    r"(?:endring|ikrafts|ikrafttre|opphev|unntak|unnatak)[^\W\d_]*"
)
"""A law about another law, which its title names: ``lov om visse endringer i arveloven``."""
_AND_ANOTHER = (
    r"(?:[,/\u2013\u2014-]|\b(?:og|eller|samt)\b)[\W_]*"
    rf"(?:(?:i|også|ny|den|det|[^\W\d_]+e)\s+){{0,2}}{TITLE}"
    rf"|{ANOTHER_SOURCE}"
)
_NAMED_IN_BRACKETS = r"\([^()]*(?:lov|forskrift)(?:en|a)\b"
_OWN_TITLE = re.compile(
    rf"{TITLE}(?:{SAME_SENTENCE}(?!{_AND_ANOTHER}|{_NAMED_IN_BRACKETS})[^;{ACT}{SECTION}])*?"
    rf"[(\[]{SIGNS}(?:(?:heretter|også|kalt|slug)\b{SIGNS})*{ACT}"
    rf"|{ACT}{NO_WORD}[(\[]{NO_WORD}{TITLE}"
    rf"(?:[^()\[\]{ACT}{SECTION}]|\([^()\[\]{ACT}{SECTION}]*\))*+[)\]]",
    re.IGNORECASE,
)
"""``Lov om arv (arveloven)``, ``arveloven (lov om arv)``: both are names of the one act. The title
ends where another begins, or another name follows it in brackets."""
_IN_BRACKETS_BEHIND = re.compile(
    rf"(?<!{SLUG_CHARACTER})({NAME.pattern})\s*[(\[]{NO_WORD}{ACT}(?={NO_WORD}[)\]])"
    rf"{NO_WORD}{SECTION}",
    re.IGNORECASE,
)
"""``arveloven (ACT) § 1``: brackets there give another name of the act before them."""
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

_ABOUT_THE_ACT = (
    rf"lov(?:en)?\s+om\b(?=(?:[^;:,.()\[\]{ACT}{SECTION}]|\bm\.\s?m\.|,\s+og\b)*"
    rf"\b(?:i|av|fra|til)\s+{ACT})"
)
_TRANSITION = r"overgangs(?:regl|bestemmels|føresegn)[^\W\d_]*"
_LAWS_IN_A_ROW = (
    rf"(?=[^;{ACT}{SECTION}]*(?:lov(?:en|a)(?:-[\w-]+)?|[^\W\d_]l\.)"
    rf",?\s+(?:og|(?:og/)?eller|samt)\s+{ACT})"
)
_TITLE_WITH_THE_ACT = re.compile(
    rf"""(?<!\w)(?P<title>
            (?:{_TRANSITION}(?=\s+etter\b)
              |(?P<change>{_CHANGE}|{_ABOUT_THE_ACT})
              |(?:[^\W\d_]*forskrift(?:ene(?=\s+til\b)|en|er|a)?|forskr\.?|{_TRANSITION})
               (?:\s+(?:(?:av|nr\.?)\s+)?\d[^;,(){ACT}{SECTION}]{{0,40}}?  # its own date, number
                 |\s+\([^(){ACT}{SECTION}]{{0,40}}\))?
               \s+(?:om|til|for)\b)
            (?P<laws>{_LAWS_IN_A_ROW})?
            (?:(?!\b(?:jfr?|se|hjemmel|heimel|hjemlet|hjemla|heimla
                      |gitt|gjeve|gjevne|fastsatt|fastsett)\b
                 |[.!?]\s+(?-i:[A-ZÆØÅ])|[^\W\d_]{{4}}[.!?]\s+{ACT})
               [^;{ACT}{SECTION}])*
         )(?(change)|(?(laws)|(?<!\bog\ )(?<!\beller\ )(?<!\bsamt\ ))){ACT}(?:\s*\({ACT}\))*""",
    re.IGNORECASE | re.VERBOSE,
)
"""``Forskrift til ACT``, ``Forskrift om gebyr etter ACT``: the regulation has a ``§`` 1 too,
and the title does not say what the act is called. So has ``Lov om ikraftsetting av ACT``. Not
``forskrift etter ACT § 1`` or ``gitt med hjemmel i ACT § 1``, where the ``§`` is the one of the
law it is made under. ``Forskrift om gebyr og ACT § 1`` cites two things, unless a law stands
before the ``og`` as well."""

_BEHIND_THE_ACT = re.compile(rf"{ACT}[^\w{SECTION}]*$")
_IN_FRONT = re.compile(
    rf"(?:^{NO_WORD}(?:(?:i|jfr?|etter|iht|ifølge|se|see|under)\b{NO_WORD})?"
    rf"|{SECTION}{NO_WORD}(?:i\s+)?)$",
    re.IGNORECASE,
)
"""Where ``lov 20. mai 2005 nr. 28`` names the act of the citation: before a title or a name."""
_SECTION_BEHIND = re.compile(rf"(?:\s+om\s[^(),\d{ACT}{SECTION}]*)?\s*{SECTION}")
"""And right before the ``§``, which is then one of the act of that date."""
_NAME_BEHIND = re.compile(
    rf"(?:[^()\d{ACT}{SECTION}]*\({NO_WORD}(?:(?:heretter|også|kalt)\b{NO_WORD})*|{NO_WORD})"
    rf"{ACT}",
    re.IGNORECASE,
)
"""And before the name in brackets or right before it, if that is an act of the same kind. The
law in ``Forskrift til lov 24. mars 2000 nr. 16 (…forskriften)`` is not the regulation."""
_TITLE_BEFORE = re.compile(
    rf"(?<![\w-])(lov|forskrift)\s+om\s(?:(?!\b(?:lov|forskrift)\b"
    rf"|(?:lov(?:en|a)|avtale|konvensjon|overenskomst|res\.)\s+(?:av\s+)?$)"
    rf"[^()\d{ACT}{SECTION}])*$",
    re.IGNORECASE,
)
"""``Lov om arv m.m.`` before ``av 3. mars 1972 nr. 5``, not ``Forskrift om gjennomføring av
nordisk konvensjon``: that date is the one of the convention. One without a number can be, too."""
_NUMBER_OF_THE_ACT = re.compile(rf"(?<={ACT} )(?P<said>{ACT_NUMBER})(?= ?{SECTION})", re.IGNORECASE)

_JOINT = (
    r"(?:[,;/&+\u2013\u2014\u2212-]"
    r"|\b(?:og|eller|samt|and|or|to|til(?:\s+og\s+med)?|jfr?)\b\.?)"
)
_LEDD_NUMBERS = rf"\d+\.?(?:\s*{_JOINT}\s*\d+\.?)*\s*{PART}"

_PREPOSITION = (
    rf"i(?:\.[^\W\d_]\b|\s+{OPENING}(?:{ACT}|(?:1[6-9]|20)\d\d\b(?!\.?\s*{PART})"
    rf"|(?!i\b|(?:\S+\s+)?{PART}|(?:nr|bokstav\w*|litra|flg|ff)\b|{_JOINT})[^\W\d_]))"
)
"""An ``i`` before the act, a year or another word, or in ``i.f.``. Before anything else it
is a letter of the number: ``§ 28 i``, ``§ 28 i første ledd``, ``§ 28 i (ACT)``."""
_BEFORE_PREPOSITION = re.compile(rf"(?<=\d)(\s+)(?={_PREPOSITION})", re.IGNORECASE)
_NUMBER_THEN_IN = re.compile(rf"{SECTION}\s+{IN}i\s+{OPENING}({ACT})?", re.IGNORECASE)

_LAST_I = re.compile(rf"(?<!\S){IN}?i[\W_]*$", re.IGNORECASE)
_LETTER_I = re.compile(
    r"(?:\b(?:bokstav\w*|litra)|(?<![^\W_])[a-zæøå]\)?(?:,|\s*[/\u2013-]|\s+(?:og|eller|til|samt)))"
    r"\s+i[\W_]*$",
    re.IGNORECASE,
)
"""``bokstav i``, ``bokstav h og i``: a letter too, though the act follows."""

_CHAPTER = r"(?:kapit(?:t?el|l)|kap\b|artikk?(?:el|l)|art\b\.?\s*\d|vedlegg)"
_NUMBER = r"(?<![^\W_])(?<!-)\d"

_SECOND_PROVISION = re.compile(
    rf"""{SECTION}[\s{ACT}]*(?:
            (?:flg|ff|mfl)\b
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
    rf"""{ACT}.*{_NUMBER}                    # ACT nr. 5
         |{_NUMBER}+[\s.,:)]*(?:{IN}i\s+)?{ACT}  # 5 i ACT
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

_ONE_AT_A_TIME = "check one act and one § at a time"
_SEVERAL_ACTS = f"ambiguous citation: it names more than one act ({{}}); {_ONE_AT_A_TIME}"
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


def spelled(citation: str, *states: Collection[str]) -> CitedText:
    """``citation`` with each name of several words spelled as in a slug, if an act in ``states``,
    the slugs of one or more corpus states, has that name.

    ``Plan- og bygningsloven`` becomes ``plan-og-bygningsloven``, one word like any other
    name, and the title of an act beside its slug becomes the slug. A single word is spelled
    anew if a slug cannot hold it: ``medisinfôrforskriften``. Of a citation too long to be
    checked nothing is read.
    """
    if len(citation) > MAX_CITATION_CHARS:
        return CitedText(citation, "", {})
    text, names = joined_with_titles(plain(citation), states)
    slugs = [*chain.from_iterable(states)]
    words = list(_WORD_OF_A_NAME.finditer(text))
    for last in reversed(range(len(words))):
        name = _name_that_ends_in(text, words[: last + 1], slugs)
        if name is not None:
            start, as_slug = name
            names[as_slug] = text[start : words[last].end()]
            text = text[:start] + as_slug + text[words[last].end() :]
    return CitedText(citation, text, names)


def read_citation(
    cited: CitedText, names: CitedNames, entry_of: EntryOf, resolve: Lookup
) -> CitationRead:
    """What ``cited`` names, by what its ``names`` mean in one corpus state.

    ``slug`` is ``None`` when no single act can be told; ``refusal`` is then
    set only if there is more to say than that. ``section_ids`` is empty
    for an act alone, and for a citation that is refused with its act known.
    """
    refusal = _unreadable(cited)
    if refusal is not None:
        return CitationRead(refusal=refusal)
    text = _DASHED_NUMBER.sub(lambda number: re.sub(r"[\u2013\u2212]", "-", number[0]), cited.text)
    slug, refusal = _cited_act(text, names, entry_of, resolve)
    marked = _mark_act(text, slug, names)
    sections: list[str] = _CITED_SECTION.findall(marked)
    rest = _mark_sections(marked)
    if slug is None:
        return CitationRead(section_ids=tuple(sections[:1]), refusal=refusal)
    if refusal is None:
        rest, refusal = _without_own_date(rest, _act_of(slug, entry_of))
    if refusal is not None:
        return CitationRead(slug=slug, refusal=refusal)
    read = _read_provision(slug, sections, rest, cited.names)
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


def _unreadable(cited: CitedText) -> str | None:
    if len(cited.citation) > MAX_CITATION_CHARS:
        return (
            f"the citation is {len(cited.citation)} characters long and at most "
            f"{MAX_CITATION_CHARS} can be checked; {_ONE_AT_A_TIME}"
        )
    if "§§" in cited.text:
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


def _act_of(slug: str, entry_of: EntryOf) -> CitedAct:
    entry = entry_of(slug)
    title = _without_dates(entry[1].title or "") if entry else ""
    return CitedAct(slug, entry[0] if entry else "", title)


def _cited_act(
    text: str, names: CitedNames, entry_of: EntryOf, resolve: Lookup
) -> tuple[str | None, str | None]:
    """The act the citation is about; ``None`` and the refusal when it names several. With an
    act the refusal says that another one of its name is meant.

    Of several acts the one beside the ``§`` counts, by whatever name, unless another name
    stands on its other side: ``ekteskapsloven § 5, arveloven``. The others are not looked up.
    """
    told = names.each_told_in(text.lower())
    texts = {slug: _undated(text, _act_of(slug, entry_of), names) for slug in told}
    beside = [slug for slug, marked in texts.items() if _BESIDE.search(marked)]
    counted = names.only(beside[0]) if len(beside) == 1 else names
    acts, refusal = counted.acts_in(text.lower())
    if not acts:
        return None, refusal
    act = _act_of(acts[0], entry_of)
    marked = texts[act.slug]
    rest = where_else(marked, act) if len(beside) == 1 else marked
    if not rest and names.only_abbreviate(act.slug):
        rest = before_an_abbreviation(marked, names.name_of(act.slug))
    dated = _marked(text, act.slug, names)
    unclear = _another_named(rest, marked, act, names) or _another_act_before(dated, marked, act)
    # The date of another act, which is read next, says more than its title.
    if unclear is None and _without_own_date(dated, act)[1] is None:
        other = another_name(rest, marked, act, lambda: _headings(act.slug, text, names, resolve))
        unclear = _can_be_one_of(other, marked, act)
        if unclear is None:
            return act.slug, _another_of_the_name(marked, act, entry_of)
    return (act.slug if unclear is None else None), unclear


def _another_named(rest: str, marked: str, act: CitedAct, names: CitedNames) -> str | None:
    """Why the ``§`` can be one of another act that is named in ``rest`` or beside the ``§``."""
    words = WORD_BESIDE.findall(marked)
    # Of a title that is cut short the law can be the last word: "Endringer i matloven (ACT) § 1".
    named = _IN_BRACKETS_BEHIND.findall(marked)
    two_names = [name for name in named if not act.has_in_its_title(name)]
    near = [rest, *map("".join, words), *two_names]
    others, unclear = names.acts_in(" ".join(near).lower())
    if others:
        return _SEVERAL_ACTS.format(", ".join(sorted([act.slug, *others])))
    return unclear or _other_kind(words, act)


def _headings(slug: str, text: str, names: CitedNames, resolve: Lookup) -> list[str] | None:
    """The heading of the cited ``§`` and the one of its chapter; ``None`` without such a ``§``."""
    numbers = _CITED_SECTION.findall(_mark_act(text, slug, names))
    section = resolve(slug, numbers[0])[1] if numbers else None
    return [section[of] or "" for of in ("heading", "parent_chapter")] if section else None


def _can_be_one_of(other: str | None, marked: str, act: CitedAct) -> str | None:
    """Why the ``§`` can be one of ``other``, or of a text that the act is only listed with."""
    if other is not None:
        why = f"the § can be one of {other!r}, and the slug {act.slug!r} does not carry that name"
    elif (word := listed_with(marked)) and not _LETTER_I.search(marked.partition(ACT)[0]):
        why = f"{word!r} stands between the § and {act.slug!r}, so the § can be one of another text"
    else:
        return None
    return f"ambiguous citation: {why}; {_ONE_AT_A_TIME}"


def _marked(text: str, slug: str, names: CitedNames) -> str:
    return _mark_sections(_mark_act(text, slug, names))


def _undated(text: str, act: CitedAct, names: CitedNames) -> str:
    """``text`` with the act, given by name or by name and title, and the ``§`` marked, and no
    date between the two."""
    return _OWN_TITLE.sub(
        lambda title: ACT if _is_its_own(title[0], act) else title[0],
        _without_dates(_marked(text, act.slug, names)),
    )


def _without_dates(marked: str) -> str:
    """``lov 14. juni 2019 nr. 21 om arv`` is the title ``lov om arv`` without its date. The year
    in ``NS-EN 1990:2002`` and ``rundskriv nr. 5/2020`` is a part of the number."""

    def kind(date: re.Match[str]) -> str:
        beside = f"{marked[: date.start()][-2:]} {marked[date.end() :][:2]}"
        if date["kind"] is None and re.search(r"\w[/:] | [/:]\d", beside):
            return date[0]
        titled = date["kind"] and TITLE_GOES_ON.match(marked, date.end())
        return f" {date['kind'].rstrip(' /-')}" if titled else " "

    return DATED.sub(kind, marked)


def _is_its_own(title: str, act: CitedAct) -> bool:
    """Not ``forskrift om gebyr (arveloven)``, which gives the law that the regulation is made
    under, nor ``lov om endringer i lov om arv (arveloven)``, which gives the law it changes,
    unless the act has that title."""
    kinds: list[str] = re.findall(TITLE, title.lower())
    if not act.is_law:
        return kinds[0] != "lov"
    changes_a_law = re.match(_CHANGE, title, re.IGNORECASE) and len(kinds) > 1
    return act.has_title(title) or not (kinds[0].startswith("forskr") or changes_a_law)


def _other_kind(beside: list[tuple[str, ...]], act: CitedAct) -> str | None:
    """Why ``forskriften`` beside the ``§`` is not the law ``act``, or ``loven`` the regulation."""
    for word in map("".join, beside):
        if act.is_law and _THE_REGULATION.fullmatch(word):
            kind = "law"
        elif act.doc_id.startswith("sf-") and _THE_LAW.fullmatch(word):
            kind = "regulation"
        else:
            continue
        why = f"{word!r} stands beside the §, and {act.slug!r} is a {kind}"
        return f"ambiguous citation: {why}; {_ONE_AT_A_TIME}"
    return None


def _another_act_before(marked: str, undated: str, act: CitedAct) -> str | None:
    """Why the words before the name of ``act`` mean another one than it alone."""
    half = _HALF_A_NAME.search(marked)
    if half is not None:
        return (
            f"ambiguous citation: {half[1]!r} before {act.slug!r} names another act too; "
            f"{_ONE_AT_A_TIME}"
        )
    title = _TITLE_WITH_THE_ACT.search(_POWER_TO_REGULATE.sub(" ", marked))
    if title is None or not act.is_law:
        return None
    # "skatteloven § 5-12, jf. forskrift til skatteloven" names the law beside the § as well.
    if _has_the_section(_TITLE_WITH_THE_ACT.sub(" ", _POWER_TO_REGULATE.sub(" ", undated))):
        return None
    said = title["title"].strip(EDGES + "([")
    return (
        f"ambiguous citation: {said!r} before {act.slug!r} can begin the title of another act; "
        "cite that act by its slug or short name, or the law alone"
    )


def _another_of_the_name(marked: str, act: CitedAct, entry_of: EntryOf) -> str | None:
    """Why ``den gamle arveloven § 5`` is no ``§`` of the act that has the name."""
    found = _ANOTHER_BY_ONE_WORD.search(marked)
    if found is None:
        found = _ANOTHER_OF_THE_NAME.search(marked)
        if found is None or _has_the_section(_ANOTHER_OF_THE_NAME.sub(";", marked)):
            return None
    said, *noun = filter(None, found.groups())
    is_the_former = re.fullmatch(_FORMER, said, re.IGNORECASE) and _lost_its_name(act, entry_of)
    return None if is_the_former and all(map(act.is_a, noun)) else _is_not(act, said)


def _lost_its_name(act: CitedAct, entry_of: EntryOf) -> bool:
    """Whether a later act has the name for its slug: ``den gamle forvaltningsloven`` is
    ``forvaltningsloven-fvl``."""
    named = entry_of(act.slug.rpartition("-")[0])
    own, later = act_date(act.doc_id), act_date(named[0]) if named else None
    return own is not None and later is not None and own < later


def _has_the_section(rest: str) -> bool:
    """Whether the act stands beside the ``§``, or alone, in what is ``rest`` of a citation."""
    return _BESIDE.search(rest) is not None or (SECTION not in rest and ACT in rest)


def _is_not(act: CitedAct, said: str) -> str:
    own = act_date(act.doc_id) or "another act"
    return f"the citation says {said!r}, but {act.slug!r} is {own}; check which act is meant"


def _mark_act(text: str, slug: str | None, names: CitedNames) -> str:
    """``text`` with every name of the act replaced by :data:`ACT`, and :data:`IN` set
    before an ``i`` that is no letter of the number.

    The names go first: in ``§ 6 a-opplysningsloven`` the ``a`` is not part
    of the section id.
    """
    of_the_act = [name for name, acts in names.acts.items() if slug in acts]
    # The dot of an abbreviation is its own. Behind a slug or a whole name it ends the sentence.
    words = [
        stem if name in names.slugs or ENDS_LIKE_AN_ACT.search(stem) else name
        for name in of_the_act
        if (stem := name.rstrip("."))
    ]
    either = "|".join(as_a_word(word) for word in sorted(words, key=len, reverse=True))
    marked = re.sub(either, ACT, text, flags=re.IGNORECASE) if words else text
    return _BEFORE_PREPOSITION.sub(rf"\1{IN}", marked)


def _mark_sections(text: str) -> str:
    return _CITED_SECTION.sub(SECTION, text)


def _without_own_date(rest: str, act: CitedAct) -> tuple[str, str | None]:
    """``rest`` without the date and number the act has, or why they are those of another."""
    own = act_date(act.doc_id)
    if own is None:
        return rest, None
    dates = [date for date in DATED.finditer(rest) if _is_of_the_act(rest, date, own)]
    said = [*dates, *_NUMBER_OF_THE_ACT.finditer(rest)]
    # From the last to the first, so that no cut moves the next one.
    for date in sorted(said, key=re.Match.start, reverse=True):
        kind = date.groupdict().get("kind")
        # tolltariffen-2026 is the tariff of 2026, though it was adopted in 2025.
        same = date_said(date["said"], kind).agrees_with(own)
        if not same and date["said"] not in act.slug.split("-"):
            return rest, _is_not(act, date[0] if kind else date["said"])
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


def _read_provision(
    slug: str, sections: list[str], rest: str, names: dict[str, str]
) -> CitationRead:
    not_checked = _as_written(_words_left(rest), names)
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
    """The words nothing looked up, as written, each run between the act and the § by itself.

    Signs alone are no words: ``## Arveloven § 5``.
    """
    pieces = re.split(rf"([{ACT}{SECTION}])", rest)
    marks = [*pieces[1::2], ""]
    runs = [_trimmed(run, mark == ACT) for run, mark in zip(pieces[::2], marks, strict=True)]
    return "; ".join(run for run in runs if re.search(r"[^\W_]|§", run))


def _trimmed(run: str, before_the_act: bool) -> str:
    if before_the_act and not _LETTER_I.search(run):
        run = _LAST_I.sub("", run)
    words = run.replace(IN, "").split()
    while words and _joins(words[0]):
        words.pop(0)
    while words and _joins(words[-1]):
        words.pop()
    return " ".join(words).strip(EDGES)


def _joins(word: str) -> bool:
    return _JOINING_WORD.fullmatch(word.strip(EDGES + ".()[]")) is not None
