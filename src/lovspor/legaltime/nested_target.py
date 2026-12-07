"""An amendment to the text a host's list item amends another act with (#1192).

``lov/2022-06-17-45`` part II amends barnevernsloven (``lov/2021-06-18-97``): "I § 18-2 nr. 16
skal endringen i lov 29. april 2005 nr. 20 om innkreving av underholdsbidrag mv. § 5 annet
ledd annet punktum lyde:". Its target is barnevernsloven § 18-2, item 16: the text of the
amendment that item makes to lov 2005-04-29-20, never lov 2005-04-29-20 itself.

The host provision the replay holds keeps only its ledd; the item intros and the nested
instructions between them are not ledd. So the target is read where they are printed, in the
host act's enacting announcement: exactly one item ``N.`` opening the amendments of the same
act, running to item ``N+1`` or the host's end; in it exactly one "<unit> skal lyde:" and,
after it, exactly one ledd. That ledd's place among the host's printed ledd is its number in
the replayed provision only while every ledd up to it is still the enacted one, which the
replay checks. Every other shape refuses with a reason; nothing is guessed.
"""

import re

from lovspor.legaltime.document import Document, Ledd, Node
from lovspor.legaltime.text import ORDINAL_ALT

_SEC = r"§\s*\d+(?:-\d+)?(?:\s?[a-hj-zæøå](?![a-zæøå]))?"
_UNIT = rf"{_SEC}(?:\s+(?:{ORDINAL_ALT})\s+ledd)?(?:\s+(?:{ORDINAL_ALT})\s+punktum)?"
AMENDMENT = re.compile(
    rf"^I\s+(?P<sec>{_SEC})\s+nr\.\s+(?P<nr>\d{{1,3}})\s+skal\s+endringen\s+i\s+"
    r"(?P<cited>lov\s+\d{1,2}\.\s+[a-zæøå]+\s+\d{4}\s+nr\.\s+\d+\s+om\s+[^§:]+?)\s+"
    rf"(?P<unit>{_UNIT})\s+lyde:$"
)
_ITEM = re.compile(r"^(\d{1,3})\.\s")
_OPENS = "gjøres følgende endringer:"


def nested_target(
    document: Document, section: str, item: str, sentence: str
) -> tuple[Ledd, ...] | str:
    """The host's printed ledd up to and including the one ``sentence`` replaces, or a refusal."""
    match = AMENDMENT.match(sentence)
    if match is None:
        return "nested amendment sentence outside the grammar"
    hosts = [p for p in document.provisions if p.key == section]
    if len(hosts) != 1:
        return f"{section} in {len(hosts)} places in the enacted text"
    nodes = [n for part in document.parts for n in part.nodes if n.host_section == section]
    found = _item(nodes, item, match.group("cited"))  # node text is collapsed already
    if isinstance(found, str):
        return f"{section} nr. {item}: {found}"
    at = _payload(nodes, found, f"{match.group('unit')} skal lyde:")
    if isinstance(at, str):
        return f"{section} nr. {item}: {at}"
    return tuple(n.ledd for n in nodes[: at + 1] if n.kind == "ledd" and n.ledd is not None)


def _number(node: Node) -> str | None:
    match = _ITEM.match(node.text) if node.kind == "paragraph" else None
    return match.group(1) if match else None


def _item(nodes: list[Node], item: str, cited: str) -> tuple[int, int] | str:
    """(intro, end) positions of item ``item``: one intro, ended by the next item or the host."""
    intros = [i for i, node in enumerate(nodes) if _number(node) is not None]
    starts = [i for i in intros if _number(nodes[i]) == item]
    if len(starts) != 1:
        return f"item {item} in {len(starts)} places"
    later = [i for i in intros if i > starts[0]]
    if later and _number(nodes[later[0]]) != str(int(item) + 1):
        return f"item {item} is followed by item {_number(nodes[later[0]])}"
    if nodes[starts[0]].text != f"{item}. I {cited} {_OPENS}":
        return f"item {item} does not open the amendments of {cited}"
    return starts[0], later[0] if later else len(nodes)


def _payload(nodes: list[Node], span: tuple[int, int], wanted: str) -> int | str:
    """The position of the one ledd after the item's one instruction ``wanted``."""
    start, end = span
    hits = [
        i for i in range(start + 1, end) if nodes[i].kind == "paragraph" and nodes[i].text == wanted
    ]
    if len(hits) != 1:
        return f"«{wanted}» in {len(hits)} places in the item"
    body = hits[0] + 1
    count = 0
    while body + count < end and nodes[body + count].kind == "ledd":
        count += 1
    if count != 1:
        return f"«{wanted}» carries {count} ledd, not one"
    return body
