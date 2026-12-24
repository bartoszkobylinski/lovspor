"""Keep the words of the law from being read as Markdown."""

import re

_INLINE_ESCAPE = str.maketrans(
    {
        "\\": "\\\\",
        "`": "\\`",
        "*": "\\*",
    },
)
_ORDERED_LIST_MARKER = re.compile(r"^(\d{1,9})([.)])(?=\s|$)")
# The "(" that turns a preceding "]" into an inline link destination.
_LINK_DEST_OPEN = re.compile(r"(?<=\])\(")


def escape_inline_text(text: str) -> str:
    """Escape inline Markdown specials in a raw text run so law text cannot
    turn into emphasis, a code span, a link, or a stray escape.

    Deliberately conservative: only backslash, backtick, and asterisk are
    escaped, plus the ``(`` of a ``](`` sequence. Brackets, underscores, and
    angle brackets are left verbatim — a lone bracket is literal in CommonMark,
    ``_`` inside a word is not emphasis, and escaping them would pepper legal
    citations and identifiers with backslashes for no real ambiguity.

    ``](`` is the exception, because a lone bracket being literal does not make
    the *pair* literal: it closes a link text and opens a destination. Chemical
    nomenclature writes exactly that shape —
    ``[1-(5-fluoropentyl)-1H-indol-3-yl](2,2,3,3-tetrametylsyklopropyl)metanon``
    — and a CommonMark reader then renders the parenthesised fragment as a URL
    it never displays, so the legal text becomes invisible and unquotable. Only
    the paren is escaped; the brackets stay readable in the raw file.
    """
    return _LINK_DEST_OPEN.sub(r"\\\g<0>", text.translate(_INLINE_ESCAPE))


def escape_block_leading(text: str) -> str:
    """Escape a leading block-structural token so text starting with
    ``- ``/``# ``/``> ``/``| ``/``1. `` is not reparsed as a list, heading,
    quote, or table row.

    Markdown block parsing is line-oriented, and a ``<br/>`` renders as a
    newline inside a paragraph / blockquote / list item, so the check runs
    on EVERY line — not just the first character of the block. A ``- `` on
    line two would otherwise start a list (and break out of a blockquote).
    Asterisk-led bullets are already handled by ``escape_inline_text``.
    """
    return "\n".join(escape_line_leading(line) for line in text.split("\n"))


def escape_line_leading(line: str) -> str:
    if not line:
        return line
    if line[0] in "#>|":
        return "\\" + line
    if line[0] in "-+" and (len(line) == 1 or line[1].isspace()):
        return "\\" + line
    marker = _ORDERED_LIST_MARKER.match(line)
    if marker:
        return f"{marker.group(1)}\\{marker.group(2)}{line[marker.end() :]}"
    return line
