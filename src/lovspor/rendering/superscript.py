"""How a raised character is written in the corpus, and read in a quotation.

Markdown has no superscript, and leaving the raise out joins an exponent to its
base: ``1 x 10<sup>9</sup>`` was published as ``1 x 109``, a different number.
A superscript is therefore written with a caret, as in plain text and in the
source's own formulas: ``1 x 10^9``, ``m^-2``. Braces close one whose end would
not show without them: ``10^{2/3}``, ``10^{-6}K^-1``.

The caret says that the source prints the character raised. One raised figure
is written as what it is, a note mark, like the source's own footnote
references: the figure that ends the line after a number, as on the limit
values of a table. ``20<sup>2</sup>`` there is the limit 20 with note 2, not 20
squared, and becomes ``20[^2]``. After ten, and after a multiplication sign, it
is an exponent.

Not written with a caret:

* the square and cube of a unit (``km2``), an ordinal (``13th``) and the numero
  sign (``No``): the joined form is how they are written in plain text;
* a superscript that belongs to what follows it, such as an isotope (``13C``)
  or the upper half of a fraction (``2/3``);
* a raised sign without a letter or digit (``®``, ``*``);
* a footnote reference, which the source marks as one. It keeps ``[^1]`` even
  where a unit's square was marked by mistake (``mg/dm[^2]``).
"""

import re
import unicodedata
from collections.abc import Iterator

from lxml import etree

FOOTNOTE_REFERENCE_CLASS = "footnotereference"
# Where a line of text ends. Any other element, also one this list does not
# know, stands on the same line as its neighbours: joining is what must not happen.
_LINE_ENDS = frozenset(
    [
        "article",
        "blockquote",
        "body",
        "br",
        "caption",
        "dd",
        "div",
        "dl",
        "dt",
        "footer",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "ol",
        "p",
        "section",
        "table",
        "tbody",
        "td",
        "tfoot",
        "th",
        "thead",
        "tr",
        "ul",
    ]
)

_LETTER_OR_DIGIT = re.compile(r"[^\W_]")
_JOINED_FORMS = (
    # A unit symbol standing as a word of its own, and a 2 or 3 that does not
    # go on as another number: not ``fem²``, not ``m^{2/3}``.
    (
        re.compile(r"(?<![^\W\d_])(?:[kcdmhnµμ]?m|[NS]m|s|sek)$"),
        re.compile(r"[23](?![\w+]|[/,.]\d)"),
    ),
    (re.compile(r"\d$"), re.compile(r"(?:st|nd|rd|th)$")),
    (re.compile(r"(?<![^\W\d_])[Nn]\.?$"), re.compile(r"o$")),
)
# Nothing that could be raised: the start, an opening mark, an operator. A quote
# mark after a letter or digit is a prime or closes a word.
_NO_BASE = re.compile(
    r"(?:^|[(\[{«“„/=+\N{MULTIPLICATION SIGN}\N{MIDDLE DOT}<>]|(?<![^\W_])[\"'])$",
)
# Before a space: a word, a closed bracket, or a word with the minus sign of
# its exponent still on the line (``kWm- <sup>2</sup>``).
_ENDS_A_QUANTITY = re.compile(r"(?:[^\W_][-\N{MINUS SIGN}\N{EN DASH}]?|[)\]}])$")
# What follows directly makes the superscript a prefix: ``13C``, ``2 /3``, and in
# a quotation ``²/₃``.
_CARRIED_BY_WHAT_FOLLOWS = re.compile(
    r"[^\W_]|\s*[/\N{FRACTION SLASH}]\s*[\d\N{SUBSCRIPT ZERO}-\N{SUBSCRIPT NINE}]"
)

# A note mark: figures, after a number that is no variable's index (``x1``) and
# no base of a power (ten, or a factor).
_NOTE_FIGURES = re.compile(r"\d{1,2}(?:,\d{1,2})*")
_NUMBER = re.compile(r"(?<![^\W_])\d+\s?$")
_BASE_OF_A_POWER = re.compile(
    r"(?:(?<![\d,])10"
    r"|(?:(?<![^\W\d_])x|[*\N{MULTIPLICATION SIGN}\N{MIDDLE DOT}\N{DOT OPERATOR}])"
    r"\s?\d+(?:[.,]\d+)?)\s?$",
)

_SHOWS_ITS_END = re.compile(r"[-+\N{MINUS SIGN}\N{EN DASH}]?[^\W_]+")
_RAISED_CHARACTERS = "".join(
    character
    for character in map(chr, range(0x10000))
    if unicodedata.decomposition(character).startswith("<super>")
)
# ``[^1]`` is the corpus's footnote marker, not a superscript.
_WRITTEN_SUPERSCRIPT = re.compile(
    rf"(?P<gap>\s?)(?:(?<!\[)\^(?:\{{(?P<braced>[^{{}}]*)\}}|(?P<plain>{_SHOWS_ITS_END.pattern}))"
    rf"|(?P<raised>[{re.escape(_RAISED_CHARACTERS)}]+))",
)
# Characters of context a reading looks at on either side.
_CONTEXT = 20


def is_footnote_marker(elem: etree._Element) -> bool:
    return elem.tag == "sup" and FOOTNOTE_REFERENCE_CLASS in (elem.get("class") or "").split()


def apart_from_base(elem: etree._Element, text: str) -> str:
    """``text``, the rendered content of ``elem``, kept from joining its base.

    Only a ``<sup>`` or ``<sub>`` has a base; any other element is ``text``.
    """
    if elem.tag == "sup":
        return write_superscript(_text_before(elem), text, _text_after(elem))
    if elem.tag == "sub":
        return write_subscript(_text_before(elem), text)
    return text


def write_superscript(before: str, raised: str, after: str) -> str:
    """``raised`` as the corpus writes it between the texts ``before`` and ``after``."""
    if not _stands_raised(before, raised, after):
        return raised
    if _marks_a_note(before, raised, after):
        return f"[^{raised}]"
    exponent = raised.rstrip(".,;:")
    punctuation = raised[len(exponent) :]
    if _SHOWS_ITS_END.fullmatch(exponent) and not after[:1].isalnum():
        return f"^{exponent}{punctuation}"
    return f"^{{{exponent}}}{punctuation}"


def write_subscript(before: str, lowered: str) -> str:
    """``lowered`` joined to its base, unless a digit would extend the number there."""
    extends_number = before[-1:].isdigit() and lowered[:1].isdigit()
    return f"_{lowered}" if extends_number else lowered


def canonical_superscripts(text: str) -> str:
    """``text`` with every superscript in one notation, for comparing two texts.

    ``10⁹``, ``10^9`` and ``10^{9}`` all become ``10^{9}``, which ``109`` never
    is. After a letter the raise is left out: ``CO²-utslipp`` is an honest quote
    of ``CO^2-utslipp``, and no number changes with it.
    """
    return _WRITTEN_SUPERSCRIPT.sub(_as_compared, text)


def _as_compared(match: re.Match[str]) -> str:
    raised = match["raised"]
    exponent = (
        unicodedata.normalize("NFKC", raised) if raised else match["braced"] or match["plain"] or ""
    )
    text, gap = match.string, match["gap"]
    before = text[max(0, match.start() - _CONTEXT) : match.start()]
    after = text[match.end() : match.end() + _CONTEXT]
    if not _stands_raised(before + gap, exponent, after):
        return f"{gap}{exponent}"
    if before[-1:].isalpha():
        return exponent
    return f"^{{{exponent}}}"


def _stands_raised(before: str, raised: str, after: str) -> bool:
    """Whether joining ``raised`` to what is before it would make another word or number."""
    if not _LETTER_OR_DIGIT.search(raised) or not _belongs_to_base(before, after):
        return False
    return after[:1].isdigit() or not _is_joined_form(before, raised)


def _belongs_to_base(before: str, after: str) -> bool:
    base = before.rstrip()
    if _NO_BASE.search(base):
        return False
    if base == before:
        return True
    return bool(_ENDS_A_QUANTITY.search(base)) and not _CARRIED_BY_WHAT_FOLLOWS.match(after)


def _is_joined_form(before: str, raised: str) -> bool:
    return any(base.search(before) and form.match(raised) for base, form in _JOINED_FORMS)


def _marks_a_note(before: str, raised: str, after: str) -> bool:
    ends_the_line = not after.strip() and _NOTE_FIGURES.fullmatch(raised)
    return bool(ends_the_line and _NUMBER.search(before)) and not _BASE_OF_A_POWER.search(before)


def _text_before(elem: etree._Element) -> str:
    """The end of the source text before ``elem`` on its own line.

    Read from the source and not from the output, where the last character may
    be Markdown's own (``*10*``, ``[10](…)``).
    """
    text = ""
    for piece in _pieces_before(elem):
        text = f"{piece}{text}"
        if len(text) >= _CONTEXT:
            break
    return text


def _text_after(elem: etree._Element) -> str:
    """The start of the source text after ``elem`` on its own line."""
    text = ""
    for piece in _pieces_after(elem):
        text = f"{text}{piece}"
        if len(text) >= _CONTEXT:
            break
    return text


def _pieces_before(elem: etree._Element) -> Iterator[str]:
    node: etree._Element | None = elem
    while node is not None:
        previous = node.getprevious()
        if previous is not None:
            yield previous.tail or ""
            yield _text_of(previous)
            node = None if previous.tag in _LINE_ENDS else previous
            continue
        node = node.getparent()
        if node is not None:
            yield node.text or ""
            node = None if node.tag in _LINE_ENDS else node


def _pieces_after(elem: etree._Element) -> Iterator[str]:
    node: etree._Element | None = elem
    while node is not None:
        yield node.tail or ""
        following = node.getnext()
        if following is not None:
            yield _text_of(following)
            node = None if following.tag in _LINE_ENDS else following
            continue
        node = node.getparent()
        node = None if node is None or node.tag in _LINE_ENDS else node


def _text_of(elem: etree._Element) -> str:
    """The text of ``elem``; a line end inside it stays one.

    A footnote marker is no text that a number could run on into: it is written ``[^1]``.
    """
    if elem.tag in _LINE_ENDS:
        return "\n"
    if is_footnote_marker(elem):
        return ""
    return (elem.text or "") + "".join(f"{_text_of(child)}{child.tail or ''}" for child in elem)
