"""An address of lovspor.no in a citation: it names an act, and can name a ``§`` of it.

``[§ 14-9](https://lovspor.no/lov/arbeidsmiljøloven-aml/)`` cites arbeidsmiljøloven, though its
words do not say so. Where they name an act or another text themselves, they are read like any
others, and the act of the address has to be the same one. The forms of the addresses are those
of ``docs/url-contract.md``. What another address says about an act is not read.
"""

import re
from urllib.parse import unquote

from lovspor.marked_text import NAME, TITLE
from lovspor.whose_section import names_an_act_alone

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

_SECTION_FIRST = re.compile(r"[^\w§]*(?:§|paragraf(?:en)?\b)", re.IGNORECASE)
_OF_WHAT = re.compile(r"\s+(?:i|av|til|in|of)\s", re.IGNORECASE)
"""``[§ 1](address) i avtalen``: the words behind a link say whose ``§`` it is."""
_TITLE = re.compile(TITLE, re.IGNORECASE)
_ABBREVIATION = re.compile(r"[^\W\d_]{2,}\.")


def with_addresses_read(citation: str) -> str:
    """``citation`` with the slug and the ``§`` in place of each address, behind the name of its
    link: ``§ 14-9 i arbeidsmiljøloven-aml``.

    A name that names an act is one name together with the slug, ``«Håndbok til arveloven
    arveloven» § 1``. And where the words can say of the ``§`` that it is one of another text, the
    slug stands on its other side as well: ``arveloven | § 1 i avtalen``.
    """

    def read(address: re.Match[str]) -> str:
        name, act = address["name"] or "", unquote(address["slug"])
        numbers = filter(None, (address["section"], address["anchor"]))
        section = "".join(f" § {unquote(number)}" for number in numbers)
        is_a_section = _SECTION_FIRST.match(name) is not None
        if _names_an_act(name):
            return f"{f'{act} | ' if is_a_section else ''}«{name} {act}»{section} "
        if is_a_section and _OF_WHAT.match(citation, address.end()):
            return f"{act}{section} | {name}"
        return f"{name} {'i' if is_a_section else ''} {act}{section} "

    return _ADDRESS.sub(read, citation)


def has_an_address(citation: str) -> bool:
    """Whether ``citation`` names an act by an address of lovspor.no."""
    return _ADDRESS.search(citation) is not None


def _names_an_act(name: str) -> bool:
    """``den gamle straffeloven``, ``aml.``, ``Lov om arv``, but not ``loven`` or ``Inheritance
    Act``, which leave it to the address."""
    words = NAME.findall(name)
    return _TITLE.search(name) is not None or any(
        names_an_act_alone(word) or _ABBREVIATION.fullmatch(word) for word in words
    )
