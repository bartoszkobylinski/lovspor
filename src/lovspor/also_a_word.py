"""Abbreviations of acts that ordinary Norwegian has for something else.

``inkl.`` is inkassoloven and "including", ``mfl.`` markedsføringsloven and "and others", and
``fjell.`` is fjellova, or the mountains at the end of a sentence. Where only the ordinary
reading makes sense, the word is marked and names no act. Where the act does as well, it has the
``§`` if the citation names nothing else (:func:`lovspor.whose_section.why_another`).
"""

import re

from lovspor.act_date import DATED
from lovspor.marked_text import PART, WORD

ALSO_A_WORD = frozenset(
    {"asal.", "dal.", "fjell.", "hol.", "hul.", "inkl.", "mfl.", "sel.", "sjøl."}
)
"""A count decides what is here. Of the 212 abbreviations that acts of December 2026 have for
their own, these stand in the running text of the corpus in another sense: with their dot away
from a ``§`` or, the second number, without it as a word in lower case. ``inkl`` 73 and 2,
``mfl`` 16 and 0, ``sel`` 5 and 78, ``hol`` 5 and 1, ``fjell`` 2 and 27, ``asal`` 0 and 7,
``hul`` 0 and 3, ``dal`` 0 and 2, ``sjøl`` 0 and 1. In formulas and addresses stand ``depl``,
``hgl`` and ``bal``."""

_AND_OTHERS = re.compile(
    rf"(?P<before>(?:\d[a-z]?|\b[a-hj-zæøå]|\b{PART}"
    r"|\b(?:bokstav\w*|litra)\s+(?:[a-zæøå]\)?(?:,|\s+(?:og|eller|til))\s+)*i)"
    r"\)?,? )(?P<word>mfl)(?=\.(?!\s*§))|\bm\. ?fl(?=\.)",
    re.IGNORECASE,
)
"""``§ 1 mfl.``, ``§ 1 bokstav i mfl.``, but not ``§ 1 i mfl.``. No act is called ``m.fl.``."""
_INCLUDING = re.compile(rf"\binkl(?=\.\s+(?:[^\W\d_]|\d+\.?\s?{PART}))", re.IGNORECASE)
"""``§ 1 inkl. annet ledd``: it joins the words that follow."""


def with_words_marked(text: str) -> str:
    """``text`` with :data:`WORD` before and behind every such word that can name no act."""
    text = _AND_OTHERS.sub(_marked, text)
    return _INCLUDING.sub(
        # "inkl. av 13. mai 1988" is the act of that date.
        lambda word: word[0] if DATED.match(text, word.end() + 2) else _marked(word),
        text,
    )


def _marked(word: re.Match[str]) -> str:
    before = word.groupdict().get("before") or ""
    return f"{before}{WORD}{word[0][len(before) :]}{WORD}"
