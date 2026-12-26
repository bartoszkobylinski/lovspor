"""Whether a quotation stands in a section, for ``verify_quote``.

The corpus is Markdown, and nobody quotes Markdown: almost one sentence in five has a link
or other markup in it. So a quotation is looked for in the text a reader sees, the heading
included. And it counts only when it begins and ends with whole words and numbers:
``skyldig`` is not what ``uskyldig`` says, nor ``500 kroner`` what ``1 500 kroner`` says.

A blank in a quotation may stand for a line end, but not everywhere: the last cell of one
row and the first of the next do not belong together, nor do ``§ 20`` at the end of a line
and the item ``a.`` below it. So the ends of lines, cells and rows stay visible while the
words are compared.
"""

import re
from bisect import bisect_left
from collections.abc import Callable, Iterable, Iterator, Mapping
from functools import lru_cache
from itertools import groupby, islice, pairwise
from typing import Any

NOTE_MARK = re.compile(r"\[\^[^\]\s]{1,16}\]")
"""A rendered footnote marker (``[^1]``), dropped before quote matching.

The marker is the renderer's own annotation, not words of the statute: it sits
mid-sentence, flush against the word it annotates, and no one quoting the law
reproduces it. Leaving it in makes an honest quote fail — the state this guard
must never reach, because a guard that rejects real text teaches the AI to stop
calling it. Verified on the live corpus before renderer 5: the faithful quote of
``§ 8`` in ``lov-om-omordning-af-det-civile-embedsverk`` came back
``verified: false`` while only the marker-carrying variant passed.

Dropped rather than folded to a space: the marker interrupts the sentence
without being a word boundary of it, so removing it rejoins the text exactly as
the statute reads. Bounded and whitespace-free so the pattern cannot swallow a
span of real legal text between two unrelated brackets."""

_LINE, _CELL = "\N{PILCROW SIGN}", "\N{SYMBOL FOR UNIT SEPARATOR}"
_ROW, _TABLE_END = "\N{RETURN SYMBOL}", "\N{EJECT SYMBOL}"
_SHARED = "\N{SYMBOL FOR RECORD SEPARATOR}"
"""Signs that no act uses, for the end of a line, the border of a cell, the start of a table
row, the end of a table, and a first cell that stands in a row above. In a comparison each of
them is a blank."""
_SIGNS = f"{_LINE}{_CELL}{_ROW}{_TABLE_END}{_SHARED}"
_SIGN = re.compile(f"[{_SIGNS}]")
_ROW_SIGN = re.compile(f"[{_ROW}{_TABLE_END}{_SHARED}]")
_LINE_END = re.compile(r"[\t\r\n]+")
_GAP = re.compile(f" ?[{_SIGNS}][ {_SIGNS}]*")
_CELL_ENDS = f" |{_LINE}{_CELL}"

_NO_WIDTH = (*range(0x200B, 0x2010), *range(0x202A, 0x202F), *range(0x2060, 0x206A), 0xFE0E, 0xFE0F)
_ALIKE = str.maketrans(
    {
        **dict.fromkeys("\N{LEFT-POINTING DOUBLE ANGLE QUOTATION MARK}", '"'),
        **dict.fromkeys("\N{RIGHT-POINTING DOUBLE ANGLE QUOTATION MARK}", '"'),
        **dict.fromkeys("\N{HYPHEN}\N{NON-BREAKING HYPHEN}\N{FIGURE DASH}\N{HORIZONTAL BAR}", "-"),
        **dict.fromkeys((*_NO_WIDTH, 0xFEFF)),
    }
)
"""What ``fold`` leaves apart although a reader cannot tell, or does not care."""
_FRACTION = re.compile(r"(?<=\d)(?=[\u00bc-\u00be\u2150-\u215e])")
"""``1½`` is 1 1/2; ``fold`` alone would make it 11/2."""

_TABLE_RULE = re.compile(r"^[ \t]*\|(?:[ \t]*-{3,}[ \t]*\|)+[ \t]*$", re.MULTILINE)
_TABLE_ROW = re.compile(rf"^[ \t{_SHARED}]*\|(?:.*\|)?[ \t]*$", re.MULTILINE)
_DATE = (
    r"\d+\\?\. (?:(?:jan|febr?)(?:uar)?|mars|apr(?:il)?|mai|ju[nl]i?|aug(?:ust)?|okt(?:ober)?"
    r"|(?:sept?|nov|des)(?:ember)?)\b"
)
_UNIT = (
    r"(?:halv|kilo|milli)\w*|år|måned|månad|uke|veke|dag|døgn|time|prosent|krone|meter|tonn|liter"
)
_AMOUNT = (
    r"(?:to|tre|fire|fem|seks|sju|syv|åtte|ni|ti|elleve|tolv|(?:tret|fjor|fem|seks|syt|at|nit)ten"
    r"|(?:tjue|tyve|tretti|tredve|førti|femti|seksti|sytti|åtti|nitti|hundre|tusen|halvann)\w*"
    rf"|(?:[eé]i?n|[eé]i?tt?) (?:{_UNIT})|[Kk]r|kroner|NOK|ca)\b|[\u00bc-\u00be]|-?\d(?!\d*\. )"
)
_LINE_MARK = re.compile(rf"^(?:>(?! *(?:{_AMOUNT}|{_DATE}))|#+ )", re.MULTILINE)
"""The mark of a change note, a heading or a quotation; in ``> 5 år``, ``> to år``, ``> kr 400``
and ``> 1. juli`` the sign says "more than" or "after"."""
_DASH = re.compile(r"^((?: *\d+\. ++)*) *(?:- +)+", re.MULTILINE)
"""The bullet Markdown puts before an item; the number or letter behind it is the law's."""
_COUNTED = re.compile(r"^ *(?:(?:-|\d+\.) +)+", re.MULTILINE)
"""The number of a counted list as well: a browser shows it and does not copy it."""
_LAW_MARK = (
    r"«?\(?(?:[^\W\d_]a?|a[^\W\d_]|([^\W\d_])\1|[ivxl]+|\d+(?:\.\d+)*[a-z]?)\\?[.)]+"
    r"|\.\d+(?:\.\d+)*[a-z]?"
)
_ITEM_MARK = re.compile(
    rf"{_COUNTED.pattern}(?:(?!ca\.|{_DATE})(?:{_LAW_MARK})(?: |$))?",
    re.MULTILINE | re.IGNORECASE,
)
"""All that stands before the text of an item: ``1. ``, ``- ba. ``, ``- (2) ``, ``- .1 ``. Not
the first word of the text, as in ``- nr. 5``, ``- ca. 5 kg``, ``- 5 kg`` or ``- 1. januar``."""
_LEFT_OUT = ((_DASH, r"\1"), (_COUNTED, ""), (_ITEM_MARK, ""))
"""The marks of a list that a quotation may be without."""
_NUMBERING = r"(?:[^\W\d_]{1,2}|[ivxl]{3,}|\d{1,2}(?:\.\d{1,2})*[a-z]?)"
_DOTTED_MARK = re.compile(
    rf"""((?:\A|[{_SIGNS}])(?:(?:-|\d+\.) )*"?(?!{_DATE}){_NUMBERING})\.(?=[ {_SIGNS}])"""
)
"""``c.`` at the start of a line, or behind the number there: many write ``c)`` for it."""
_MARK_WITH_BRACKET = re.compile(rf"(?<![^\W_])(?<!\d\.){_NUMBERING}\)")
"""Not from the middle of a number: ``1.1.1…`` would be read to its end from each of its figures."""
_BORDER = re.compile(r"(?<!\\)\|")
_REPEATED_CELL = re.compile(r"(^[ \t|]*)?(?<!\\)\| *\N{DITTO MARK}(?:\\.|[^|\n])*", re.MULTILINE)
"""A cell of a row above that also covers this row; the source has it there and not here."""
_LINK = re.compile(r"\[([^\[\]]*)\]\([^()\s]*\)")
_LINK_REST = re.compile(r"\]\([^()\s]*\)")
"""What is left of a link that begins before the quotation."""
_LINK_BEGUN = re.compile(r"\[(?!\^)([^\[\]]*)(?:\](?:\([^()\s]*)?)?\Z")
"""A link that ends behind the quotation."""
_SYNTAX = re.compile(r"\\([!-/:-@\[-`{-~])|\*+|<br>")

_MARKUP = re.compile(r"[\[>|]")
"""A sign that the quotation is a copy of the Markdown."""

_WORD = re.compile(r"[^\W_]")
_CUT = re.compile(
    r"""[^\W_][-/]\0[^\W_]|[^\W_]\0[-/][^\W_]               # ikke-|økonomisk, § 5|-12, km|/t
       |-\0\d|[%.)\]]\0-\d                                  # -|5 °C, 5 %|-10 %
       |\d[.,:_]\0\d|\d\0[.,:_]\d                           # 2,|5
       |\0\^|\^\0                                           # 10|^{9}
       |(?<!\d)\d{1,3}(?:\ \0|\0\ )\d{3}(?!\d)              # 1 |500
       |\d(?:\ \0|\0\ )\d/\d                                # 8| 1/3
       |(?<![^\W_])(?<![^\W\d_]-)                           # 5| - 10, not A-60| - 60
        (?:\d{1,3}(?:[.,]\d+)?|\d{4,}(?=[\0\ ]+-[\0\ ]+(?:\d{4}|\d+\ \d)))
        (?:\0\ -\ |\ \0-\ |\ -\0\ |\ -\ \0)\d
       |-\ \0\d+(?:,\d+)?\ ?°                               # - |12 °C
    """,
    re.VERBOSE,
)
"""A word or number that goes on across the place marked by the NUL character."""

_PROVISION = rf"""(?:(?:§|kapittel|kap\.|artikkel|art\.)\ ?                 # § 5, kapittel II
    |§[^§.;:(){_SIGNS}]+(?:,|\ og|\ eller|\ til)\ )                        # §§ 5 a og 6
    (?:\d+(?:\ ?[a-z](?=-))?(?:[.-]\d+)*|[ivxlc]+)"""  # 5, 5-12, 2 A-1
_LETTER = r"(?:[a-hj-z](?!\.?[^\W_]|-[^\W\d_]{2})|(?:bis|ter|quater)(?![^\W_]))"
"""What makes another provision of a number: ``§ 5 a``; not ``§ 5 i loven``, ``§ 5 m.v.`` or
``§ 5 e-penger``."""
_ORDINAL = (
    r"(?:første|annet|andre|tredje|fjerde|femte|sjette|sjuende|syvende|åttende|niende|tiende|siste)"
)
_THE_LETTER_I = rf"""i(?=[,;:)]|\.(?![^\W_])|\Z|[{_SIGNS}]|\ gjeld(?:er)?\b
    |\ (?:og|eller|til)\ (?:ii|§|\d)|\ (?:nr\.|bokstav)[ ]
    |\ {_ORDINAL}(?:(?:,|\ og|\ eller|\ til)\ {_ORDINAL})*\ (?:ledd|punktum))"""
"""An ``i`` that is no preposition, as what follows tells: ``§ 216 i første ledd``."""
_ENDS_WITH_PROVISION = re.compile(rf"{_PROVISION}\Z", re.VERBOSE)
_GOES_ON_WITH_LETTER = re.compile(rf"\ (?:{_LETTER}|{_THE_LETTER_I})", re.VERBOSE)
_LONGEST_LIST = 500
"""``§§ 16, 18, 19, … 30 a``: the longest list of sections in the corpus has 478 characters."""

_SEAM = re.compile(
    rf"""(?<![^\W_])(?<!\d[.,])(?<!\d-\d\d-)                               # not 51-84-3
         \d{{1,3}}(?=[{_SIGNS}]\d{{3}}(?!\d))                              # 5, then 100 kroner
        |{_PROVISION}(?=[{_SIGNS}](?:{_LETTER}|i[.)]))                    # § 20, then a. Navn
    """,
    re.VERBOSE,
)
"""The last word of a line that a blank would join with the next line to something else."""

_NUMBER = r"\d{1,3}(?:[a-z]|\ [a-z](?=-))?(?:-\d{1,3})*(?:\.\d{1,2})*[a-z]?"
_MARK = rf"""(?:{_NUMBER}(?:\ [a-f])?                                     # 4-20, 2 A-1, 2.1, 5 a
    |(?=[\da-z\ ]+-){_NUMBER}\ [a-z]                                      # 5-12 h
    |[a-hj-z]|i(?=[.)])                                                   # b, i)
    |(?!ca)(?:[æøå]|[^\W\d_]a|a[^\W\d_]|(?P<twin>[^\W\d_])(?P=twin))(?=[.)])  # å), ba), ab), bb)
    |(?=[ivxl]{{2}})(?:xl|l?x{{0,3}})(?:ix|iv|v?i{{0,3}}))"""  # ii, xiv
"""What a section or an item can have for its number; not a year, ``1 500``, ``2,5``, ``2.000``
or ``5 m``."""
_OF_AMOUNTS = "%‰°€£$+±<>≤≥="
_BEFORE = rf"(?:[^\w{_OF_AMOUNTS}-]|-(?!\d))*"
_BEHIND = rf"(?!,-)[^\w{_OF_AMOUNTS}]*"
"""The brackets of ``(2)`` and the border of ``| 5 |``; but the sign of ``5 %``, ``> 5``, ``-5``
and ``500,-`` belongs to an amount."""
_ONLY_A_MARK = re.compile(rf"{_BEFORE}(?:{_MARK}|§\ ?{_NUMBER}\ [a-z]){_BEHIND}", re.VERBOSE)
_NAMED_MARK = re.compile(rf"{_BEFORE}[^\W\d_]+\.?\ {_MARK}[.)]+", re.VERBOSE)
"""``gruppe 5.``, ``(tabell c)``"""
_OF_A_REFERENCE = re.compile(
    rf"""{_BEFORE}(?:(?P<mark>{_MARK}|[a-z]-\d+|{_ORDINAL})                # 3, A-1, første
        |(?P<kind>nr|bokstav|litra|ledd|punktum|punkt|pkt|kapittel|kap|artikkel|art|avsnitt|del
            |vedlegg)
        |[^\W\d_]+-|[\w-]*(?:l\.|(?:lov|forskrift|forordning|avtale)(?:en|n|a)?s?)
    )?{_BEHIND}""",
    re.VERBOSE,
)
"""A word of ``plan- og bygningsloven § 2 A-1 første ledd nr. 3``."""
_NEXT_WORD = re.compile(r" (?:(?:og|eller|til) )?")
_LINE_BEGINS = re.compile(rf"(?:\A|[{_SIGNS}])\W*\Z")
_LINE_ENDS = re.compile(rf"\W*(?:\Z|[{_SIGNS}])")
_LONGEST_MARK = 40
"""More characters than any mark has with the signs around it."""

_NOT_FOUND = (
    "quote not found in § {section_id} of {slug!r} after case, "
    "whitespace and typographic-punctuation normalization. The quote "
    "may be from a different section, paraphrased rather than "
    "verbatim, or hallucinated. "
)
_CUT_SHORT = (
    "the quote stands in § {section_id} of {slug!r} only with a word or number cut "
    "short at its start or end, and a piece can say something else ('skyldig' for "
    "'uskyldig', 'og' for 'og/eller', '500' for '1 500'). Quote whole words and numbers. "
)
_TWO_ROWS = (
    "the quote begins inside one table row of § {section_id} of {slug!r} and goes on into "
    "another, so it can join cells that do not belong together. Quote whole rows, or cells "
    "of one row. "
)
_ONE_LINE = (
    "the quote writes two lines or cells of § {section_id} of {slug!r} as one, and that can "
    "change a number ('5' and '100 kroner' become '5 100 kroner') or a reference ('§ 20' and "
    "the item 'a.' become '§ 20 a', 'jf. § 20.' and 'Styret avgjør' become '§ 20. Styret "
    "avgjør'). Keep the line break or the border, or quote them one at a time. "
)
_A_MARK = (
    "the quote is a number or a letter alone, and that can be the number of a section or of "
    "an item. Quote the words that go with it. "
)
_LOOK = "Call get_section({slug!r}, {section_id!r}) to read the actual text."

_MOST_LOOKS = 1_000_000
"""Pieces of a quotation times places where its longest piece stands. Only a text that says
one short thing thousands of times gets near, and that one is not looked through to its end."""


def quote_refusal(quote: str, section: Mapping[str, Any], fold: Callable[[str], str]) -> str | None:
    """Why ``quote`` is not confirmed in this section, or ``None`` when it stands there.

    ``fold`` brings case, white space and typography into one form.
    """
    as_read = _as_read(_LINK_BEGUN.sub(r"\1", quote.strip()))
    forms = [_comparable(text, fold).strip(_SIGNS) for text in (quote, as_read)]
    if not _WORD.search(forms[1]):
        return "quote has no word or number to compare"
    whole = _without_signs(f"{section['heading']}\n\n{section['body']}")
    fault = _fault(forms, (_comparable(reading, fold) for reading, _ in groupby(_readings(whole))))
    if fault is None and _ONLY_A_MARK.fullmatch(forms[1]):
        fault = _A_MARK
    if fault == _NOT_FOUND and _MARKUP.search(quote):
        fault = _fault(forms, [_comparable(_with_row_signs(whole), fold)])
    if fault is None:
        return None
    return f"{fault}{_LOOK}".format(slug=section["slug"], section_id=section["section_id"])


def _fault(forms: Iterable[str], readings: Iterable[str]) -> str | None:
    """Why no form of the quotation counts in any reading, or ``None`` when one does."""
    fault = _NOT_FOUND
    for reading in readings:
        text = _without_signs(reading)
        for form in dict.fromkeys(forms):
            for at in _places(_without_signs(form), text, reading):
                found = _fault_at(reading, at, form)
                if found is None:
                    return None
                fault = found
    return fault


def _places(words: str, text: str, reading: str) -> Iterator[int]:
    """Where ``words`` stand in ``text``, which is ``reading`` without its signs. A ``c)`` in
    them may be the ``c.`` that begins a line, each mark by itself: many write
    ``1. Unntatt er: a) fisk``."""
    if len(words) > len(text):
        return
    brackets = [mark.end() - 1 for mark in _MARK_WITH_BRACKET.finditer(words)]
    pieces = [(before + 1, end) for before, end in pairwise([-1, *brackets, len(words)])]
    begin, end = max(pieces, key=lambda piece: piece[1] - piece[0])
    marked = reading
    for _ in range(2 if brackets else 0):  # a line can begin with two marks: 1. a. fisk
        marked = _DOTTED_MARK.sub(r"\1)", marked)
    for found in islice(_finds(words[begin:end], text), _MOST_LOOKS // len(pieces)):
        at = found - begin
        if (
            at >= 0
            and all(text.startswith(words[a:b], at + a) for a, b in pieces)
            and all(marked[at + bracket] == ")" for bracket in brackets)
        ):
            yield at


def _finds(piece: str, text: str) -> Iterator[int]:
    at = text.find(piece)
    while at >= 0:
        yield at
        at = text.find(piece, at + 1)


def _fault_at(reading: str, at: int, quoted: str) -> str | None:
    """What is wrong with ``quoted`` at this place, ``None`` when nothing is."""
    end = at + len(quoted)
    if _is_cut(reading, at) or _is_cut(reading, end):
        return _CUT_SHORT
    if _joins_rows(reading, at, end):
        return _TWO_ROWS
    return _ONE_LINE if _joins_lines(reading, at, quoted) else None


def _is_cut(text: str, at: int) -> bool:
    before, after = text[max(at - 12, 0) : at], text[at : at + 12]
    if before[-1:].isalnum() and after[:1].isalnum():  # u|skyldig
        return True
    if _GOES_ON_WITH_LETTER.match(text, at):  # § 5| a
        return _ENDS_WITH_PROVISION.search(text, max(at - _LONGEST_LIST, 0), at) is not None
    return _CUT.search(f"{before}\0{after}") is not None


def _joins_rows(reading: str, at: int, end: int) -> bool:
    """Whether the quotation begins inside one row of a table and goes on into another.

    It may end with a whole row, because that row tells what its values belong to. A row of
    one cell does not: it is often the heading of the rows below. And running text in one
    column goes on from row to row. A row whose first cell stands in a row above is whole
    only with that cell, or beside others of the same cell, as the page shows them.
    """
    next_row = _ROW_SIGN.search(reading, at, end)
    if next_row is None or _TABLE_END in reading[at:end]:
        return False
    first = reading.rfind(_ROW, 0, at) + 1
    before = reading[first:at]
    if not first or _TABLE_END in before or not before.strip(_CELL_ENDS):
        return False
    behind = reading[end : next(_ROW_SIGN.finditer(reading, end)).start()]
    last = reading.rfind(_ROW, at, end) + 1
    if last:
        whole = _has_cells(reading[last:end])
    else:  # rows of one shared cell
        whole = not reading[reading.rfind(_SHARED, 0, at) + 1 : at].strip(_CELL_ENDS)
    ends_with_a_row = whole and not behind.strip(_CELL_ENDS)
    return _has_cells(reading[first : next_row.start()]) and not ends_with_a_row


def _has_cells(row: str) -> bool:
    """Whether more than one cell of a row has something in it."""
    return any(border in row.strip(_CELL_ENDS) for border in f"|{_CELL}")


def _joins_lines(reading: str, at: int, quoted: str) -> bool:
    """Whether a blank in ``quoted`` makes one number, or another provision, of two lines or
    cells, or puts the mark or the reference of one beside the words of the other."""
    end = at + len(quoted)
    signs = (sign.start() for sign in _SIGN.finditer(reading, at, end))
    line_end = next((place for place in signs if quoted[place - at] == " "), None)
    if line_end is None:
        return False
    seams = _seams(reading)
    inside = seams[bisect_left(seams, at) : bisect_left(seams, end)]
    if any(quoted[place - at] == " " for place in inside):
        return True
    return _begins_with_a_mark(reading, at, line_end) or _ends_with_a_mark(reading, at, quoted)


@lru_cache(maxsize=1)
def _seams(reading: str) -> list[int]:
    """The line ends, in order, where a blank would make one number of two lines. Asked at every
    place where the quotation stands, and a text that repeats itself has thousands of them."""
    return [seam.end() for seam in _SEAM.finditer(reading)]


def _begins_with_a_mark(reading: str, at: int, line_end: int) -> bool:
    """``3. Styret avgjør``, where ``3.`` is the end of ``jf. § 44 nr. 3.`` in the line above."""
    if _LINE_BEGINS.search(reading, at - 20, at):
        return False
    words = reading[at:line_end]
    is_a_mark = _ONLY_A_MARK.fullmatch(words) or _NAMED_MARK.fullmatch(words)
    return is_a_mark is not None or _is_a_reference(words)


def _is_a_reference(text: str) -> bool:
    """``§ 44 nr. 3.``, ``og § 8``, ``skatteloven § 5 andre ledd.``: it reads like the name of
    what comes next. ``jf. § 5.`` does not, because its first word belongs to a sentence."""
    parts = set()
    for word in _NEXT_WORD.split(f" {text}"):
        found = _OF_A_REFERENCE.fullmatch(word)
        if found is None:
            return False
        parts.add(found.lastgroup)
    return "mark" in parts and ("kind" in parts or "§" in text)


def _ends_with_a_mark(reading: str, at: int, quoted: str) -> bool:
    """``inntil 1.``, where ``1.`` is the number of the item below; not behind a closed line."""
    end = at + len(quoted)
    near = (sign.start() for sign in _SIGN.finditer(reading, max(at, end - _LONGEST_MARK), end))
    line_ends = [place for place in near if quoted[place - at] == " "]
    if not line_ends or reading[line_ends[-1] - 1] in ".,;!?" or _LINE_ENDS.match(reading, end):
        return False
    return _ONLY_A_MARK.fullmatch(reading, line_ends[-1] + 1, end) is not None


def _comparable(text: str, fold: Callable[[str], str]) -> str:
    """``text`` folded, with one sign for each end of a line, cell or row."""
    lines = _LINE_END.sub(f" {_LINE} ", _FRACTION.sub(" ", text.translate(_ALIKE)))
    folded = fold(lines).replace("\N{FRACTION SLASH}", "/")
    return _GAP.sub(_strongest_sign, folded)


def _strongest_sign(gap: re.Match[str]) -> str:
    signs = gap[0].replace(" ", "").replace(_LINE, "")
    return signs.replace(_CELL, "")[-1:] or signs[-1:] or _LINE


def _without_signs(text: str) -> str:
    for sign in _SIGNS:
        text = text.replace(sign, " ")
    return text


def _readings(markdown: str) -> Iterator[str]:
    """The ways to read the section, the usual one first."""
    for text in dict.fromkeys((markdown, _REPEATED_CELL.sub(_left_out, markdown))):
        yield _as_read(text)
        yield from (_as_one_run(text, *marks) for marks in _LEFT_OUT)


def _left_out(cell: re.Match[str]) -> str:
    """What is left of a repeated cell: nothing, or the sign that the row begins with one."""
    return "" if cell[1] is None else f"{cell[1]}{_SHARED}"


def _as_read(markdown: str) -> str:
    """What a reader sees: no link targets, note marks, line marks, emphasis or escapes."""
    return _without_inline_marks(_without_line_marks(markdown))


def _as_one_run(markdown: str, marks: re.Pattern[str], kept: str) -> str:
    """The same without the borders of table cells and the ``marks`` of a list."""
    text = marks.sub(kept, _without_line_marks(markdown))
    return _without_inline_marks(_BORDER.sub(f" {_CELL} ", text))


def _without_line_marks(markdown: str) -> str:
    return _with_row_signs(_LINE_MARK.sub("", _TABLE_RULE.sub("", markdown)))


def _with_row_signs(markdown: str) -> str:
    return _TABLE_ROW.sub(rf"{_ROW}\g<0>{_TABLE_END}", markdown)


def _without_inline_marks(text: str) -> str:
    text = NOTE_MARK.sub("", text)
    for _ in range(2):  # a link can stand in a link
        text = _LINK.sub(r"\1", text)
    return _SYNTAX.sub(_shown, _LINK_REST.sub("", text))


def _shown(mark: re.Match[str]) -> str:
    """What a reader sees in place of ``mark``: the star of ``5*3`` is a sign of the text."""
    if mark[0][0] != "*":
        return mark[1] or "\n"
    before = mark.string[max(mark.start() - 1, 0) : mark.start()]
    after = mark.string[mark.end() : mark.end() + 1]
    return mark[0] if before.isdecimal() and after.isdecimal() else ""
