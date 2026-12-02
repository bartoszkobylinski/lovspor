"""A global word replacement across a list of acts, and the acts a node names (#1097).

``I følgende lover skal «friskolelova» erstattes med «privatskolelova» …: <acts>`` replaces
terms in every listed act and names no section. The engine does not apply it (new semantics,
awaiting an owner ruling); this module only decides whether the list may name the act. Where
it cannot tell (no list found, a list entry it cannot read, unbalanced quotes) it says yes.
"""

import re

from lovspor.legaltime.document import Part
from lovspor.legaltime.instructions import _SUBSTITUTE
from lovspor.legaltime.text import ACT_CITATION, MONTHS

_GLOBAL = re.compile(
    r"^I\s+(?:følgende|følgjande)\s+(?:lover|lovar|lovene|lovane)\b"
    r"(?=[^:]*«)(?=[^:]*\b(?:erstatt\w*|endr\w*|bytt\w*\s+ut|bytast\s+ut)\b)",
    re.I,
)  # a quoted term and a replacing verb before the list, in any order or wording
_ATTEMPT = re.compile(r"\blov\s+(?:av\s+)?\d", re.I)  # an entry that tries to cite an act
_QUOTED = re.compile(r"«[^«»]*»")


def is_global(text: str) -> bool:
    """A global replacement the substitution grammar does not read (that one names sections)."""
    return bool(_GLOBAL.match(text)) and _SUBSTITUTE.match(text) is None


def _refid(match: re.Match[str]) -> str:
    day, month, year, number = match.groups()
    refid = f"lov/{int(year):04d}-{MONTHS[month.lower()]:02d}-{int(day):02d}"
    return refid if number is None else f"{refid}-{int(number)}"


def refids(text: str) -> set[str]:
    """Every act ``text`` cites, numbered or by date alone."""
    return {_refid(match) for match in ACT_CITATION.finditer(text)}


def mentions(text: str) -> set[str]:
    """The acts a node names outside quoted terms (a quoted citation is a word, not an act)."""
    return refids(_QUOTED.sub("", text))


def names(cited: set[str], act: str) -> bool:
    """``act`` is cited, or an act of its date is when either side carries no number."""
    for refid in cited:
        if refid == act or act.startswith(refid + "-") or refid.startswith(act + "-"):
            return True
    return False


def _after_terms(text: str) -> str | None:
    """What follows the first colon outside quoted terms; None when the quotes do not balance."""
    depth = 0
    for index, char in enumerate(text):
        depth += (char == "«") - (char == "»")
        if depth < 0:
            return None
        if char == ":" and depth == 0:
            return text[index + 1 :]
    return "" if depth == 0 else None


def _listing(parts: tuple[Part, ...], at: tuple[int, int]) -> str | None:
    """The list text: the rest of the node, of its part, and of the next part when none is found."""
    part, index = at
    nodes = list(parts[part].nodes)
    head = _after_terms(nodes[index].text)
    if head is None:
        return None
    text = " ".join([head, *(n.text for n in nodes[index + 1 :])])
    if _ATTEMPT.search(text) is None and part + 1 < len(parts):
        text = " ".join([text, *(n.text for n in parts[part + 1].nodes)])
    return text


def global_names(parts: tuple[Part, ...], at: tuple[int, int], act: str) -> bool:
    """Whether the list of the global replacement at ``at`` may name ``act``; yes when unsure."""
    text = _listing(parts, at)
    if text is None:
        return True
    attempts, read = len(_ATTEMPT.findall(text)), len(list(ACT_CITATION.finditer(text)))
    if attempts == 0 or read < attempts:
        return True  # no list found, or an entry the citation grammar cannot read
    return names(refids(text), act)
