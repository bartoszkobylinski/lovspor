"""A punktum instruction's replacement sentence printed as a bare ``defaultP``.

``lov/2024-06-25-53`` part XI prints ``§ 12-11 sjette ledd fjerde punktum skal lyde:`` and its
replacement sentence as two ``defaultP`` in one ``change`` article. Every ``paragraph`` used
to start a new instruction, so the sentence became an operation of no target and the
instruction carried no payload.

The paragraph right after the instruction is its payload only when the instruction is a
punktum replacement or insertion, both sit in the same ``change`` article, and nothing in
the paragraph could itself instruct. The veto is the instruction grammar's own shapes,
read anywhere in the whole text and in every sentence of it, plus a net of instruction
words. Anything else keeps starting a new instruction, so a real instruction is never
swallowed as a payload: absorbing one would hide an operation.
"""

import re
from functools import cache

from lovspor.legaltime import attribution
from lovspor.legaltime.document import Ledd, Node
from lovspor.legaltime.text import split_sentences

PUNKTUM_KINDS = frozenset({"replace_punktum", "insert_punktum"})
_INSTRUCTION_CUE = re.compile(  # a second net under the grammar: words that instruct
    r"\blyder?\b|\bopphev|\bblir\b|\bvert\b|\bendr(?:es|ast|a)\b|\btilføy|\butgår\b"
    r"|\bstrykes\b|\bsettes\s+inn\b|\binnsettes\b|\btas\s+inn\b|:\s*$",
    re.I,
)


@cache
def _shapes() -> tuple[re.Pattern[str], ...]:
    """Every pattern the instruction grammar reads an instruction or an intro by."""
    from lovspor.legaltime import instructions as g  # noqa: PLC0415 — it builds on this module

    rules = tuple(pattern for _, pattern in g._RULES)
    fixed = (g._STRUCTURE, g._SUBSTITUTE, g._SUBSTITUTE_IN, g._UNBOUND_INTRO, g._MULTI_REPEAL)
    return (*fixed, re.compile(rf"\b{g._REPEAL}", re.I), *rules)


def _instructs(text: str) -> bool:
    """True when ``text`` could be an instruction or an intro by any shape the reader knows."""
    from lovspor.legaltime import instructions as g  # noqa: PLC0415 — it builds on this module

    return (
        any(pattern.search(text) for pattern in _shapes())
        or _INSTRUCTION_CUE.search(text) is not None
        or g.classify(text)[0] != "unsupported"
        or attribution.is_intro(text)
        or attribution.opens_block(text)
        or g._unbound_intro(text)
    )


def absorbs(opener: Node, node: Node) -> bool:
    """True when ``node`` is the payload of the punktum instruction ``opener``."""
    from lovspor.legaltime import instructions as g  # noqa: PLC0415 — it builds on this module

    if node.kind != "paragraph" or not node.change_part or node.change_part != opener.change_part:
        return False
    if g.classify(opener.text)[0] not in PUNKTUM_KINDS:
        return False
    sentences = split_sentences(node.text)
    return bool(sentences) and not any(_instructs(s) for s in (node.text, *sentences))


def as_payload(node: Node) -> Node:
    """An absorbed ``defaultP`` carries its sentence as one ledd text, like an inline payload."""
    if node.kind != "paragraph":
        return node
    return node.model_copy(update={"kind": "ledd", "ledd": Ledd(xml=node.text, text=node.text)})
