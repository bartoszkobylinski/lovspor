"""Edits inside a ledd's list markup: an item inserted or removed, or a punktum of one item.

An item is addressed by its ``data-name`` (``b)``, ``3.``). Every edit refuses, with a
reason, whenever the item it names is not one exact unit of the ledd; nothing is guessed.
A punktum of a numbered item (#1128) is spliced into the ledd's markup in place, so the
lead-in, every other item and the item's other punktum keep their bytes.
"""

import re
from xml.sax.saxutils import escape

from lxml import etree

from lovspor.legaltime.document import Ledd, element_text
from lovspor.legaltime.instructions import Address, Operation
from lovspor.legaltime.text import split_sentences
from lovspor.parsing.xml_normalizer import safe_parser

_LETTERS = "abcdefghijklmnopqrstuvwxyzæøå"
# Item edits keep the space between two inline elements; the hashing default would fuse the words.
_FRAGMENT_PARSER = safe_parser(remove_blank_text=False)
_NUMBERED = re.compile(r"\d+[.)]?")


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


def address_problem(address: Address) -> str | None:
    """``§ N <ledd> nr. N <punktum>`` names four levels; an address with fewer is refused."""
    named = address.punktum is not None or address.last_punktum
    if address.ledd is None or address.item is None or not named:
        return "item punktum address lacks its ledd, item or punktum"
    return None


def edit_item_punktum(xml: str, op: Operation) -> Ledd | str:
    """Replace or repeal punktum of item ``nr. N`` in the ledd's numbered list, exactly (#1128)."""
    label = op.address.item or ""
    if any("<" in ledd.xml for ledd in op.ledd):
        return "item punktum payload carries markup"
    paragraph = _item_paragraph(xml, label)
    if isinstance(paragraph, str):
        return paragraph
    text = paragraph.text or ""
    sentences = split_sentences(text)
    if " ".join(sentences) != text:
        return f"item nr. {label} text is not single-spaced: its punktum cannot be cut exactly"
    edited = _edited(sentences, op)
    if isinstance(edited, str):
        return edited
    name = next(paragraph.iterancestors("li")).get("data-name") or ""
    return _spliced(xml, name, escape(text), escape(" ".join(edited)))


def _item_paragraph(xml: str, label: str) -> etree._Element | str:
    """The one text paragraph of numbered item ``label``, at the top of the ledd's list."""
    root = _ledd_root(xml)
    if root is None:
        return "ledd markup does not parse"
    if root.find(".//ol") is None and root.find(".//ul") is None:
        return "the ledd carries no list"
    found = _items(root, label)
    if len(found) != 1:
        return f"item nr. {label} is {f'in {len(found)} places' if found else 'not in the ledd'}"
    item, parent = found[0], found[0].getparent()
    if any(ancestor.tag == "li" for ancestor in item.iterancestors()):
        return f"item nr. {label} sits in a nested list"
    names = (
        [li.get("data-name") or "" for li in parent.iterchildren("li")]
        if parent is not None
        else []
    )
    if not names or not all(_NUMBERED.fullmatch(name) for name in names):
        return f"item nr. {label} is in a list not numbered"
    return _paragraph_of(item, label)


def _paragraph_of(item: etree._Element, label: str) -> etree._Element | str:
    body = list(item)
    paragraphs = list(body[0]) if len(body) == 1 else []
    nested = item.find(".//ol") is not None or item.find(".//ul") is not None
    if nested or len(paragraphs) != 1 or paragraphs[0].get("class") != "legalP":
        return f"item nr. {label} is not one paragraph of text"
    if len(paragraphs[0]):
        return f"item nr. {label} carries inline markup"
    outside = (item.text, body[0].text, body[0].tail, paragraphs[0].tail)
    if any((piece or "").strip() for piece in outside):
        return f"item nr. {label} holds text outside its paragraph"
    return paragraphs[0]


def _edited(sentences: list[str], op: Operation) -> list[str] | str:
    start, end = _sentence_slice(op.address, len(sentences))
    label, count = op.address.item, len(sentences)
    if op.kind == "repeal_item_punktum":
        if not 1 <= start <= end <= count:
            return f"punktum {start}-{end} of item nr. {label} does not exist among {count}"
        kept = sentences[: start - 1] + sentences[end:]
        return kept or f"repealing punktum {start}-{end} leaves item nr. {label} without text"
    supplied = [s for s in split_sentences(" ".join(ledd.text for ledd in op.ledd)) if s]
    if len(op.ledd) != 1 or not supplied:
        return f"item punktum payload is {len(op.ledd)} paragraphs, not one paragraph of text"
    if not 1 <= start <= end <= count or len(supplied) != end - start + 1:
        return (
            f"punktum {start}-{end} of item nr. {label}: {count} existing, {len(supplied)} supplied"
        )
    return sentences[: start - 1] + supplied + sentences[end:]


def _spliced(xml: str, name: str, old: str, new: str) -> Ledd | str:
    """Swap the item paragraph's text inside the ledd's own markup; every other byte stays."""
    head = (
        rf'(<li\b[^>]*\sdata-name="{re.escape(name)}"[^>]*>\s*<article\b[^>]*>\s*<article\b[^>]*>)'
    )
    pattern = re.compile(head + re.escape(old) + r"(</article>)")
    spliced, count = pattern.subn(lambda m: m.group(1) + new + m.group(2), xml)
    root = _ledd_root(spliced) if count == 1 else None
    if root is None:
        return "item punktum not located exactly in the ledd markup"
    return Ledd(xml=spliced, text=element_text(root))
