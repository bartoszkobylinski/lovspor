"""The grammar of a term-substitution intro: ``I følgende bestemmelser skal «a» endres til «b»:``.

Inside an amendment block the intro opens a list whose items name the sections (#1213 F-a).
Outside a proven block (#1331) the same sentence, its noun singular too, either ends in the
colon with its list as the payload, or states the list inline after the colon; either way it
is one instruction. Nothing here applies a substitution: the reader refuses every one.
"""

import re
from collections.abc import Callable

SUBSTITUTE = re.compile(
    r"^I\s+(?:følgjande|følgende)\s+(?:lovføresegner|bestemmelser|lover|føresegner)\s+"
    r"(?:vert|skal|blir)\s+(?:ordet|ordene|orda|uttrykket|uttrykka)?\s*«(?P<old>[^»]+)»"
    r"(?:\s+og\s+«(?P<old2>[^»]+)»)?\s+(?:endra|endres|endrast)\s+til\s+(?:henholdsvis\s+)?"
    r"«(?P<new>[^»]+)»(?:\s+og\s+«(?P<new2>[^»]+)»)?:$"
)
OUTSIDE = re.compile(
    SUBSTITUTE.pattern.replace("|bestemmelser|", "|bestemmelser?|").removesuffix(":$")
    + r":(?:\s+(?P<inline>\S.*))?$"
)

_CITES_ACT = re.compile(  # any way a scope names an act: then it is a list of acts (F-b)
    r"\b(?:lov|forskrift)(?:\s+av)?\s+(?:\d|om\b)"  # lov 23. mai …, lov av …, forskrift om …
    r"|\b\w+(?:loven|lova|lovens|lovas|forskriften|forskrifta)\b"  # arbeidsmiljøloven
    r"|\b(?:loven|lova|forskriften|forskrifta)\b",
    re.I,
)

Terms = tuple[str | None, str | None]
NO_PAIR: tuple[Terms, ...] = ((None, None),)  # terms ``pairs`` cannot read: named none


def pairs(match: re.Match[str]) -> tuple[tuple[str, str], ...]:
    """``«a» og «b» … henholdsvis «c» og «d»`` is two substitutions, in order."""
    old, new, old2, new2 = match.group("old", "new", "old2", "new2")
    if old2 is None and new2 is None:
        return ((old, new),)
    if old2 is None or new2 is None:
        return ()  # one side lists a pair, the other does not: not a substitution we read
    return ((old, new), (old2, new2))


def outside(sentence: str, payload: tuple[str, ...]) -> tuple[Terms, str] | None:
    """#1331: a substitution sentence outside a block, as (terms, scope), or None for prose.

    The terms are named only when the sentence states exactly one pair; the scope is the list
    after the colon, or else the payload the sentence opened, as the member prints it. A scope
    citing an act is a list of acts (#1213 F-b), one naming no section is #1335's: read as
    before, not here.
    """
    match = OUTSIDE.match(sentence)
    if match is None:
        return None
    scope = match.group("inline") or " ".join(payload)
    if "§" not in scope or _CITES_ACT.search(scope):  # no section: #1335's, not read here
        return None
    read = pairs(match)
    return (read[0] if len(read) == 1 else NO_PAIR[0]), scope


def head(
    text: str, pieces: list[str], classify: Callable[[str], tuple[str, object]]
) -> tuple[str, int]:
    """#1331: the paragraph's first instruction, as (text, sentences it spans).

    It runs from the first sentence to the next sentence that is an instruction of its own, so
    an inline list of several sentences stays whole and a later instruction keeps its reading.
    The whole paragraph, as printed, when no later sentence instructs.
    """
    end = next(
        (i for i, piece in enumerate(pieces) if i and classify(piece)[0] != "unsupported"),
        len(pieces),
    )
    return (text if end == len(pieces) else " ".join(pieces[:end])), end
