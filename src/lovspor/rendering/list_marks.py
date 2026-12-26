"""The mark the source gives each item of a list: ``a.``, ``ii.``, ``(1)``, ``2.1.``.

The law is cited by these marks (``bokstav c``), and Markdown can only count ``1.``, ``2.``,
``3.``. So a list the law marks in any other way is written as a bullet list whose items
begin with their mark: ``- c. arbeidsmengde``.
"""

import re
from collections.abc import Sequence

from lxml import etree

from lovspor.rendering.escape import escape_inline_text, escape_line_leading

_BULLETS = frozenset({"", "-", "\N{EN DASH}", "\N{BULLET}"})
"""Marks that say no more than the ``-`` of Markdown."""

_BLOCK_START = re.compile(r"[#>|]|(?:-|\d+\.)(?!\S)")
"""A block that has to begin its line. In front of words the renderer escapes these signs."""


def item_marks(items: Sequence[etree._Element], *, ordered: bool) -> list[tuple[str, str]]:
    """For each item the marker of Markdown, and the mark of the law to write behind it.

    The mark is empty where the marker says the same. An ``<ol>`` without marks counts
    from 1, as in a browser.
    """
    counted = [f"{number}." for number in range(1, len(items) + 1)]
    marks = [
        li.get("data-name", number if ordered else "").strip()
        for li, number in zip(items, counted, strict=True)
    ]
    if marks == counted:
        return [(number, "") for number in counted]
    return [("-", "" if mark in _BULLETS else mark) for mark in marks]


def behind_mark(mark: str, body: str) -> str:
    """The text of an item behind the mark of the law."""
    if not mark:
        return body
    gap = "\n\n" if _BLOCK_START.match(body) else " "
    return escape_line_leading(f"{escape_inline_text(mark)}{gap}{body}".rstrip())
