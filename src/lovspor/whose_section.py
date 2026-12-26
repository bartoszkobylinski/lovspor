"""What the ``§`` of a citation is one of, when that is not the act the citation names.

A ``§`` is one of what it stands beside. The citation comes here marked: :data:`ACT` stands
where the act is named and :data:`SECTION` where its ``§`` is. Something else has the ``§``

* in ``§ 1 i avtalen, ACT``, which says what the ``§`` is in;
* in ``manualen § 1, jf. ACT`` and ``manualen § 1 er i strid med ACT``, where something else
  stands right before it and words part it from the act;
* in ``gravferdsloven, særlig § 1, ACT``, where what stands before it has the form of a name;
* in ``§ 1 og ACT``, which lists two sources and does not name the first.

``Oppsigelse § 1, ACT`` names what the ``§`` is about, and so can words that the heading of the
``§``, the one of its chapter, or the title of the act holds.
"""

import re
from collections.abc import Callable, Iterator
from itertools import chain
from typing import NamedTuple

# Control characters, which are removed from the citation itself. The last stands before an
# "i" that is no letter of the number.
ACT = "\x00"
SECTION = "\x01"
IN = "\x02"

EDGES = " ,;:?!«»\"'`“”\u2018\u2019\u2013\u2014-"
_AROUND = EDGES + "/&+"
SLUG_CHARACTER = r"[a-z0-9æøåäöü-]"
NAME = re.compile(rf"{SLUG_CHARACTER}+\.?", re.IGNORECASE)
"""One word that may name an act, cut as :mod:`lovspor.slug_index` cuts it."""

NO_WORD = rf"(?:[^\w{ACT}{SECTION}]|_)*"
SIGNS = rf"(?:[^\w()\[\]{ACT}{SECTION}]|_)*"
BETWEEN = rf"[^\w()\[\]«»{ACT}{SECTION}]*"
OPENING = r"[\[`'«\"“”„\u2018\u2019*_]*"
PART = r"(?:ledd|punktum|punkt|pkt|setning|strekpunkt|avsnitt)\b"
_ORDINAL = r"første|fyrste|andre|annet|tredje|fjerde|femte|sjette|siste"
PARTS = (
    rf"(?:{BETWEEN}(?:(?:(?:og|eller|til)\s+)?(?:{PART}|(?:\d+|[^\W\d_]"
    rf"|nr|litra|bokstav\w*|kap(?:it\w*)?|{_ORDINAL})\b(?:\.?\))?)"
    rf"|[(\[][^()\[\]{ACT}{SECTION}]*[)\]]|«[^«»{ACT}{SECTION}]*»))*"
)
"""``første ledd``, ``bokstav a og b``, ``«Overskrift»``: what may follow the number of a ``§``.
A full stop is read before the next part only: read in two ways, each would double the time."""

KIND_OF_ACT = r"(?:lov|forskr(?:ift)?|reglement|instruks)"
_OF_WHAT = r"\s+(?:om|um|som|til|for|av)\b"
_NUMBERED = r"(?:\s+(?:av\s+)?(?:nr\.?\s*)?\d[\d./-]*)*"
TITLE = (
    r"(?<![\w-])(?:(?:midlertidig|mellombels)\s+)?"
    rf"(stortingsvedtak|{KIND_OF_ACT})(?:en|et|er|a)?\.?{_NUMBERED}{_OF_WHAT}"
)
"""How a title begins: ``Lov om``, ``den nye loven om``, ``lov nr. 47 om``, ``Forskrift til``."""
TITLE_GOES_ON = re.compile(_OF_WHAT, re.IGNORECASE)
SAME_SENTENCE = (
    r"(?!(?<!\bjf)(?<!\bjfr)(?<!\bcf)(?<!\btidl)(?<!\biht)(?<!\bkap)"
    rf"[.!?]\s+(?:{ACT}|(?-i:[A-ZÆØÅ])))"
)
"""No sentence ends in ``jf. ACT``."""
ANOTHER_SOURCE = (
    r"(?<![\w-])(?:jfr?|jamf(?:ør\w*)?|jevnf(?:ør\w*)?|cf|se|sjå|see|sml|smh"
    r"|sammenlign(?:es?|et)?|samanlikn(?:ast?|a)?"
    r"|(?:sammenholdt|samanhalde)\s+med|i\s+tillegg\s+til)(?![\w-])"
)
"""Words behind which a citation goes on to another source."""

_ACT_WORD = re.compile(
    rf"(?P<name>.*[^\W_]-?{KIND_OF_ACT}|{KIND_OF_ACT}-.+|(?:nl|sf)-\d+-\d+)"
    r"(?:en|et|a)?s?(?:-.+)?\.?",
    re.IGNORECASE,
)
"""``ekteskapslovens``, ``ekteskapsloven-ekt``, ``forskrift-om-skifte``, ``nl-19910704-047``: a
word that names an act whether the corpus has it or not, unlike ``lovens`` alone."""
_NAME_BESIDE = rf"(?:{SLUG_CHARACTER}+-\s+(?:og|eller)\s+)?({NAME.pattern})"
WORD_BESIDE = re.compile(
    rf"(?<!{SLUG_CHARACTER})({NAME.pattern})(?={NO_WORD}{SECTION})"
    rf"|{SECTION}{NO_WORD}(?:i\s+{_NAME_BESIDE}|{_NAME_BESIDE})",
    re.IGNORECASE,
)
"""The word directly before the ``§``, the one after ``§ 1 i``, and the one directly behind the
``§``. Of ``plan- og bygningsloven`` it is the second, which has the ending of both."""
_ALSO_A_WORD = {"fjell.", "inkl.", "sjøl."}
"""Abbreviations that are words too: ``arveloven, inkl. § 1`` is "§ 1 included"."""
_AS_A_SOURCE = re.compile(
    rf"(?:{ANOTHER_SOURCE}\.?(?:\s+også)?|\b(?:etter|iht\.?|ifølge|medhold\s+av|hjemmel\s+i))"
    rf"\s+{ACT}{NO_WORD}{SECTION}",
    re.IGNORECASE,
)
"""``arveloven, jf. inkl. § 1``: here it is none."""
_RUN_TOGETHER = re.compile(
    rf"(?<!{SLUG_CHARACTER})({NAME.pattern})\s+{ACT}{NO_WORD}{SECTION}", re.IGNORECASE
)

_LIKE_A_SLUG = re.compile(
    rf"{SECTION}{PARTS}|(?<![\w-])((?!sørge-for-)[^\W\d_]+(?:-[^\W_]+)*?"
    r"-(?:av|etter|for|fra|i|med|mellom|mot|og|om|på|til|um|under|ved)(?:-[^\W_]+)+)(?![\w-])",
    re.IGNORECASE,
)
"""``bergverksordning-for-svalbard``, but not ``føre-var-prinsippet``. Not in the brackets behind
a ``§``, where it is the heading."""
_WHAT_IT_IS_ABOUT = re.compile(
    rf"(?<={ACT}){NO_WORD}(?=(?:om|um|for|i)\s)(?:(?!{ANOTHER_SOURCE})[^,;:()\[\]{ACT}{SECTION}])*",
    re.IGNORECASE,
)
"""``ACT om endring av avtalen § 1``, ``ACT for inntektsåret 2025 § 1``: words of the act, and no
name of another."""

THE = (
    r"(?:the\s+|(?:(?:den|det|de|dei|selve)\s+(?:[^\W\d_]+e\s+)?|(?:en|ei|et|ein|eit)\s+)?"
    r"(?:(?:ny|nytt|tidligere|tidlegare|gjeldende|nåværende|tilsvarende|nevnte|samme|same)\s+)?)"
)
"""What may lead to a name: ``§ 1 i den nye avtalen``, ``§ 1 i en tidligere lov om skifte``."""

_ONE_PART = rf"(?:{SAME_SENTENCE}(?!{ANOTHER_SOURCE})[^,;(){ACT}{SECTION}])"
_TITLE_BESIDE = re.compile(
    rf"(?={TITLE})({_ONE_PART}++)(?:{SAME_SENTENCE}[^;{SECTION}])*{SECTION}"
    rf"|{SECTION}{PARTS}{BETWEEN}"
    rf"(?:[(\[]?(?:(?:i|av|in|of)\s+{THE}|(?=lov)))?{OPENING}"
    rf"({TITLE}{_ONE_PART}*)",
    re.IGNORECASE,
)
"""``Lov om ekteskap § 1``, ``§ 1 i den nye loven om ekteskap``: what only its title names is not
looked up. ``§ 1 (forskrift om gebyr)`` can be the heading."""

_LOOSELY_BESIDE = re.compile(
    rf"^(?!.*{ACT}{NO_WORD}{SECTION}).*?{SECTION}{NO_WORD}[,;:./&+\u2013\u2014-]{NO_WORD}{ACT}"
    rf"|^.*[(\[]{SIGNS}\w[^()\[\]]*{ACT}{NO_WORD}[)\]]{NO_WORD}{SECTION}"
)
"""``§ 1, ACT`` and ``(tidligere ACT) § 1``: the ``§`` can be one of an act named before that."""
_RIGHT_AFTER_IT = re.compile(
    rf"(?:(?={TITLE})(?:{SAME_SENTENCE}[^;{ACT}{SECTION}])*+"
    rf"|(?:{SAME_SENTENCE}(?:[^,;:!?()\[\]\u2013\u2014{ACT}{SECTION}]|:(?=\w)))*+)"
    rf"{SECTION}{NO_WORD}{ACT}",
    re.IGNORECASE,
)
"""``Lov om arv og skifte § 1 (ACT)``: here only of what stands right before it."""


def _one_text(kind: str) -> str:
    """``vedtektene`` and ``selskapets vedtekter``. ``Vedtekter`` alone is what a ``§`` is about."""
    kind = rf"[\w-]*(?:{kind})"
    return (
        rf"(?:{kind}(?:e?ne?|et|a|ane)(?:s(?=\W*$))?"
        rf"|[^\W\d_]+s\s+{kind}(?:er|ar|e)?)(?![\w-])"
    )


_TEXT = _one_text(
    r"avtale|konvensjon|overenskomst|traktat|protokoll|direktiv|forordning|kontrakt"
    r"|vedtekt|statutt|regulativ|rundskriv|retningslinj?|forretningsorden"
)
"""``Hovedavtalen LO/NHO``, ``selskapets vedtekter``: a text with a ``§`` 1 of its own that is no
act of the corpus. ``Avtalens innhold`` can be the heading, and ``Krav til avtalen``."""
_RULE_BOOK = _one_text(r"h[åa]ndbok|manual")
"""``personalhåndboken``: another text as well, but not in an act that has a ``§`` about it."""
_SAID_TO_BE_IN = re.compile(
    rf"{SECTION}{PARTS}{BETWEEN}(?:i|in|of(?=\s+the\s)|(?:av|of)(?=\s+{THE}{OPENING}{_TEXT}))\s+"
    rf"(?!det\s+hele\s+tatt\b|the\s[^,(]*\b(?:Act|Code|Regulations?)\b[\s,(\[]*{ACT}){THE}{OPENING}"
    rf"(?P<what>(?:(?!\s[/&+]\s)[^,;:.()\[\]«»\"“”{SECTION}])+)"
    rf"(?P<that_is>\.?[\s»\"”]*[(\[](?:(?!{ANOTHER_SOURCE})[^()\[\]{ACT}])*{ACT})?",
    re.IGNORECASE,
)
_NO_PLACE = re.compile(
    r"(?:alt|dag|detalj|forbindelse|henhold|kraft|medhold|norge|norsk\s+rett|praksis|samsvar"
    r"|sin\s+helhet|sted(?:et)?|strid|tilfelle|tillegg|tråd"
    r"|avdeling\w*|avsnitt\w*|del(?:en)?|innledning\w*|kap(?:it\w*)?)\b",
    re.IGNORECASE,
)
"""``§ 1 i dag``, ``§ 1 i sin helhet``, ``§ 1 i kapittel 2``: nothing else that has a ``§``."""

_VERB = r"kan|kunne|skal|skulle|må|vil|ville|bør|er|var|blir|ble|har|hadde|får|fikk"
_LITTLE = (
    r"i|på|av|til|fra|frå|for|med|om|um|mot|ved|hos|over|under|uten|utan|enn|etter|efter|iht"
    r"|ifølge|og|eller|samt|men|at|som|unntatt|per|en|ei|et|ein|eit|dens|dets|samme|same|nevnte"
    r"|ny|nye|nytt|egen|eigen|eget|tidligere|tidlegare|nåværende|gjeldende|noen|ingen|hva|også"
    r"|ikke|ikkje|her|der"
    r"|nå|da|når|likevel|henholdsvis|bare|kun|eksempel|eks|annet|les|gjelder|gjeld|følger|følgjer"
    r"|fremgår|framgår|heter|heiter|lyder|står|sier|gir|finner|the|in|of|to|by|and|or"
    r"|deretter|dernest|dermed|dessuten|direkte|endelig|eventuelt|evt|fortsatt|først|generelt"
    r"|konkret|nettopp|presist|primært|subsidiært|således|så|tilsvarende|uttrykkelig|videre"
)
_ONE_OF_THEM = rf"(?:den|det|de|dei|denne|dette|disse|{_LITTLE}|{_VERB})(?![\w-])"
_LITTLE_WORD = re.compile(
    rf"(?<![\w-])(?:(?:den|det|de|dei|denne|dette|disse)\s+[^\W\d_]+e(?=\W*$)|{_ONE_OF_THEM}\.?)",
    re.IGNORECASE,
)
"""What stands before the ``§`` 93,955 times in the acts of December 2026 without being a noun,
and more adverbs: ``ACT, og eventuelt § 1``."""
_A_VERB = re.compile(rf"(?<![\w-])(?:{_VERB})(?![\w-])", re.IGNORECASE)
_LEADING = re.compile(
    rf"^(?:\W*(?<![\w-])(?:{_ONE_OF_THEM}"
    r"|(?:brudd|henhold|hjemmel|medhold|samsvar|strid|tråd)(?![\w-])))+\W*",
    re.IGNORECASE,
)


def _nothing_but(kind: str) -> re.Pattern[str]:
    """``lovens``, ``hovedregelen``, ``Hjemmel``: words that name nothing in an act of ``kind``."""
    return re.compile(
        r"(?:[^\W\d_]*(?:paragraf|hjemmel|heimel|henvisning)[^\W\d_]*"
        r"|(?:behandlings|hjemmels|heimels|lov|retts)?grunnlag(?:et)?s?"
        rf"|[^\W\d_]*(?:bestemmelsen|føresegna|regelen)s?|{kind}|\W|\d)++",
        re.IGNORECASE,
    )


_OF_ANY_LAW = _nothing_but(r"lov(?:en|a)?s?|act")
_OF_ANY_REGULATION = _nothing_but(r"(?:forskrift(?:en|a)?|reglement(?:et)?)s?|regulations?")

_WHERE_IN_IT = (
    r"(?:kap(?:it\w*)?|del|avdeling|avsnitt|artikkel|vedlegg|bokstav\w*|litra|nr)\b\.?\s*"
    rf"(?:\d+[^\W\d]?|[ivxl]{{2,}}|[a-zæøå])\b\.?|(?:{_ORDINAL}|\d+\.)\s*{PART}"
)
_AT_THE_SECTION = re.compile(
    rf"(?:(?:^|[\s,:(\[/\u2013\u2014]++)(?:{_WHERE_IN_IT}"
    r"|særlig|særleg|spesielt|herunder|nemlig|nærmere\s+bestemt|sin|m\.?\s?[mv]\.))*"
    r"[\s,:(\[/\u2013\u2014]*$",
    re.IGNORECASE,
)
"""``TEK17 kapittel 1, særlig § 1``: what stands between a name and its ``§``."""

_MARKUP = re.compile(r"\[([^\[\]]*)\]\([^()]*\)|</?[^\W\d_][^<>]*>")
"""``[name](target)``, which leaves the name, and ``<i>``."""
_CLOSED_BRACKETS = re.compile(rf"[(\[][^()\[\]{ACT}]*[)\]]")
"""Not ``The Inheritance Act (Norwegian: ACT) § 1``, where they hold another name for it."""
_BRACKETS_WITH_THE_ACT = re.compile(
    rf"[(\[][^()\[\]]*{ANOTHER_SOURCE}[^()\[\]]*{ACT}[^()\[\]]*[)\]]", re.IGNORECASE
)
_GOES_ON_TO_ANOTHER = re.compile(
    rf"{ANOTHER_SOURCE}|^\W*(?:og|eller|samt)\b|^\s*[/&+]", re.IGNORECASE
)
"""``ACT, jf. manualen § 1``, but not ``ACT om oppsigelse § 1``."""
_JOINED = re.compile(rf"{PARTS}(?:(?![/&+])\W)*(?:i\s+{THE})?", re.IGNORECASE)
"""``§ 1 første ledd, ACT``, ``§ 1 i den nye ACT``: no words between the two."""
_ONLY_LISTED = re.compile(
    rf"[^{ACT}]*{SECTION}{PARTS}{NO_WORD}\b(og|eller|samt)\b{NO_WORD}(?:i\b{NO_WORD})?{ACT}"
    rf"(?!.*{SECTION})",
    re.IGNORECASE,
)
_PAUSE = re.compile(
    rf"[;,!?()\[\]\u2013\u2014{ACT}]|:(?!\w)|\.\s+(?=[^\s\d])|{ANOTHER_SOURCE}\.?",
    re.IGNORECASE,
)

_SAID_IN_IT = re.compile(rf"\W*i\s+{THE}{OPENING}({_TEXT}).*\si", re.IGNORECASE)
"""``I vedtektene heter det i § 1``."""
_CUT_SHORT = (
    r"(?!(?i:ekskl|evtl|ifl|inkl|innl|kl|mfl|sml|tidl|vedl)\b)(?-i:(?:[^\W\d_]+\.)*(?:[^\W\d_]*l\."
    r"|(?![bdfgkm]l\b)[a-zæøå]*[bcdfghjkmnpqrstvwxz]ll?(?![\w.-])))"
)
"""``gravfl.``, ``husll``: how the name of a law is cut short, or a word that ends a sentence."""
_NUMBERED_CAPITALS = r"(?-i:[A-ZÆØÅ]{2,6}(?:[\s-][A-ZÆØÅ]{2,6})*\s?\d{1,5}(?::\d{4})?)(?![\w-])"
"""``TEK17``, ``NS 8405``, ``NS-EN 1990:2002``."""
_CAPITALS = r"(?-i:(?![IVXL]+\b)(?!(?:AFP|HMS|IKT|MVA|NAV)\b)[A-ZÆØÅ]{2,6})(?![\w-])"
"""``FSFIN``, but not what has no ``§``."""
_ABBREVIATED = re.compile(rf"(?:^|.*[^\w.-])({_CUT_SHORT}|{_NUMBERED_CAPITALS})\W*", re.IGNORECASE)
_RIGHT_BEHIND = re.compile(
    rf"{SECTION}{PARTS}{BETWEEN}{OPENING}"
    rf"(?:({_CUT_SHORT}(?!\w|\s*\d)|{_NUMBERED_CAPITALS})|({_CAPITALS})(?=\W+{ANOTHER_SOURCE}))",
    re.IGNORECASE,
)


class CitedAct(NamedTuple):
    """An act that a citation names, and what else the corpus calls it."""

    slug: str
    doc_id: str
    title: str
    """Without the dates in it, like the text it is compared with."""

    @property
    def is_law(self) -> bool:
        return self.doc_id.startswith("nl-")

    def is_called(self, name: str, stem: str) -> bool:
        """Whether ``name`` is its document id, a part of its slug, its title, or the name that
        the title gives in brackets, which can be the law that a regulation is made under."""
        in_the_slug = f"-{stem.lower()}" in f"-{self.slug}"
        in_brackets = rf"[(\[][^()\[\]]*(?<![\w-]){re.escape(name)}[)\]]"
        return (
            in_the_slug
            or name.lower() == self.doc_id
            or self.has_title(name)
            or (self.is_a(name) and _is_in(in_brackets, self.title))
        )

    def is_a(self, noun: str) -> bool:
        """Whether ``noun`` is a word for its kind of act: ``straffelov`` for a law."""
        return self.is_law == _is_in(r"lov(?:en|a)?$", noun)

    def is_cut_to(self, short: str) -> bool:
        """Whether ``short`` is ``arvel.`` for ``arveloven``, or its abbreviation in the corpus."""
        stem = short.lower().rstrip(".")
        return any(part in f"-{self.slug}-" for part in (f"-{stem}ov", f"-{stem}-"))

    def can_be_cut_to(self, short: str) -> bool:
        """Whether its name has the letters of ``short`` in their order: ``popplyl. § 1 (ACT)``."""
        letters, name = re.findall(r"[^\W\d_]", short.lower()), iter(self.slug)
        return letters[:1] == [self.slug[0]] and all(letter in name for letter in letters)

    def is_meant_by(self, words: str) -> bool:
        """Whether ``words`` say no more than ``loven``, or ``forskriften`` of a regulation."""
        return (_OF_ANY_LAW if self.is_law else _OF_ANY_REGULATION).fullmatch(words) is not None

    def has_title(self, title: str) -> bool:
        """Whether its title is ``title`` or begins so: ``Lov om arbeidsmiljø``."""
        return f"{_title_words(self.title)} ".startswith(f"{_title_words(title)} ")

    def has_in_its_title(self, name: str) -> bool:
        """Whether its title mentions the act ``name``: ``Overgangsregler til matloven``."""
        return f" {_words(name)} " in f" {_words(self.title)} "


def before_an_abbreviation(marked: str, name: str) -> str:
    """What can have the ``§`` behind the abbreviation ``name`` as well: the act or the document
    right before it, ``arveloven mfl. § 1``. The short titles of the corpus write "med flere"
    that way too: ``Deleg. etter aksjeloven mfl.``"""
    if name in _ALSO_A_WORD and not _AS_A_SOURCE.search(marked):
        return marked.partition(SECTION)[0]
    found = _RUN_TOGETHER.search(marked)
    has_a_section = rf"{_ACT_WORD.pattern}|{_TEXT}|{_RULE_BOOK}"
    return found[1] if found and re.fullmatch(has_a_section, found[1], re.IGNORECASE) else ""


def where_else(marked: str, act: CitedAct) -> str:
    """The part of ``marked`` in which anything can have the ``§``, with ``act`` beside it."""
    loosely = "".join(_LOOSELY_BESIDE.findall(marked))
    found = None if loosely else _RIGHT_AFTER_IT.search(marked)
    if found is None:
        return loosely
    noun = _before_the_section(found[0]).noun
    # "popplyl. § 1 (personopplysningsloven)" gives its short name and its long one.
    return found[0] if noun and not act.can_be_cut_to(noun) else ""


def another_name(
    rest: str, marked: str, act: CitedAct, headings: Callable[[], list[str] | None]
) -> str | None:
    """What the ``§`` can be one of instead of ``act``, if there is anything.

    ``rest`` is the part of ``marked`` in which anything can have the ``§``. ``headings`` is
    asked for the one that the ``§`` has in ``act`` and the one of its chapter.
    """
    if SECTION not in marked:
        return None
    for name, stem in _names_of_no_act(rest, marked):
        if not act.is_called(name, stem):
            return name.strip(_AROUND + ".")
    if place := _said_to_be_in(rest, act):
        return place
    for name in _names_or_subjects(rest, act):
        if not (act.is_cut_to(name) or _is_a_subject(name, act, headings())):
            return name.strip(_AROUND + ".")
    return None


def listed_with(marked: str) -> str | None:
    """``og`` in ``§ 1 og ACT``, when the act stands beside the ``§`` nowhere else."""
    found = _ONLY_LISTED.match(marked)
    return found[1] if found else None


def _is_a_subject(name: str, act: CitedAct, headings: list[str] | None) -> bool:
    """Whether ``act`` or its ``§`` is about ``name``. If it has no such ``§``, nothing will be
    confirmed, and the lookup says why."""
    if headings is None:
        return True
    texts = [act.title, *headings]
    texts += [_CLOSED_BRACKETS.sub(" ", text) for text in texts]
    return any(f" {_uninflected(name)} " in f" {_uninflected(text)} " for text in texts)


def _names_of_no_act(rest: str, marked: str) -> Iterator[tuple[str, str]]:
    """What may name an act without being the name of one, and the part that a slug would have."""
    beside = chain.from_iterable(WORD_BESIDE.findall(marked))
    for word in [*NAME.findall(rest), *beside]:
        if act := _ACT_WORD.fullmatch(word):
            yield word, act["name"]
    rest = _WHAT_IT_IS_ABOUT.sub(" ", rest)
    for pattern in (_LIKE_A_SLUG, _TITLE_BESIDE, _RIGHT_BEHIND):
        for found in pattern.finditer(rest):
            if name := max(filter(None, found.groups()), key=len, default=None):  # not a part
                yield name, name
    if name := _another_text(_before_the_section(rest)):
        yield name, name


def _names_or_subjects(rest: str, act: CitedAct) -> Iterator[str]:
    """What stands right before the ``§``: ``manualen § 1``, ``Oppsigelse § 1``. An abbreviation
    is one before a pause too: ``aksjel., § 1``."""
    before = _before_the_section(_WHAT_IT_IS_ABOUT.sub(" ", rest))
    noun = before.noun
    abbreviated = _ABBREVIATED.fullmatch(noun)
    if abbreviated or re.fullmatch(_CAPITALS, before.name):
        yield abbreviated[1] if abbreviated else before.name
    is_said_of_it = not noun or noun.endswith(".") or before.behind_a_verb
    if is_said_of_it or _ACT_WORD.fullmatch(noun) or act.is_meant_by(noun):
        return
    is_another = re.fullmatch(_RULE_BOOK, noun, re.IGNORECASE) or _is_parted(rest)
    if before.at_it and is_another:
        yield noun


def _said_to_be_in(rest: str, act: CitedAct) -> str | None:
    """``avtalen`` in ``§ 1 første ledd i den nye avtalen``."""
    found = _SAID_TO_BE_IN.search(rest)
    if found is None or _NO_PLACE.match(found["what"]) or act.has_title(found["what"]):
        return None
    name: str = _LITTLE_WORD.split(found["what"])[0].strip(EDGES)
    is_the_act = ACT in name or act.is_meant_by(name) or act.is_cut_to(name)
    if not name or is_the_act or _ACT_WORD.fullmatch(name):  # the last was looked at before
        return None
    # "§ 1 i vedtaket (ACT)" has two names for one act, "§ 1 i avtalen (ACT)" has not.
    form = f"{_TEXT}|{_RULE_BOOK}|{_CUT_SHORT}|{_NUMBERED_CAPITALS}|{_CAPITALS}"
    is_another = re.fullmatch(form, name, re.IGNORECASE) and not act.can_be_cut_to(name)
    return name if is_another or not found["that_is"] else None


class _Before(NamedTuple):
    """The words before the ``§``, since the last pause."""

    words: str
    noun: str
    """The last of them, when no little word stands between it and the ``§``."""
    behind_a_verb: bool
    at_it: bool
    """Without a pause between them and the ``§``."""

    @property
    def name(self) -> str:
        """Without what leads to it: ``Hovedavtalen LO/NHO`` in ``Det følger av Hovedavtalen …``."""
        return _LEADING.sub("", _A_VERB.split(self.words)[-1], count=1).strip(_AROUND)


def _before_the_section(rest: str) -> _Before:
    before = _BRACKETS_WITH_THE_ACT.sub(" ", rest).partition(SECTION)[0]
    before = _MARKUP.sub(r"\1", before)
    while (shorter := _CLOSED_BRACKETS.sub(" ", before)) != before:
        before = shorter
    named = _AT_THE_SECTION.sub("", before, count=1)
    words = _PAUSE.split(named)[-1].strip()
    little = [None, *_LITTLE_WORD.finditer(words)][-1]
    noun = words[little.end() :] if little else words
    behind_a_verb = little is not None and _A_VERB.fullmatch(little[0]) is not None
    at_it = re.search(r"[,:(\[/\u2013\u2014]", before[len(named) :]) is None
    return _Before(words, noun.strip(_AROUND), behind_a_verb, at_it)


def _another_text(before: _Before) -> str | None:
    """``Hovedavtalen`` in ``Det følger av Hovedavtalen § 1, ACT``."""
    if not before.noun:
        said = _SAID_IN_IT.fullmatch(before.words)
        return said[1] if said else None
    *sentence, last = _A_VERB.split(before.words)
    # "kan avtalen settes til side": the verb is about it.
    is_subject = sentence and before.name == last.strip(_AROUND)
    text = _TEXT if is_subject else f"{_TEXT}.*"
    return before.name if re.fullmatch(text, before.name, re.IGNORECASE) else None


def _is_parted(rest: str) -> bool:
    """Whether what stands right before the ``§`` and the act are two sources."""
    before, _section, behind = _BRACKETS_WITH_THE_ACT.sub(" ", rest).partition(SECTION)
    if ACT in before and not _GOES_ON_TO_ANOTHER.search(before.rpartition(ACT)[2]):
        return False
    return ACT not in behind or _JOINED.fullmatch(behind.partition(ACT)[0]) is None


def _is_in(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None


def _title_words(title: str) -> str:
    """The words of a title. ``Loven om arv m.m.`` has the same as ``Lov om arv``."""
    return re.sub(r"^(lov|forskr|reglement|instruks)\w*|(?: m(?:[mv]| v)?)+$", r"\1", _words(title))


def _uninflected(text: str) -> str:
    """The words of ``text`` without the endings that ``avtale`` has in ``avtaler``."""
    return re.sub(r"(?<=\w{3})(?:ene|ane|en|et|er|ar|e|a)?s?\b", "", _words(text))


def _words(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", text.lower()))
