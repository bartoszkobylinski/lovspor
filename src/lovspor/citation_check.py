"""Reading one citation: its act, its ``§``, and the words left over.

``validate_citation`` looks up one act and one ``§``. This module says which two those are. A
citation that names more than that (a second provision, a range, a chapter, an act on each side
of the ``§``), whose ``§`` stands beside the name of something else, or that gives the act the
date of another one is refused, and words beside the ``§`` that nothing looks up (``første ledd``)
are handed back, so that a confirmed citation never covers more than was checked. What else can
have the ``§`` is asked in :mod:`lovspor.whose_section`.
"""

import re
from collections.abc import Callable, Collection
from itertools import chain
from typing import Any, NamedTuple

from lovspor.act_address import AGAIN, has_an_address, with_addresses_read
from lovspor.act_date import ACT_NUMBER, DATED, ActDate, act_date, date_said
from lovspor.also_a_word import ALSO_A_WORD, with_words_marked
from lovspor.headings import RUNNING_SECTION_ID, canonical_section_id
from lovspor.marked_text import (
    ACT,
    EDGES,
    IN,
    NO_WORD,
    OPENING,
    PART,
    SECTION,
    SLUG_CHARACTER,
    TITLE,
    WORD,
    with_quotes_parted,
    without_dates,
    without_markup,
)
from lovspor.own_title import joined_with_titles, plain
from lovspor.rendering.slug import derive_slug
from lovspor.slug_index import ENDS_LIKE_AN_ACT, CitedNames, SlugEntry, as_a_word, slugs_named
from lovspor.title_beside import another_title_before, has_the_section, with_its_title_marked
from lovspor.whose_section import CitedAct, is_at_the_section, why_another, words_beside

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

_WORD_OF_A_NAME = re.compile(r"[^\s,;:.?!()\[\]§«»\"“”'`*]+")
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

_HALF_A_NAME = re.compile(rf"(?<!\w)([^\W\d_]+-\s+(?:og|eller)){NO_WORD}{ACT}", re.IGNORECASE)
"""``aksje- og allmennaksjeloven``: two acts. A name that has the form is one word by now."""
_AND_ITS_REGULATION = re.compile(
    rf"{SECTION}{NO_WORD}(?:i\s+{OPENING})?{ACT}[ -]*(forskrift(?:en|a)?)(?![\w-])", re.IGNORECASE
)
"""``§ 1 i strl. forskriften``, which is the one that is made under the law."""

_FORMER = (
    r"(?:gamle|gammel|gamal|gml\.|tidligere(?:\s+gjeldende)?|tidlegare(?:\s+gjeldande)?"
    r"|tidl\.|forrige|førre|opphevede|opphevet|oppheva|daværende|dåverande|eldre"
    r"|(?:da|den\s?gangs?)\s?gjeldende|(?:då|den\s?gongs?)\s?gjeldande"
    r"|old|former|previous|earlier|repealed)"
)
_DRAFT = r"(?:(?:(?:lov)?(?:forslag|utkast)|framlegg)(?:et)?)"
_FOREIGN = (
    r"(?:(?:dansk|svensk|finsk|islandsk|færøysk|tysk|østerriksk|sveitsisk|fransk|belgisk"
    r"|nederlandsk|britisk|engelsk|skotsk|irsk|amerikansk|spansk|italiensk|polsk|estisk|latvisk"
    r"|litauisk|russisk)e?|danish|swedish|finnish|icelandic|faroese|german|british|english"
    r"|american|french)"
)
_ABROAD = (
    r"(?:danmark|sverige|finland|island|færøyene|tyskland|storbritannia|england|usa|denmark|sweden"
    r"|iceland|germany|uk)"
)
_SIGNS = r"[\s«»\"“”„'`\u2018\u2019)\]]"
"""Not one that parts them: ``Vedtaket ble opphevet (forvaltningsloven § 35)``."""
_OTHERWISE = (
    rf"(?<![\w-])({_FORMER}|{_DRAFT}\s+til(?:\s+(?:en\s+)?ny(?:e|tt)?)?|{_FOREIGN}"
    rf"|(?<=\bden\s)(?!norske)[^\W\d_]+ske){_SIGNS}+(?:(?:norske?|loven){_SIGNS}+)?"
)
"""What makes the name that follows the one of a former act, of a draft or of a foreign act. The
countries are a list, but for ``den ungarske arveloven``."""
_IS_OTHERWISE = (
    r"(?:(?:nå|no|er|ble|vart|blei|den|det)\s+)*"
    rf"({_FORMER}|{_DRAFT}|{_FOREIGN})(?:\s+lov|\s+(?:i|fra|frå|ved)\b[^,;()\[\]{ACT}{SECTION}]*)?"
)
_ANOTHER_OF_THE_NAME = re.compile(
    rf"{_OTHERWISE}{ACT}|{ACT}[^\w{SECTION}]*(?:som\s+{_IS_OTHERWISE}\s*(?:$|[^\w\s])"
    rf"|[(\[,\u2013\u2014-]\s*{_IS_OTHERWISE}\s*(?:$|[)\],;\u2013\u2014-])"
    rf"|(?:{SECTION}[^,;()\[\]{ACT}{SECTION}]*)?"
    rf"[(\[]\s*(?:den\s+({_FORMER})(?:\s+(?:loven|{ACT}))?|({_FORMER})\s+(?:lov|{ACT})"
    rf"|(?:den\s+)?({_FOREIGN})(?:\s+(?:lov(?:en)?|rett|{ACT}))?|({_ABROAD}))\s*[)\]])",
    re.IGNORECASE,
)
"""``den gamle ACT § 1``, ``ACT (opphevet) § 1``, ``ACT som nå er opphevet § 1``, ``ACT § 1 (den
gamle)`` and ``ACT § 1 (gammel lov)``, but not ``ACT (opphevet § 1)`` or ``ACT § 1 (opphevet)``,
which can be said of the ``§``."""

_THE_LAW = re.compile(r"lov(?:en|a)s?", re.IGNORECASE)
_THE_REGULATION = re.compile(r"(?:forskrift(?:en|a)|reglementet|instruksen)s?", re.IGNORECASE)

_BEHIND_THE_ACT = re.compile(rf"{ACT}[^\w{SECTION}]*$")
_IN_FRONT = re.compile(
    rf"(?:^{NO_WORD}(?:(?:i|jfr?|etter|iht|ifølge|se|see|under)\b{NO_WORD})?"
    rf"|{SECTION}{NO_WORD}(?:i\s+)?)$",
    re.IGNORECASE,
)
"""Where ``lov 20. mai 2005 nr. 28`` names the act of the citation: before a title or a name."""
_SECTION_BEHIND = re.compile(rf"(?:\s+om\s[^(),\d{ACT}{SECTION}]*)?\s*{SECTION}")
"""And right before the ``§``, which is then one of the act of that date."""
_RIGHT_BEHIND_THE_SECTION = re.compile(rf"{ACT}[^\w{SECTION}]*{SECTION}\s*[(\[]?\s*$")
"""``ACT § 1 (1902)``, ``ACT § 1 av 1902``: a year before the act is the one of an earlier act."""
_A_TEXT_BEFORE = re.compile(rf"(?!.*(?:{TITLE}|[{ACT}{SECTION}]))\W*[^\W\d_]", re.IGNORECASE)
"""``Vedtak av 3. mars 2015 § 1, ACT``: so has a decision its date."""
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
            (?:flg|ff)\b|,?\s?{WORD}m\.?\s?fl{WORD}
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
         |{_NUMBER}+[\s.,:)|]*(?:{IN}i\s+)?{ACT}  # 5 i ACT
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

_TORN_APART = re.compile(rf"\[((?:[^\[\]{ACT}{SECTION}]*[{ACT}{SECTION}][^\[\]]*)?)\]")
"""Brackets around the act or its ``§``, which are the name of a link: its address is left."""

_ONE_AT_A_TIME = "check one act and one § at a time"
_SEVERAL_ACTS = f"ambiguous citation: it names more than one act ({{}}); {_ONE_AT_A_TIME}"
_SEVERAL_PROVISIONS = f"the citation names more than one provision; {_ONE_AT_A_TIME}"
_OTHER_THAN_THE_LINK = (
    f"the link and the words beside it do not name the same § of the same act; {_ONE_AT_A_TIME}"
)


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
    text, names = joined_with_titles(plain(with_addresses_read(citation, states)), states)
    slugs = [*chain.from_iterable(states)]
    words = list(_WORD_OF_A_NAME.finditer(text))
    for last in reversed(range(len(words))):
        name = _name_that_ends_in(text, words[: last + 1], slugs)
        if name is not None:
            start, as_slug = name
            names[as_slug] = text[start : words[last].end()]
            text = text[:start] + as_slug + text[words[last].end() :]
    return CitedText(citation, with_words_marked(text), names)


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
    reads: list[CitationRead] = []
    for text in cited.text.split(AGAIN):
        reads.append(_read_once(cited._replace(text=text), names, entry_of, resolve))
        if reads[-1].refusal is not None:
            return reads[-1]
    return reads[0] if len(reads) == 1 else _said_by_all(reads)


def _said_by_all(reads: list[CitationRead]) -> CitationRead:
    """The one act and ``§`` of several readings, with the words that each of them left over."""
    first = reads[0]
    if len({(read.slug, canonical_section_id(read.section_id or "")) for read in reads}) > 1:
        return CitationRead(slug=first.slug, refusal=_OTHER_THAN_THE_LINK)
    left = [words for read in reads for words in read.not_checked.split("; ")]
    # The words of the link are left over in both readings, and the second can go on behind them.
    left = [
        words
        for at, words in enumerate(left)
        if words and not any(later.startswith(words) for later in left[at + 1 :])
    ]
    rival = next((read.rival for read in reads if read.rival is not None), None)
    return first._replace(not_checked="; ".join(left), rival=rival)


def _read_once(
    cited: CitedText, names: CitedNames, entry_of: EntryOf, resolve: Lookup
) -> CitationRead:
    text = _DASHED_NUMBER.sub(lambda number: re.sub(r"[\u2013\u2212]", "-", number[0]), cited.text)
    act, refusal = _cited_act(text, names, entry_of)
    marked = _mark_act(text, act and act.slug, names)
    sections: list[str] = _CITED_SECTION.findall(marked)
    if act is None:
        return CitationRead(section_ids=tuple(sections[:1]), refusal=refusal)
    rest, refusal = _without_own_date(_mark_sections(marked), act)
    if refusal is None:
        undated, linked = _undated(text, act, names), has_an_address(cited.citation)
        refusal = _another_of_the_name(undated, act, entry_of, linked)
    if refusal is not None:
        return CitationRead(slug=act.slug, refusal=refusal)
    read = _read_provision(act.slug, sections, rest, cited.names)
    if read.section_ids and (unclear := _unclear(text, act, names, resolve)):
        return CitationRead(section_ids=read.section_ids[:1], refusal=unclear)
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
    if entry is None:
        return CitedAct(slug, "", "")
    return CitedAct(slug, entry[0], without_dates(entry[1].title or "", act_date(entry[0])))


def _cited_act(
    text: str, names: CitedNames, entry_of: EntryOf
) -> tuple[CitedAct | None, str | None]:
    """The act the citation is about, or why none can be told.

    Of several acts the one right at the ``§`` counts, by whatever name, unless another one
    stands on its other side: ``ekteskapsloven § 5, arveloven``. The others are not looked up.
    """
    told = {slug: _act_of(slug, entry_of) for slug in names.each_told_in(text.lower())}
    texts = {slug: _undated(text, act, names) for slug, act in told.items()}
    meant = [slug for slug, marked in texts.items() if is_at_the_section(marked)]
    if not meant:
        # "Forskrift til arveloven (arveforskriften), § 5": the title names another act.
        meant = [slug for slug, rest in texts.items() if names.acts_in(rest.lower()) == ([], None)]
    acts, refusal = (names.only(meant[0]) if len(meant) == 1 else names).acts_in(text.lower())
    if len(acts) != 1:
        return None, _SEVERAL_ACTS.format(", ".join(sorted(acts))) if acts else refusal
    act = told[acts[0]]
    marked = texts[act.slug]
    unclear = _another_beside(marked, act, names) or _another_act_before(marked, act)
    return (None, unclear) if unclear else (act, None)


def _another_beside(marked: str, act: CitedAct, names: CitedNames) -> str | None:
    """Why the ``§`` can be one of an act that is named right beside it too."""
    words = words_beside(marked)
    others, unclear = names.acts_in(" ".join(words).lower())
    if others and {*others} != {act.slug}:
        return _SEVERAL_ACTS.format(", ".join(sorted({act.slug, *others})))
    return unclear or _other_kind(words, act)


def _unclear(text: str, act: CitedAct, names: CitedNames, resolve: Lookup) -> str | None:
    """Why the ``§`` can be one of something else that the citation names."""
    marked = _mark_act(text, act.slug, names)
    number = _CITED_SECTION.findall(marked)[0]

    def heading() -> str | None:
        section = resolve(act.slug, number)[1]
        if section is None:
            return None
        return without_markup(_CITED_SECTION.sub("", section["heading"] or "", count=1))

    why = why_another(_undated(text, act, names), act, heading, _is_sure(text, act, names))
    if why is None:
        return None
    meant = f'if § {number} of {act.slug!r} is meant, cite "{act.slug} § {number}"'
    return f"ambiguous citation: {why}; {meant}"


def _is_sure(text: str, act: CitedAct, names: CitedNames) -> bool:
    """Whether the act stands at the ``§`` by a name that is no ordinary word."""
    acts = {name: acts for name, acts in names.acts.items() if name.rstrip(".") not in ALSO_A_WORD}
    if len(acts) == len(names.acts):
        return True
    return is_at_the_section(_undated(text, act, names._replace(acts=acts)))


def _marked(text: str, slug: str, names: CitedNames) -> str:
    return _mark_sections(_mark_act(text, slug, names))


def _undated(text: str, act: CitedAct, names: CitedNames) -> str:
    """``text`` with one sign for each name of the act, its title and its date included, and
    for the ``§``."""
    marked = without_markup(_marked(text, act.slug, names))
    undated, _refusal = _without_own_date(without_dates(marked, act_date(act.doc_id)), act)
    # "forvaltningslovens" is the act that has "forvaltningsloven" for its slug, if there is one.
    if act.slug.rpartition("-")[0] not in names.state:
        undated = act.with_its_name_marked(undated, names.acts)
    return with_quotes_parted(with_its_title_marked(undated, act, names.state))


def _other_kind(beside: list[str], act: CitedAct) -> str | None:
    """Why ``forskriften`` beside the ``§`` is not the law ``act``, or ``loven`` the regulation."""
    for word in beside:
        if act.is_law and _THE_REGULATION.fullmatch(word):
            kind = "law"
        elif act.doc_id.startswith("sf-") and _THE_LAW.fullmatch(word):
            kind = "regulation"
        else:
            continue
        why = f"{word!r} stands beside the §, and {act.slug!r} is a {kind}"
        return f"ambiguous citation: {why}; {_ONE_AT_A_TIME}"
    return None


def _another_act_before(marked: str, act: CitedAct) -> str | None:
    """Why the words beside the name of ``act`` mean another one than it alone."""
    for pattern, where in ((_HALF_A_NAME, "before"), (_AND_ITS_REGULATION, "behind")):
        if found := pattern.search(marked):
            why = f"{found[1]!r} {where} {act.slug!r} names another act too"
            return f"ambiguous citation: {why}; {_ONE_AT_A_TIME}"
    title = another_title_before(marked, act)
    if title is None:
        return None
    kind = "law" if act.is_law else "regulation"
    return (
        f"ambiguous citation: {title!r} before {act.slug!r} can begin the title of another act; "
        f"cite that act by its slug or short name, or the {kind} alone"
    )


def _another_of_the_name(marked: str, act: CitedAct, entry_of: EntryOf, linked: bool) -> str | None:
    """Why ``den gamle arveloven § 5`` is no ``§`` of the act that has the name.

    ``den gamle arveloven`` may stand beside ``arveloven § 5``, but not beside no more than the
    address of the act.
    """
    found = _ANOTHER_OF_THE_NAME.search(marked)
    if found is None or (not linked and has_the_section(_ANOTHER_OF_THE_NAME.sub(";", marked))):
        return None
    said = next(filter(None, found.groups()))
    is_the_former = re.fullmatch(_FORMER, said, re.IGNORECASE) and _lost_its_name(act, entry_of)
    return None if is_the_former else _is_not(act, said)


def _lost_its_name(act: CitedAct, entry_of: EntryOf) -> bool:
    """Whether a later act has the name for its slug: ``den gamle forvaltningsloven`` is
    ``forvaltningsloven-fvl``."""
    named = entry_of(act.slug.rpartition("-")[0])
    own, later = act_date(act.doc_id), act_date(named[0]) if named else None
    return own is not None and later is not None and own < later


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
    words += [doc_id for doc_id, _record in names.state.claims(slug or "")]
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
    if _RIGHT_BEHIND_THE_SECTION.search(rest, 0, start) and _is_older(date, own):
        return True
    if kind is None and re.search(ACT_NUMBER, date["said"], re.IGNORECASE):
        title = _TITLE_BEFORE.search(rest, 0, start)
        start, kind = (title.start(), title[1]) if title else (start, None)
    behind = _BEHIND_THE_ACT.search(rest, 0, start)
    if behind is not None:
        # "skatteloven, 1999" is not the way to write the year of an act.
        return bool(kind or date["full"]) or "," not in behind[0]
    has_the_section = _SECTION_BEHIND.match(rest, date.end()) is not None
    if kind is None:
        return bool(has_the_section and date["full"] and _A_TEXT_BEFORE.match(rest[:start]))
    if has_the_section or _IN_FRONT.search(rest, 0, start):
        return True
    same_kind = date_said(date["said"], kind).is_law == own.is_law
    return same_kind and _NAME_BEHIND.match(rest, date.end()) is not None


def _is_older(date: re.Match[str], own: ActDate) -> bool:
    said = date_said(date["said"]).year
    return said is not None and own.year is not None and said < own.year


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
    pieces = re.split(rf"([{ACT}{SECTION}])", _TORN_APART.sub(r"\1 ", rest))
    marks = [*pieces[1::2], ""]
    runs = [_trimmed(run, mark == ACT) for run, mark in zip(pieces[::2], marks, strict=True)]
    return "; ".join(run for run in runs if re.search(r"[^\W_]|§", run))


def _trimmed(run: str, before_the_act: bool) -> str:
    if before_the_act and not _LETTER_I.search(run):
        run = _LAST_I.sub("", run)
    words = re.sub(rf"[{IN}{WORD}]", "", run).split()
    while words and _joins(words[0]):
        words.pop(0)
    while words and _joins(words[-1]):
        words.pop()
    return " ".join(words).strip(EDGES)


def _joins(word: str) -> bool:
    return _JOINING_WORD.fullmatch(word.strip(EDGES + ".()[]")) is not None
