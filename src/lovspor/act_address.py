"""An address of lovspor.no in a citation: it names an act, and can name a ``§`` of it.

``[§ 14-9](https://lovspor.no/lov/arbeidsmiljøloven-aml/)`` cites arbeidsmiljøloven, though its
words do not say so, and so does the same link in HTML. Where the words name an act or another
text themselves, they are read like any others, and the act of the address has to be the same one.
The forms of the addresses are those of ``docs/url-contract.md``. What another address says about
an act is not read.
"""

import re
from urllib.parse import unquote

from lovspor.marked_text import NAME, TITLE
from lovspor.whose_section import PARTS, names_an_act_alone

_PART = r"(?:[a-z0-9æøåäöü-]|%[0-9a-f]{2})++"
_ADDRESS = re.compile(
    r"(?:\[(?P<name>[^\[\]]*)\]\(\s*)?(?P<alone><)?"
    r"(?(name)|(?<![\w./=%-])(?<!\]\())(?:https?://)?(?:www\.)?lovspor\.no"
    rf"/(?:lov|forskrift)/(?P<slug>{_PART})(?:/paragraf/(?P<section>{_PART}))?/?"
    rf"(?:\?utm_[\w.%&=-]*)?(?:\#paragraf-(?P<anchor>{_PART}))?"
    r"(?(alone)>)(?(name)\s*(?:\"[^\"]*\"\s*)?\))",
    re.IGNORECASE,
)
"""Not one in another address, ``example.org/?u=https://lovspor.no/…``. The one of a link is read
whole or not at all: the site has no ``/kapittel/2/``."""
_HTML_LINK = re.compile(
    r"<a(?=\s)[^<>]*\shref\s*=\s*[\"']?(?P<address>[^\s\"'<>]*lovspor\.no/[^\s\"'<>]*)[^<>]*>"
    r"(?P<name>(?:[^<>]|<(?!/?a\b)[^<>]*>)*+)</a\s*>",
    re.IGNORECASE,
)

_THE_SITE = re.compile(r"(?:www\.)?lovspor\.no", re.IGNORECASE)
_SECTION_FIRST = re.compile(r"[^\w§]*(?:§|paragraf(?:en)?\b)", re.IGNORECASE)
_PARTS_BEHIND = re.compile(rf"\A{PARTS}[^\w§.:;!?]*", re.IGNORECASE)
_OF = re.compile(r"(?:i|av|til|in|of)\s", re.IGNORECASE)
_TITLE = re.compile(TITLE, re.IGNORECASE)
_ABBREVIATION = re.compile(r"[^\W\d_]{2,}\.(?!\w)")
"""Not the one of a page: ``lovdata.no``."""
_ABBREVIATED_LAW = re.compile(r"[^\W\d_]+l\.", re.IGNORECASE)


def with_addresses_read(citation: str) -> str:
    """``citation`` with the slug and the ``§`` in place of each address, behind the name of its
    link: ``§ 14-9 i arbeidsmiljøloven-aml``.

    A name that names an act is one name together with the slug, ``«Håndbok til arveloven
    arveloven» § 1``. And where the words can say of the ``§`` that it is one of another text, the
    slug stands on its other side.
    """
    citation = _in_markdown(citation)

    def read(address: re.Match[str]) -> str:
        name, act = (address["name"] or "").strip(), unquote(address["slug"])
        name = "" if _THE_SITE.fullmatch(name) else _ADDRESS.sub(read, name).strip()
        numbers = filter(None, (address["section"], address["anchor"]))
        section = "".join(f" § {unquote(number)}" for number in numbers)
        is_a_section = _SECTION_FIRST.match(name) is not None
        if _names_an_act(name):
            return f"{f'{act} | ' if is_a_section else ''}«{name} {act}»{section} "
        if is_a_section:
            return _beside(name, f"{act}{section}", citation[address.end() :])
        return f"{name} {act}{section} "

    return _ADDRESS.sub(read, citation)


def has_an_address(citation: str) -> bool:
    """Whether ``citation`` names an act by an address of lovspor.no."""
    return _ADDRESS.search(_in_markdown(citation)) is not None


def _in_markdown(citation: str) -> str:
    """``<a href="address">name</a>`` as ``[name](address)``."""
    return _HTML_LINK.sub(r"[\g<name>](\g<address>)", citation)


def _beside(section: str, act: str, words: str) -> str:
    """The ``section`` that a link has for its name, with the ``act`` on the side that the
    ``words`` behind the link leave free: ``ACT § 1 (skifteloven)``. In ``ACT | § 1 første ledd i
    avtalen`` they say of what it is one, whatever that may be."""
    behind = _PARTS_BEHIND.sub("", words)
    if _begins_with_an_act(behind):
        return f"{act} {section}"
    return f"{act} | {section}" if _OF.match(behind) else f"{section} i {act} "


def _begins_with_an_act(words: str) -> bool:
    """``skifteloven``, ``sktl.``, ``lov om skifte``, but not ``jf.`` or ``avtalen``."""
    name = NAME.match(words)
    is_one = name and (names_an_act_alone(name[0]) or _ABBREVIATED_LAW.fullmatch(name[0]))
    return bool(is_one or _TITLE.match(words))


def _names_an_act(name: str) -> bool:
    """``den gamle straffeloven``, ``aml.``, ``Lov om arv``, but not ``loven`` or ``Inheritance
    Act``, which leave it to the address."""
    said = _TITLE.search(name) or _ABBREVIATION.search(name)
    return said is not None or any(map(names_an_act_alone, NAME.findall(name)))
