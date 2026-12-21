"""The nodes of a commencement decision that are its text (#1402, ADR-0031 C0).

Lovtidend prints editorial footnotes in ``<footer class="footnotes">`` and official corrections in
a section headed "Rettelser" (``article.gazettenote``). Neither is the decision: a footnote is the
editorial office's remark, and a correction is read only under ADR-0031 once it is accepted. Until
then both are left out of the decision's sentences. Only the decision reader uses this; how a law
or a decision is parsed (``document.py``) is unchanged.
"""

import re
from collections.abc import Iterator

from lovspor.legaltime.document import Document, Node

_RETTELSER = re.compile(r"^\s*Rettels(?:e|er|ar)\s*$", re.I)
_NOTES = frozenset({"footnotes", "footnote", "gazettenote"})


def decision_nodes(decision: Document) -> Iterator[Node]:
    """Every node of the decision outside its footnotes and its Rettelser section."""
    for part in decision.parts:
        if _RETTELSER.match(part.label):
            continue
        yield from (node for node in part.nodes if node.css_class not in _NOTES)
