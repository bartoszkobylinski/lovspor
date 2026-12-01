"""The one section an ``unsupported`` instruction names, under the owner's narrow rule.

Owner decision 2026-12-01 (lovspor #861, comment 7304526367, item 2): an unsupported
instruction that explicitly names exactly one section of the affected act reaches only that
section, when it cannot change the act's structure. Everything else keeps ADR-0020 Decision 7's
act-level blanket; the general per-operation reach sets (lovspor-notebook #173) stay gated.

The reading is deliberately strict: the section must head the instruction (``I § 18-2 nr. 16
skal …``), no other section of the act may be named (a ``§`` after a citation of another act is
that act's, and only one is allowed there), and any word that could create, renumber, move or
repeal a section, or name a chapter, a part or the act as a whole, refuses the rule. A refusal
returns None, which leaves the operation exactly where it was before the rule.
"""

import re

from lovspor.legaltime.instructions import Operation
from lovspor.legaltime.text import ACT_CITATION, act_refid, section_key

_HEAD = re.compile(  # a key followed by more of a key (``§ 28-A1``) is not read as ``§ 28``
    r"^(?:I\s+)?(§\s*\d+(?:[A-Z]|\s[A-Z](?=-))?(?:-\d+)?(?:\s*[a-hj-zæøå](?![a-zæøå]))?)(?![\w-])"
)
_SEVERAL = re.compile(r"§§|\b(?:og|til|eller)\s+(?:§|\d)", re.I)
_AFTER_HEAD = (
    re.compile(  # ``§ 12 a og b``, ``§ 12, 13``, ``§ 12-1`` dash ``12-3``: several sections
        r"\s*(?:,|og\b|til\b|eller\b|[-\u2013\u2014])\s*(?:\d|[a-zæøå](?![a-zæøå]))", re.I
    )
)
_STRUCTURAL = re.compile(
    r"\bny(?:tt|e)?\s+(?:§|kapit|kap\.|del\b|\w+\s+del\b)|\b(?:blir|vert)\s+(?:ny\w*|§|kapit\w*|del)"
    r"|\b(?:nåværende|nåverande|noverande|noværende|gjeldende|gjeldande|tidlegare|tidligere)\b|\bflytt\w*|\bomnummer\w*|\bkapit\w*|\bkap\."
    r"|\bdel(?:en)?\b|\b(?:loven|lova|lovens|lovas|øvrig|øvrige|hele|heile|overalt|samtlige)\b",
    re.I,
)
_REPEAL = re.compile(
    r"\b(?:oppheves|opphevast|oppheva|opphevet|strykes|sletta|utgår|falle\s+bort|faller\s+bort"
    r"|fell\s+bort|bortfall\w*)\b",
    re.I,
)
_INSTRUCTS = re.compile(  # a payload fragment such as a bare heading ``§ 70.`` instructs nothing
    r"\b(?:lyde|skal|oppheves|opphevast|oppheva|strykes|sletta|utgår|erstattes|føyes|endres"
    r"|endrast|endra|gjøres|gjerast|blir|vert)\b",
    re.I,
)
_SUB_UNIT = re.compile(r"\b(?:ledd|punktum|nr\.|bokstav)", re.I)


def single_section(op: Operation) -> str | None:
    """The section key an attributed unsupported instruction alone reaches; None otherwise."""
    if op.kind != "unsupported" or op.act is None:
        return None
    own = _own_text(op.instruction, op.act)
    head = _HEAD.match(own) if own is not None else None
    if own is None or head is None or own.count("§") != 1 or _SEVERAL.search(own):
        return None
    if _AFTER_HEAD.match(own, head.end()):
        return None
    if not _INSTRUCTS.search(op.instruction):
        return None
    if _STRUCTURAL.search(op.instruction) or _repeals_whole(op.instruction):
        return None
    return section_key(head.group(1))


def _own_text(instruction: str, act: str) -> str | None:
    """The part naming this act's units: up to a citation of another act, whose tail names one §."""
    cited = ACT_CITATION.search(instruction)
    if cited is None:
        return instruction
    tail = instruction[cited.end() :]
    if act_refid(cited.group(0)) == act or tail.count("§") > 1 or _SEVERAL.search(tail):
        return None
    return instruction[: cited.start()]


def _repeals_whole(instruction: str) -> bool:
    return bool(_REPEAL.search(instruction)) and not _SUB_UNIT.search(instruction)
