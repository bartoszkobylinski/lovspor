"""The act's text that is no section's, which a global word replacement may not leave behind.

Review 1 of #1105: a listed term in the act's title, a chapter or part heading, a preamble, a
paragraph or ledd outside every section, a paragraph inside a section that is not one of its
ledd, or a section's note is a place the replay does not edit, so the replacement is refused
(``global_apply.OUTSIDE``). Two kinds of text are not the act's own and are left out:

- the enacting announcement's opening lists (``Endringer i følgende lover: …``,
  ``Følgende lov oppheves: …``) before the first section;
- the instructions inside a section that amends other acts (its first ledd reads ``… gjøres
  følgende endringer i andre lover:``, barnevernsloven § 18-2). Those amend other acts and the
  consolidated text prints the section as three dashes; the payload ledd stay the section's own.

The text is the enacting member's, read once; it is not replayed.
"""

import re
import unicodedata

from lovspor.legaltime.document import Document, Node

_HEADER = "legalArticleHeader"
_ANNOUNCEMENT = re.compile(
    r"^(?:Endring\w*\s+i\s+(?:følgende|følgjande)\b"
    r"|(?:Følgende|Følgjande)\s+lov\w*\s+(?:oppheves|vert\s+oppheva)\b)",
    re.I,
)
_AMENDS_OTHERS = re.compile(
    r"\b(?:gjøres|gjerast|blir\s+gjort|vert\s+gjort)\s+(?:følgende|følgjande)\s+endring\w*"
    r"\s+i\s+andre\s+lov",
    re.I,
)


class _Walk:
    """One part's nodes: which belong to a section's ledd, which amend others, which are outside."""

    def __init__(self) -> None:
        self.inside = self.amends = self.opening = False
        self.found: list[str] = []

    def take(self, node: Node) -> None:
        if node.css_class == _HEADER:
            self.inside, self.amends, self.opening = True, False, True
            return
        if self.opening and node.kind == "ledd":
            self.amends = _AMENDS_OTHERS.search(node.text) is not None
        self.opening = False
        if self._outside(node):
            self.found.append(node.text)

    def _outside(self, node: Node) -> bool:
        if not self.inside:
            return _ANNOUNCEMENT.match(node.text) is None
        return node.kind != "ledd" and not self.amends


def outside_text(document: Document) -> tuple[str, ...]:
    """Every text of the act outside its sections' headings and ledd, in NFC."""
    found = [document.header.title, *(part.label for part in document.parts)]
    found += [note for provision in document.provisions for note in provision.notes]
    for part in document.parts:
        walk = _Walk()
        for node in part.nodes:
            walk.take(node)
        found += walk.found
    return tuple(unicodedata.normalize("NFC", text) for text in found if text.strip())
