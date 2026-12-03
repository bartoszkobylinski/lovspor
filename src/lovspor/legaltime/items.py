"""Edits inside a ledd's list markup: an item inserted or removed, and a ledd's punktum range.

An item is addressed by its ``data-name`` (``b)``, ``3.``). Every edit refuses, with a
reason, whenever the item it names is not one exact unit of the ledd; nothing is guessed.
"""

from lxml import etree

from lovspor.legaltime.document import Ledd, element_text
from lovspor.legaltime.instructions import Address
from lovspor.parsing.xml_normalizer import safe_parser

_LETTERS = "abcdefghijklmnopqrstuvwxyzæøå"
# Item edits keep the space between two inline elements; the hashing default would fuse the words.
_FRAGMENT_PARSER = safe_parser(remove_blank_text=False)


def _previous_label(label: str) -> str | None:
    """The item label before ``label``: ``c`` → ``b``, ``3`` → ``2``; None for the first."""
    if label.isdigit():
        return str(int(label) - 1) if int(label) > 1 else None
    position = _LETTERS.find(label)
    return _LETTERS[position - 1] if position > 0 else None


def _items(root: etree._Element, label: str) -> list[etree._Element]:
    return [li for li in root.iter("li") if (li.get("data-name") or "").rstrip(".)") == label]


def _insert_item(xml: str, label: str, payload: str) -> Ledd | str:
    """A new ``<li>`` after its predecessor in the ledd's list, in Lovdata's item markup."""
    root = _ledd_root(xml)
    if root is None:
        return "ledd markup does not parse"
    if _items(root, label):
        return f"item {label} is already in the ledd"
    before = _previous_label(label)
    anchors = _items(root, before) if before else []
    lists = root.findall(".//ol") + root.findall(".//ul")
    if before is not None and len(anchors) != 1:
        return f"item {before}, the one before {label}, is {'not in the ledd' if not anchors else f'in {len(anchors)} places'}"  # noqa: E501
    if before is None and len(lists) != 1:
        return f"the ledd carries {len(lists)} lists"
    new = _item_element(label, payload)
    if isinstance(new, str):
        return new
    if anchors:
        anchors[0].addnext(new)
    else:
        lists[0].insert(0, new)
    return _ledd_from_root(root)


def _item_element(label: str, payload: str) -> etree._Element | str:
    markup = (
        f'<li data-name="{label}."><article class="listArticle">'
        f'<article class="legalP">{payload}</article></article></li>'
    )
    try:
        return etree.fromstring(markup, parser=_FRAGMENT_PARSER)
    except etree.XMLSyntaxError:
        return "item payload markup does not parse"


def _ledd_root(xml: str) -> etree._Element | None:
    try:
        return etree.fromstring(f"<article>{xml}</article>", parser=_FRAGMENT_PARSER)
    except etree.XMLSyntaxError:
        return None


def _remove_item(xml: str, label: str) -> Ledd | str:
    root = _ledd_root(xml)
    if root is None:
        return "ledd markup does not parse"
    found = _items(root, label)
    if len(found) != 1:
        return f"bokstav {label} matched {len(found)} list items"
    parent = found[0].getparent()
    if parent is None:
        return f"item {label} has no list around it"
    parent.remove(found[0])
    return _ledd_from_root(root)


def _ledd_from_root(root: etree._Element) -> Ledd:
    inner = (root.text or "") + "".join(etree.tostring(child, encoding=str) for child in root)
    return Ledd(xml=inner, text=element_text(root))


def _sentence_slice(address: Address, count: int) -> tuple[int, int]:
    """1-based inclusive sentence range an address names; ``siste punktum`` is the last one."""
    if address.last_punktum:
        return count, count
    start = address.punktum or 1
    return start, address.punktum_end or start
