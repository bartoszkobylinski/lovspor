"""An address of lovspor.no in a citation: it names an act, and can name a ``§`` of it.

``[§ 14-9](https://lovspor.no/lov/arbeidsmiljøloven-aml/)`` cites arbeidsmiljøloven, though its
words do not say so, and so does the same link in HTML. Where the words name an act or another
text themselves, they are read like any others, and the act of the address has to be the same one.
The forms of the addresses are those of ``docs/url-contract.md``. What another address says about
an act is not read.
"""

import re
from collections.abc import Collection, Sequence
from urllib.parse import unquote

from lovspor.also_a_word import ALSO_A_WORD
from lovspor.marked_text import NAME, TITLE
from lovspor.rendering.slug import derive_slug
from lovspor.slug_index import slugs_named
from lovspor.whose_section import PARTS, names_an_act_alone

AGAIN = "\x04"
"""Between two readings of one ``§``, each of which has to be confirmed."""

_PART = r"(?:[a-z0-9æøåäöü-]|%[0-9a-f]{2})++"
_ADDRESS = re.compile(
    r"(?:\[(?P<name>(?:[^\[\]]++|\[[^\[\]]*+\])*+)\]\(\s*)?(?P<alone><)?"
    r"(?(name)|(?<![\w./=%-])(?<!\]\())(?:https?://)?(?:www\.)?lovspor\.no"
    rf"/(?:lov|forskrift)/(?P<slug>{_PART})(?:/paragraf/(?P<section>{_PART}))?/?"
    rf"(?:\?utm_[\w.%&=-]*)?(?:\#paragraf-(?P<anchor>{_PART}))?"
    r"(?(alone)>)(?(name)\s*(?:\"[^\"]*\"\s*)?\))",
    re.IGNORECASE,
)
"""Not one in another address, ``example.org/?u=https://lovspor.no/…``. The one of a link is read
whole or not at all: the site has no ``/kapittel/2/``. Its name can hold brackets, as titles do:
``[Lov om arv [arveloven]](address)``."""
_HTML_LINK = re.compile(
    r"<a(?=\s)[^<>]*\shref\s*=\s*[\"']?(?P<address>[^\s\"'<>]*lovspor\.no/[^\s\"'<>]*)[^<>]*>"
    r"(?P<name>(?:[^<>]|<(?!/?a\b)[^<>]*>)*+)</a\s*>",
    re.IGNORECASE,
)

_THE_SITE = re.compile(r"(?:www\.)?lovspor\.no", re.IGNORECASE)
_SIGNS = r"[^\w§.:;!?<]|<[^<>]*+>?+"
_SECTION_FIRST = re.compile(rf"(?:{_SIGNS})*+(?:§|paragraf(?:en)?\b)", re.IGNORECASE)
_OF_BEHIND = re.compile(rf"{PARTS}(?:{_SIGNS})*+(?:i|av|til|in|of)\s", re.IGNORECASE)
"""``første ledd i``: whatever follows says of what the ``§`` is one."""
_TITLE = re.compile(TITLE, re.IGNORECASE)
_OF_A_LAW = re.compile(r"[^\W\d_]+l\.", re.IGNORECASE)
"""``sktl.``, whether the corpus has the law or not."""

_States = Sequence[Collection[str]]
"""The slugs of one or more corpus states."""


def with_addresses_read(citation: str, states: _States) -> str:
    """``citation`` with the slug and the ``§`` in place of each address, behind the name of its
    link: ``Pliktdel arveloven § 50``.

    A name that names an act is one name together with the slug, ``«Håndbok til arveloven
    arveloven» § 1``. A link that is a ``§`` is read twice, with what stands before it, ``avtalen
    § 1 i arveloven``, and with what stands behind it, ``arveloven § 1 (skifteloven)``.
    """

    def read(address: re.Match[str]) -> str:
        name, act = (address["name"] or "").strip(), unquote(address["slug"])
        name = "" if _THE_SITE.fullmatch(name) else _ADDRESS.sub(read, name).strip()
        numbers = filter(None, (address["section"], address["anchor"]))
        cited = act + "".join(f" § {unquote(number)}" for number in numbers)
        is_a_section = _SECTION_FIRST.match(name) is not None
        if _names_an_act(name, states):
            before = f"{act} | " if is_a_section else ""
            return f"{before}«{name} {act}»{cited[len(act) :]} "
        if not is_a_section:
            return f"{name} {cited} "
        parted = " |" if _OF_BEHIND.match(address.string, address.end()) else ""
        return f"{name.rstrip(' .,;:')} i {cited} {AGAIN} {cited}{parted} {name}"

    return _ADDRESS.sub(read, _in_markdown(citation.replace(AGAIN, " ")))


def has_an_address(citation: str) -> bool:
    """Whether ``citation`` names an act by an address of lovspor.no."""
    return _ADDRESS.search(_in_markdown(citation)) is not None


def _in_markdown(citation: str) -> str:
    """``<a href="address">name</a>`` as ``[name](address)``."""
    return _HTML_LINK.sub(r"[\g<name>](\g<address>)", citation)


def _names_an_act(name: str, states: _States) -> bool:
    """``den gamle straffeloven``, ``aml.``, ``Lov om arv``, ``Stortingets forretningsorden``, but
    not ``loven``, ``nr. 2`` or ``Inheritance Act``, which leave it to the address."""
    # "se loven" is no "se-loven".
    as_slug = derive_slug(re.sub(r"\Ase\s", "", name, flags=re.IGNORECASE), "", "")
    if _TITLE.search(name) or _is_known(as_slug, states):
        return True
    return any(
        names_an_act_alone(word) or _OF_A_LAW.fullmatch(word) or _is_known(word, states)
        for word in dict.fromkeys(NAME.findall(name))
    )


def _is_known(name: str, states: _States) -> bool:
    """``svalbardtraktaten``, which has not the form of a name, but not ``fat``."""
    return name.lower() not in ALSO_A_WORD and any(slugs_named(slugs, name) for slugs in states)
