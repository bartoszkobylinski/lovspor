"""Names of acts that ordinary Norwegian has for something else.

``inkl.`` is inkassoloven and "including", ``mfl.`` markedsføringsloven and "and others", and
``fjell.`` is fjellova, or the mountains at the end of a sentence. Where only the ordinary
reading makes sense, the word is marked and names no act. Where the act does as well, it has the
``§`` if the citation names nothing else (:func:`lovspor.whose_section.why_another`).
"""

import re

from lovspor.act_date import DATED
from lovspor.marked_text import PART, WORD

ALSO_A_WORD = frozenset({"fat", "fjell", "hol", "inkl", "mfl", "sel", "trafikkregler"})
"""A count decides what is here. Of the 212 abbreviations that acts of December 2026 have for
their own, five stand in the running text of the corpus with their dot in another sense, away
from a ``§``: ``inkl.`` 73 times, ``mfl.`` 16, ``sel.`` and ``hol.`` 5, ``fjell.`` 2. ``asal``,
``dal``, ``hul`` and ``sjøl`` are words too, but never stand there with a dot. Of the eleven
slugs that are one word and do not end like the name of an act, two are ordinary words of that
text: ``fat``, 63 times, and ``trafikkregler``, 6."""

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
