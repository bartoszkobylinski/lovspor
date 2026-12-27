"""An address of lovspor.no in a citation: it names an act, and can name a ``§`` of it.

``[§ 14-9](https://lovspor.no/lov/arbeidsmiljøloven-aml/)`` cites arbeidsmiljøloven, though its
words do not say so. The forms of the addresses are those of ``docs/url-contract.md``. What
another address says about an act is not read.
"""

import re
from urllib.parse import unquote

_PART = r"(?:[a-z0-9æøåäöü-]|%[0-9a-f]{2})++"
_ADDRESS = re.compile(
    r"(?:\[(?P<name>[^\[\]]*)\]\(\s*)?(?P<alone><)?(?:https?://)?(?:www\.)?lovspor\.no"
    rf"/(?:lov|forskrift)/(?P<slug>{_PART})(?:/paragraf/(?P<section>{_PART}))?/?"
    r"(?(name)[^()]*\)|(?(alone)>))",
    re.IGNORECASE,
)


def with_addresses_read(citation: str) -> str:
    """``citation`` with the slug and the ``§`` in place of each address, behind the name of its
    link: ``§ 14-9 i arbeidsmiljøloven-aml``."""

    def read(address: re.Match[str]) -> str:
        name = address["name"] or ""
        joint = "i" if name.startswith("§") else ""
        section = f" § {address['section']}" if address["section"] else ""
        return f"{name} {joint} {unquote(address['slug'] + section)} "

    return _ADDRESS.sub(read, citation)
