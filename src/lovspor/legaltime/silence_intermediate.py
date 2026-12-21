"""What a law reached only through the act's amenders owes the act (#1109, ADR-0020 D7).

A member is collected for the act when its header lists the act. ``lov/2010-12-10-76`` VIII
rewrites, inside ``lov/2009-06-19-74`` part I, straffeloven § 412 nr. 179; its header lists
2009-74 and not straffeloven, so the replay of straffeloven never saw it. ``archive`` now also
collects every law reached from the act's amenders through header lists (``Evidence.chained``).
None of it is applied: amendments of amendments are not read. A node of such a member is owed to
the act when, read alone or governed by the intro before it:

- one of its operations names the act;
- it is instruction-shaped and names the act (citation, a date-only citation that may be it, or
  its short title) before any payload and outside quotes. A provision of a new act that cites the
  act, a header list of amended acts and the act quoted inside a payload are not instructions;
- #1106's rule holds: it may change the amendment of the act by a law that amends it;
- it repeals or commences, as a whole or by part, a law that amends the act ("Lov … nr. 74
  del I trer i kraft …", "Lov … oppheves.").

An instruction-shaped node (or the source of an operation naming no act) that cites no act in
any reading, and states no operation naming a law, is read for the amending laws the member's
header lists: the evidence that put it in the chain. An unlabelled part is named ``[<index>]``.

Not contained: a change of an ordinary act's own provision that carries its amendment of the
act (its "endringer i andre lover" section), when the node names neither the act nor uses
amendment-of-amendment wording. Reading which provision of that act holds the amendment needs
the act's structure; #1106's rule leaves it alone, and so does this.

The problem holds at every date. The member's publication is kept as provenance and never bounds
its possible effect (ADR-0020 Clarification 1): a later law may act retroactively.
"""

import re
from hashlib import sha256

from lovspor.legaltime.document import Document, Node
from lovspor.legaltime.instructions import _next_instruction
from lovspor.legaltime.silence import Silence, _Member, _readings
from lovspor.legaltime.silence_chain import Chain, address
from lovspor.legaltime.silence_names import header_list, mentions, names, shaped

INTERMEDIATE = "a member amending a law in the act's amendment chain is not read for it (#1109)"

_OPENS = re.compile(r"\bly(?:de|da)(?:\s+slik)?:\s*$")
_WHOLE_LAW = re.compile(
    r"^(?:Lov|Lova|Loven)\s+\d{1,2}\.\s+\w+\s+\d{4}(?:\s+nr\.\s*\d+)?[^.:§]*?"
    r"\b(?:trer\s+i\s+kraft|trår\s+i\s+kraft|tek\s+til\s+å\s+gjelde|gjeld\w*\s+fr[aå]"
    r"|oppheves|opphevast)\b",
    re.I,
)  # the law itself repealed or commenced, not its own provisions


def _amending(ties: Chain, cited: set[str]) -> set[str]:
    return {c for c in cited if any(names({c}, law) for law in ties.amending)}


def _ties(ties: Chain, text: str, laws: set[str]) -> bool:
    """``text``, read for ``laws``, names the act, may change an amendment of it, or repeals or
    commences a law that amends it."""
    if shaped(text) and ties.names_act(text):
        return True
    whole = _WHOLE_LAW.match(text) is not None and bool(_amending(ties, mentions(text)))
    return whole or ties.owes(text, laws)


def _payload(nodes: list[Node]) -> set[int]:
    """Every node inside the payload an instruction ending ``lyde:``/``lyda:`` opens."""
    return {
        i
        for s, node in enumerate(nodes)
        if _OPENS.search(node.text)
        for i in range(s + 1, _next_instruction(nodes, s + 1))
    }


def _owes(ties: Chain, nodes: list[Node], index: int, read: tuple[set[str], set[str]]) -> bool:
    """``read`` is the acts of the node's operations and the header's amending laws, which
    (empty unless the node instructs) stand in when no operation names a law and no reading
    cites an act."""
    acts, listed = read
    if ties.act in acts:
        return True
    if header_list(nodes[index].text):
        return False
    readings = _readings(nodes, index)
    fallback = set() if any(mentions(address(text)) for text in readings) else listed
    return any(
        _ties(ties, text, acts or _amending(ties, mentions(address(text))) or fallback)
        for text in readings
    )


class _Chained(_Member):
    """One collected member that does not list the act."""

    def owed(self, at: tuple[int, int], reason: str) -> Silence:
        """Unbounded; an unlabelled part is named by its index so two never share an id."""
        section = self.document.parts[at[0]]
        digest = sha256(section.nodes[at[1]].text.encode("utf-8")).hexdigest()
        label = section.label or f"[{at[0]}]"
        refid, member = self.document.header.refid, self.document.member
        problem = f"{refid}#{label}:{at[1]}: {reason} ({member}; quote sha256 {digest})"
        return Silence(problem=problem, known_from=self.known, bounded=False)

    def owed_nodes(self) -> list[Silence]:
        listed = _amending(self.ties, set(self.document.header.changes_to_documents))
        found: list[Silence] = []
        for part, section in enumerate(self.document.parts):
            nodes = list(section.nodes)
            read = {node: acts for (p, node), acts in self.sources.items() if p == part}
            unknown = {node for p, node in self.unattributed if p == part}
            payload = _payload(nodes)
            for index, node in enumerate(nodes):
                if index in payload and not shaped(node.text):
                    continue  # the act quoted in a payload is that payload's text
                instructs = index in unknown or shaped(node.text)
                header = listed if instructs else set()
                if _owes(self.ties, nodes, index, (read.get(index, set()), header)):
                    found.append(self.owed((part, index), INTERMEDIATE))
        return found


def intermediate_silences(ties: Chain, chained: tuple[Document, ...]) -> list[Silence]:
    """Every node of a collected member that may change the act's text, owed at every date."""
    return [silence for document in chained for silence in _Chained(document, ties).owed_nodes()]
