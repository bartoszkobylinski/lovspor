"""A title that stands beside the name of the act: its own, or the one of another act about it.

``Lov om arv (arveloven)`` names one act twice. ``Forskrift til arveloven`` and ``Lov om endringer
i arveloven`` begin the title of another one, which has a ``§`` 1 too.
"""

import re
from collections.abc import Callable
from itertools import takewhile

from lovspor.marked_text import (
    ACT,
    AND_MORE,
    GONE,
    MORE_AT_THE_END,
    NO_WORD,
    SECTION,
    TITLE,
    title_words,
)
from lovspor.slug_index import SlugIndex, abbreviation_in
from lovspor.whose_section import CitedAct, as_said, is_at_the_section

_SIGNS = rf"[^\w()\[\]{ACT}{SECTION}]*"
_CHANGE = r"lov\s+om\s+(?:[^\W\d_]+\s+){0,3}(?:endring|ikraft|opphev|unntak)[^\W\d_]*"
"""A law about another law, which its title names: ``lov om visse endringer i arveloven``."""
_LEAST_OF_A_TITLE = 3
"""Words that tell it: ``Lov om arv``."""
_A_TITLE_ENDS = re.compile(r"\W*(?:[()\[\]]|$)")
"""Not at ``Lov om arv og avgift``, nor at ``Lov om arv, gaver og avgift``."""
_PLAIN = rf"[^;()\[\]{ACT}{SECTION}]"
_IN_BRACKETS = rf"[(\[](?:{_PLAIN}|[(\[]{_PLAIN}*[)\]])*[)\]]"
_DATED_TITLE = rf"{ACT}{GONE}(?>{TITLE}(?:{_PLAIN}|{_IN_BRACKETS})*)"
_ONE_NAME = re.compile(
    rf"(?:{_DATED_TITLE}|(?<!{GONE}){GONE}{_SIGNS}|{ACT}{NO_WORD})[(\[]{_SIGNS}"
    rf"(?:(?:{_DATED_TITLE}|{ACT}|(?:heretter|også|kalt|slug)\b){_SIGNS})+[)\]]",
    re.IGNORECASE,
)
"""``lov 14. juni 2019 nr. 21 om arv (arveloven)``, ``Lov om arv (arveloven)``, ``arveloven
(heretter arvel.)``. What the title says counts for nothing if the date is the one of the act."""
_ITS_ABBREVIATION = (
    rf"(?<=[(\[ ]){{0}}\.?(?=[)\]])|(?<={ACT} [\u2013\u2014-] ){{0}}(?![\w-])"
    rf"|(?<=\bi ){{0}}(?= [(\[]{ACT}[)\]])"
)
"""``arbeidsmiljøloven (aml)``, ``Arbeidsmiljøloven \u2013 aml``, ``§ 1 i aml (arbeidsmiljøloven)``:
it needs no dot there."""
_BEFORE_THE_SECTION = rf"(?<![\w.-]){{0}}\.?(?=\s*{SECTION}[^{SECTION}]*{ACT})"
"""``aml § 1 (arbeidsmiljøloven)``: it names nothing else, but alone it does not tell the act."""
_POWER_TO_REGULATE = re.compile(
    r"\b(?:gis?|gje|fastset(?:tes?|je)|vedtas?"
    r"|(?:kongen|[^\W\d_]+(?:mentet|oratet))\s+(?:gir|gjev|fastset(?:ter)?))"
    r"\s+(?:[^\W\d_]+e\s+)?[^\W\d_]*(?-i:forskrift)(?:er)?\b",
    re.IGNORECASE,
)
"""``Kongen kan gi nærmere forskrifter om gebyr etter ACT § 1``: the ``§`` that gives the power.
Not ``I tillegg gir forskrift til ACT § 1``, where the regulation gives something, nor one that
``er fastsatt``."""

_ABOUT_THE_ACT = (
    rf"lov(?:en)?\s+om\b"
    rf"(?=(?:[^;:,.()\[\]{ACT}{SECTION}]|,\s+og\b|{AND_MORE}\.)*\b(?:i|av|fra|til)\s+{ACT})"
)
_GOES_WITH_THE_ACT = (
    rf"[^\W\d_]+lov(?:en|a)?(?:\s+\d[^;,(){ACT}{SECTION}]{{0,40}}?)?\s+til(?=\s+{ACT})"
)
"""``Endringslov til ACT``, ``innføringsloven til ACT``."""
_LAWS_IN_A_ROW = (
    rf"(?=[^;{ACT}{SECTION}]*(?:(?:lov|forskrift)(?:en|a)[\w-]*|[^\W\d_]l\.)"
    rf",?\s+(?:og|(?:og/)?eller|samt)\s+{ACT})"
)
_TITLE_WITH_THE_ACT = re.compile(
    rf"""(?<!\w)(?P<title>
            (?:(?P<change>{_CHANGE}|{_ABOUT_THE_ACT}|{_GOES_WITH_THE_ACT})
              |overgangs(?:regl|bestemmels|føresegn)[^\W\d_]*\s+(?:om|til|for|etter)\b
              |(?:[^\W\d_]*forskrift(?:ene(?=\s+til\b)|en|er|a)?|forskr\.?)
               (?:\s+(?:(?:av|nr\.?)\s+)?\d[^;,(){ACT}{SECTION}]{{0,40}}?  # its own date, number
                 |\s+\([^(){ACT}{SECTION}]{{0,40}}\))?
               \s+(?:om|til|for|som\s+utfyller)\b)
            (?P<laws>{_LAWS_IN_A_ROW})?
            (?:(?!\b(?:jfr?|se|hjemmel|heimel|hjemlet|gitt|fastsatt|men)\b
                 |,\s+som\b
                 |[.!?]\s+(?-i:[A-ZÆØÅ])|[^\W\d_]{{4}}[.!?]\s+{ACT})
               [^;{ACT}{SECTION}])*
         )(?(change)|(?(laws)|(?<!\bog\ )(?<!\beller\ )(?<!\bsamt\ ))){ACT}(?:\s*\({ACT}\))*""",
    re.IGNORECASE | re.VERBOSE,
)
"""``Forskrift til ACT``, ``Forskrift som utfyller ACT``: the regulation has a ``§`` 1 too,
and the title does not say what the act is called. So has ``Lov om ikraftsetting av ACT``. Not
``forskrift etter ACT § 1`` or ``gitt med hjemmel i ACT § 1``, where the ``§`` is the one of the
law it is made under. ``Forskrift om gebyr og ACT § 1`` cites two things, unless a law stands
before the ``og`` as well."""
_TITLE_AND_ITS_SECTION = re.compile(
    rf"{_TITLE_WITH_THE_ACT.pattern}(?:{NO_WORD}{SECTION})?", _TITLE_WITH_THE_ACT.flags
)
_VERB = r"(?:kan|skal|må|vil|bør|er|var|blir|ble|har|hadde|får|fikk|gir|gjelder|følger)"
_GOES_ON_TO_IT = re.compile(rf"^(?!.*\b{_VERB}\s).*\w\s+$", re.IGNORECASE)
"""``Forskrift om endring i``, but not ``Forskrift om design (``, which is the title of the
regulation, nor ``Forskrift om design må leses i lys av``, which is none."""


def with_its_title_marked(marked: str, act: CitedAct, state: SlugIndex) -> str:
    """``marked`` without the title of ``act``, and with one sign for it where two of its names
    stand together.

    Not so ``forskrift om gebyr (arveloven)``, which gives the law that the regulation is made
    under, nor any other title that is not the one of the act. ``state`` knows whether the title,
    if it is cut short, is the one of another act.
    """
    if short := abbreviation_in(act.slug):
        its_own, before = (
            pattern.format(re.escape(short)) for pattern in (_ITS_ABBREVIATION, _BEFORE_THE_SECTION)
        )
        marked = re.sub(its_own, ACT, marked, flags=re.IGNORECASE)
        marked = re.sub(before, lambda word: GONE * len(word[0]), marked, flags=re.IGNORECASE)
    runs = re.split(rf"([{ACT}{SECTION}])", marked)
    if title := title_words(act.title):
        runs[::2] = [
            _without(run, title, lambda words: state.another_is_called(words, act.slug))
            for run in runs[::2]
        ]
    return _ONE_NAME.sub(ACT, "".join(runs))


def _without(run: str, title: list[str], is_anothers: Callable[[list[str]], bool]) -> str:
    """``run`` without the first words of ``title`` and as many of the next as follow, if that is
    where a title ends and not the whole one of another act."""
    words = [*re.finditer(r"[^\W_]+", run)]
    for at, first in enumerate(words):
        if not first[0].lower().startswith(title[0]):
            continue
        said = title_words(" ".join(word[0] for word in words[at : at + len(title)]))
        same = len([*takewhile(lambda pair: pair[0] == pair[1], zip(title, said, strict=False))])
        if same >= _LEAST_OF_A_TITLE and not is_anothers(title[:same]):
            start, end = first.start(), words[at + same - 1].end()
            is_open = run.count("(", start, end) > run.count(")", start, end)
            rest = run[end:].removeprefix(")" if is_open else "")
            rest = re.sub(rf"^{MORE_AT_THE_END}", "", rest, flags=re.IGNORECASE)
            if _A_TITLE_ENDS.match(rest):
                run = run[:start] + GONE * (len(run) - len(rest) - start) + rest
    return run


def another_title_before(marked: str, act: CitedAct) -> str | None:
    """The beginning of a title before the name of ``act`` that can be the one of another act."""
    marked = _POWER_TO_REGULATE.sub(" ", marked)
    title = _TITLE_WITH_THE_ACT.search(marked)
    if title is None or not (act.is_law or _GOES_ON_TO_IT.search(title["title"])):
        return None
    # "skatteloven § 5-12, jf. forskrift til skatteloven" names the law beside the § as well.
    rest = _TITLE_AND_ITS_SECTION.sub(" ", marked)
    if has_the_section(rest) and (SECTION in rest or SECTION not in marked):
        return None
    return as_said(title["title"])


def has_the_section(rest: str) -> bool:
    """Whether the act stands at the ``§``, or alone, in what is ``rest`` of a citation."""
    return is_at_the_section(rest) or (SECTION not in rest and ACT in rest)
