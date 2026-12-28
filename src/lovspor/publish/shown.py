"""Whether a page shows what its Markdown says (``publish-check``).

A page and its Markdown are read into one list each: the words, and between them the signs of
structure, named like the elements of HTML. An item has its mark; an item, a paragraph, a
table and a quotation say in how many items they stand. The lists have to be equal. Both
readers are written apart from :mod:`lovspor.publish.html`, which makes the pages, because a
check that shares its reader shares its mistakes.

The Markdown is read by what the corpus renderer writes, line by line; the page is read as a
browser does, which counts the items of an ``<ol>`` itself.
"""

import re
from collections.abc import Iterator
from itertools import count, repeat

from lxml import etree, html

_QUOTED = re.compile(r" *> ?")
_OPENING = re.compile(r" *(?:> ?|(-|\d+\.)(?: +|$))")
_HEADING = re.compile(r"(#{1,6}) +")
_NO_PARAGRAPH = re.compile(r" *(?:$|[|>]|(?:-|\d+\.)(?: |$))")
"""What does not go on with a paragraph above it. A heading does not either, but says no place."""
_RULE = re.compile(r"\|(?: *-{3,} *\|)+")
_RULE_LINE = 2
_BORDER = re.compile(r"(?<!\\)\|")
_BREAK = "\0br"
_IN_A_LINK = rf"\\.|{_BREAK}|[^\[\]\\\0]"
_LINK_TEXT = rf"(?:{_IN_A_LINK}|\[(?:{_IN_A_LINK})*\])*"
_MARK = re.compile(rf"\\([!-/:-@\[-`{{-~])|\*|\[({_LINK_TEXT})\]\([^()\s]*\)")

_NOTHING, _ITEM_MARK, _WORDS = range(3)
"""What stood last in the same place."""

_LISTS = ("ol", "ul")
_PLACED = ("p", "table", "blockquote")
_NAMED = ("h1", "h2", "h3", "h4", "h5", "h6", "tr", "th", "td", "br")
_LINES = frozenset((*_LISTS, "li", *_PLACED, *_NAMED, "thead", "tbody"))
"""Elements that begin a new line: the words before and after them are two."""

_NOT_THE_TEXT = ("nav", "section")
"""What a page puts beside the text: the contents, the way to other pages, the source."""

_WORDS_NAMED = 6


def difference(markdown: str, page: str) -> str | None:
    """The first thing the page shows otherwise than its Markdown, or ``None``."""
    text, seen = said(markdown), shown(page)
    if text == seen:
        return None
    pairs = enumerate(zip(text, seen, strict=False))
    at = next((n for n, (a, b) in pairs if a != b), min(len(text), len(seen)))
    return f"shows {_named(seen[at:])!r} where the text says {_named(text[at:])!r}"


def _named(words: list[str]) -> str:
    """The first words, a sign of structure in brackets."""
    named = [f"[{word[1:]}]" if word[0] == "\0" else word for word in words[:_WORDS_NAMED]]
    return " ".join(named)


def _place(quotations: int, items: int) -> str:
    return ">" * quotations + str(items)


def said(markdown: str) -> list[str]:
    """The words and signs of a Markdown text of the corpus."""
    text = _Markdown()
    return _words(" ".join(part for line in markdown.split("\n") for part in text.read(line)))


def _words(text: str) -> list[str]:
    return _without_marks(text).split()


def _without_marks(text: str) -> str:
    """What is left without link targets, stars and escapes; a link can stand in a link."""
    return _MARK.sub(
        lambda mark: mark[1] or ("" if mark[2] is None else _without_marks(mark[2])), text
    )


class _Markdown:
    """The Markdown, read line by line."""

    def __init__(self) -> None:
        self._open: list[re.Pattern[str]] = []
        """What a line begins with to stand in each open item and quotation, the outer first."""
        self._last = _NOTHING
        self._row = 0

    def read(self, line: str) -> Iterator[str]:
        """The signs and words of the next line."""
        at = self._leave(line)
        while mark := _OPENING.match(line, at):
            yield self._enter(mark)
            at = mark.end()
        body = line[at:].strip()
        self._row = self._row + 1 if body.startswith("|") else 0
        if self._row:
            yield from self._cells(body)
        elif body:
            yield from self._text(body)
        elif self._last == _WORDS:
            self._last = _NOTHING

    def _leave(self, line: str) -> int:
        """Close what the line does not stand in, and say where the rest of it begins.

        A paragraph may go on without the marks of its place.
        """
        at = 0
        for n, inside in enumerate(self._open):
            mark = inside.match(line, at)
            if mark is None:
                if self._last != _WORDS or _NO_PARAGRAPH.match(line, at):
                    del self._open[n:]
                    self._last, self._row = _NOTHING, 0
                break
            at = mark.end()
        return at

    def _enter(self, mark: re.Match[str]) -> str:
        """Open an item or a quotation."""
        place, self._row = self._here(), 0
        if mark[1] is None:
            self._open.append(_QUOTED)
            self._last = _NOTHING
            return f"\0blockquote:{place}"
        begins = mark.end() if mark.end() < len(mark.string) else mark.end(1) + 1
        self._open.append(re.compile(rf" {{{begins - mark.start()}}}|\s*$"))
        self._last = _ITEM_MARK
        return f"\0li:{place}:{mark[1]}"

    def _here(self) -> str:
        quotations = self._open.count(_QUOTED)
        return _place(quotations, len(self._open) - quotations)

    def _text(self, body: str) -> Iterator[str]:
        """A heading or a line of a paragraph. The first words of an item begin none."""
        heading = _HEADING.match(body)
        if heading:
            yield f"\0h{len(heading[1])}"
        elif self._last == _NOTHING:
            yield f"\0p:{self._here()}"
        self._last = _NOTHING if heading else _WORDS
        yield body[heading.end() :] if heading else body

    def _cells(self, line: str) -> Iterator[str]:
        """A row of a table. The rule is none, and neither is a heading without a word."""
        self._last = _NOTHING
        if self._row == 1:
            yield f"\0table:{self._here()}"
        is_rule = self._row == _RULE_LINE and _RULE.fullmatch(line) is not None
        if is_rule or (self._row == 1 and not line.strip("| ")):
            return
        yield "\0tr"
        for cell in _BORDER.split(line.removeprefix("|").removesuffix("|")):
            yield f"\0{'th' if self._row == 1 else 'td'} {cell.replace('<br>', f' {_BREAK} ')}"


def shown(page: str) -> list[str]:
    """The words and signs a browser shows of the text in ``<main>``."""
    try:
        main = html.document_fromstring(page).find(".//main")
    except etree.ParserError:  # an empty page
        main = None
    if main is None:
        return []
    for child in list(main):
        if child.tag in _NOT_THE_TEXT:
            main.remove(child)
    return "".join(_shown(main)).split()


def _shown(main: etree._Element) -> Iterator[str]:
    marks: list[Iterator[str]] = [repeat("-")]  # of the items to come, for each open list
    for event, element in etree.iterwalk(main, events=("start", "end")):
        if element.tag in _LINES:
            yield " "
        if event == "end":
            if element.tag in _LISTS:
                marks.pop()
            yield element.tail or "" if element is not main else ""
            continue
        if element.tag in _LISTS:
            marks.append(_marks(element))
        yield from _sign(element, marks[-1])
        yield element.text or ""


def _marks(listed: etree._Element) -> Iterator[str]:
    """The marks a browser puts before the items of a list."""
    if listed.tag == "ul":
        return repeat("-")
    return (f"{number}." for number in count(int(listed.get("start", "1"))))


def _sign(element: etree._Element, marks: Iterator[str]) -> Iterator[str]:
    if element.tag in _NAMED:
        yield f"\0{element.tag} "
    elif element.tag == "li" or element.tag in _PLACED:
        around = [ancestor.tag for ancestor in element.iterancestors()]
        place = _place(around.count("blockquote"), around.count("li"))
        yield f"\0{element.tag}:{place}{f':{next(marks)}' if element.tag == 'li' else ''} "
