"""A punktum instruction's replacement sentence printed as a bare ``defaultP``.

``lov/2024-06-25-53`` part XI prints ``§ 12-11 sjette ledd fjerde punktum skal lyde:`` and its
replacement sentence as two ``defaultP`` in one ``change`` article. Every ``paragraph`` used
to start a new instruction, so the sentence became an operation of no target and the
instruction carried no payload.

The paragraph right after the instruction is its payload only when the instruction is a
punktum replacement or insertion, both sit in the same ``change`` article, and no sentence
of the paragraph could itself instruct. Anything else keeps starting a new instruction, so
a real instruction is never swallowed as a payload.
"""

import re
from collections.abc import Callable

from lovspor.legaltime.attribution import is_intro
from lovspor.legaltime.document import Ledd, Node
from lovspor.legaltime.text import split_sentences

PUNKTUM_KINDS = frozenset({"replace_punktum", "insert_punktum"})
_INSTRUCTION_CUE = re.compile(
    r"\blyde\b|\bopphev|\bblir\b|\bvert\b|\bendr(?:es|ast)\b|\btilføy|:\s*$", re.I
)


Classify = Callable[[str], tuple[str, object]]


def absorbs(opener: Node, node: Node, classify: Classify) -> bool:
    """True when ``node`` is the payload of the punktum instruction ``opener``."""
    if node.kind != "paragraph" or not node.change_part or node.change_part != opener.change_part:
        return False
    if classify(opener.text)[0] not in PUNKTUM_KINDS:
        return False
    sentences = split_sentences(node.text)
    return bool(sentences) and not any(
        _INSTRUCTION_CUE.search(s) or classify(s)[0] != "unsupported" or is_intro(s)
        for s in sentences
    )


def as_payload(node: Node) -> Node:
    """An absorbed ``defaultP`` carries its sentence as one ledd text, like an inline payload."""
    if node.kind != "paragraph":
        return node
    return node.model_copy(update={"kind": "ledd", "ledd": Ledd(xml=node.text, text=node.text)})
