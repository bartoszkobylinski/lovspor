"""Markdown link rendering for Lovdata ``<a href>`` anchors."""

import re


def escape_href(href: str) -> str:
    """Percent-encode the characters that break a Markdown link
    destination: parentheses (which close the ``(...)``) and spaces (which
    would start a link title). Everything else is left verbatim so an
    already-encoded URL is not double-encoded.
    """
    return href.replace("(", "%28").replace(")", "%29").replace(" ", "%20")


_LETTER_ENUMERATOR_END = re.compile(r"(?:^|\s)[a-zæøå]\)$")


def _strays_closing_paren(text: str) -> bool:
    """Whether ``text`` ends with a ``)`` that closes nothing opened in it.

    ``bokstav b)`` also ends unbalanced, and there the paren is the
    enumerator's own: a link reading ``artikkel 9 nr. 1 bokstav b)`` is
    common in EU-implementing regulations and must keep it.
    """
    return (
        text.endswith(")")
        and text.count("(") < text.count(")")
        and not _LETTER_ENUMERATOR_END.search(text)
    )


def markdown_link(text: str, href: str, *, after_paren: bool = False) -> str:
    """Render ``[text](href)``.

    ``after_paren``: the text before the anchor ends in ``(``. Lovdata then
    sometimes closes that paren inside the anchor — ``(<a>§ 8-7)</a>`` in
    folketrygdloven § 8-18, 19 anchors in 16 documents (#1282) — and the
    link text stops being the reference. The stray ``)`` goes after the link.
    """
    trailer = ""
    if after_paren and _strays_closing_paren(text):
        text, trailer = text[:-1].rstrip(), ")"
    return f"[{text}]({escape_href(href)}){trailer}"
