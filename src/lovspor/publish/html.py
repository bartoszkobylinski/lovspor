"""Corpus Markdown to inert HTML (ADR-0013 Decision 2).

The publication layer preserves text; it must never become an execution
channel. Every character of corpus text passes through :func:`html.escape`
before any markup is assembled, so raw HTML-like material in a body
renders as visible text. The only ``<a>`` elements are those whose ref
target the resolver maps to an emitted canonical URL — and even then the
resulting href must be a site-relative path, so a lying resolver cannot
smuggle in a scheme.

The grammar handled is the closed body grammar of the corpus renderer:
headings, paragraphs, lists with whatever is indented under their items, pipe
tables, blockquotes, ``**``/``*`` emphasis and ``[text](target)`` links.
Anything else is a paragraph. A standard Markdown reader is not used because
it leaves the stars of ``lakto-*N-*tetraose`` standing; ``publish-check``
compares every page with its Markdown instead (:mod:`lovspor.publish.shown`).
"""

import html
import re
from collections.abc import Callable

from lovspor.headings import parse_section_heading
from lovspor.publish.inventory import PublishError, normalise_pid

LinkResolver = Callable[[str], str | None]
"""Maps a body link target (e.g. ``lov/2024-12-20-96/§3``) to a canonical
site path, or ``None`` when nothing emitted answers to it."""

_HEADING = re.compile(r"^(#{1,6}) (.+?)\s*$")
_ITEM = re.compile(r"^(?:-|(\d+)\.)(?: +|$)")
_QUOTE_MARK = re.compile(r"^> ?")
_LONE_PARAGRAPH = re.compile(r"^<p>(.*?)</p>", re.DOTALL)
_LINK = re.compile(r"\[((?:[^\[\]]|\[[^\[\]]*\])*)\]\(([^)]+)\)")
_STRONG_EM = re.compile(r"\*\*\*(.+?)\*\*\*", re.DOTALL)
_STRONG = re.compile(r"\*\*(.+?)\*\*", re.DOTALL)
_EMPHASIS = re.compile(r"\*(.+?)\*", re.DOTALL)
_TABLE_RULE = re.compile(r"^\|(?: *:?-+:? *\|)+ *$")
_CELL_BOUNDARY = re.compile(r"(?<!\\)\|")
_ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")
_PLACEHOLDER = re.compile("\x00(\\d+)\x00")
_LINK_PLACEHOLDER = re.compile("\x01(\\d+)\x01")


def render_body_html(
    lines: list[str],
    resolve: LinkResolver,
    suppressed_anchor_pids: frozenset[str] = frozenset(),
) -> str:
    """Render body lines to HTML blocks joined by newlines.

    ``suppressed_anchor_pids`` carries the document's duplicate pids
    (``DocumentPlan.duplicate_pids``): a section heading whose normalised
    pid is in the set renders without an ``id`` attribute, because a
    duplicated anchor is invalid HTML and would misdirect citations
    (ADR-0013 Decision 1) — the pid's identity is ambiguous, so no anchor
    may claim it.
    """
    blocks: list[str] = []
    index = 0
    # A for-range bound instead of an open while: every iteration consumes
    # at least one line, so len(lines) steps always suffice — a defect (or
    # a mutant) that stops progress produces wrong output or trips the
    # guard below instead of hanging the whole publish run.
    for _ in range(len(lines)):
        if index >= len(lines):
            break
        if not lines[index].strip():
            index += 1
            continue
        block, next_index = _render_block(
            lines,
            index,
            resolve,
            suppressed_anchor_pids,
        )
        if next_index <= index:
            raise PublishError(
                f"renderer stalled at line {index}: {lines[index]!r}",
            )
        index = next_index
        blocks.append(block)
    return "\n".join(blocks)


def _render_block(
    lines: list[str],
    index: int,
    resolve: LinkResolver,
    suppressed_anchor_pids: frozenset[str] = frozenset(),
) -> tuple[str, int]:
    """Render the block starting at ``index``; return (html, next index)."""
    line = lines[index]
    if _HEADING.match(line):
        return _render_heading(line, resolve, suppressed_anchor_pids), index + 1
    if line.startswith("|"):
        return _render_table(lines, index, resolve)
    if _ITEM.match(line):
        return _render_list(lines, index, resolve, suppressed_anchor_pids)
    if line.startswith(">"):
        return _render_blockquote(lines, index, resolve, suppressed_anchor_pids)
    return _render_paragraph(lines, index, resolve)


def _render_heading(
    line: str,
    resolve: LinkResolver,
    suppressed_anchor_pids: frozenset[str],
) -> str:
    match = _HEADING.match(line)
    assert match is not None  # noqa: S101 — guarded by caller
    level = len(match.group(1))
    text = _inline(match.group(2), resolve)
    section = parse_section_heading(line)
    if section is not None:
        pid = normalise_pid(section[0])
        if pid not in suppressed_anchor_pids:
            return f'<h{level} id="paragraf-{pid}">{text}</h{level}>'
    return f"<h{level}>{text}</h{level}>"


def _render_paragraph(
    lines: list[str],
    index: int,
    resolve: LinkResolver,
) -> tuple[str, int]:
    """Consecutive non-blank, non-structural lines form one paragraph."""
    collected: list[str] = []
    for line in lines[index:]:
        if not line.strip() or _is_structural(line):
            break
        collected.append(line)
    text = _inline("\n".join(collected), resolve)
    return f"<p>{text}</p>", index + len(collected)


def _is_structural(line: str) -> bool:
    return bool(
        _HEADING.match(line) or line.startswith(("|", ">")) or _ITEM.match(line),
    )


def _render_list(
    lines: list[str],
    index: int,
    resolve: LinkResolver,
    suppressed_anchor_pids: frozenset[str],
) -> tuple[str, int]:
    """The items from ``index`` on that make one list. A number out of turn begins a new
    one: HTML counts the items itself, and the number is what the law is cited by."""
    first = _item_number(lines[index])
    items: list[str] = []
    end = index
    for start in range(index, len(lines)):
        if start < end or not lines[start].strip():
            continue
        expected = None if first is None else first + len(items)
        if not _ITEM.match(lines[start]) or _item_number(lines[start]) != expected:
            break
        content, end = _item_content(lines, start)
        inner = render_body_html(content, resolve, suppressed_anchor_pids)
        items.append(f"<li>{_LONE_PARAGRAPH.sub(r'\1', inner)}</li>")
    return _list_html(first, items), end


def _item_number(line: str) -> int | None:
    match = _ITEM.match(line)
    return int(match[1]) if match and match[1] else None


def _item_content(lines: list[str], index: int) -> tuple[list[str], int]:
    """The lines of one item without its mark and indentation, and where the item ends."""
    mark = _ITEM.match(lines[index])
    assert mark is not None  # noqa: S101 — guarded by caller
    width = mark.end() if lines[index][mark.end() :] else len(mark[0].rstrip()) + 1
    indent = " " * width
    end = index + 1
    for at in range(index + 1, len(lines)):
        if lines[at].startswith(indent):
            end = at + 1
        elif lines[at].strip():
            break
    rest = [line.removeprefix(indent) for line in lines[index + 1 : end]]
    return [lines[index][mark.end() :], *rest], end


def _list_html(first: int | None, items: list[str]) -> str:
    body = "\n".join(items)
    if first is None:
        return f"<ul>\n{body}\n</ul>"
    start = "" if first == 1 else f' start="{first}"'
    return f"<ol{start}>\n{body}\n</ol>"


def _render_blockquote(
    lines: list[str],
    index: int,
    resolve: LinkResolver,
    suppressed_anchor_pids: frozenset[str],
) -> tuple[str, int]:
    quoted: list[str] = []
    for line in lines[index:]:
        if not _continues_quote(line, quoted):
            break
        quoted.append(_QUOTE_MARK.sub("", line).rstrip())
    # The suppression set must survive the recursion: a section heading
    # quoted inside a blockquote is still an anchor claim on the page.
    inner = render_body_html(quoted, resolve, suppressed_anchor_pids)
    return f"<blockquote>{inner}</blockquote>", index + len(quoted)


def _continues_quote(line: str, quoted: list[str]) -> bool:
    """A ``>`` line always; a bare line only as CommonMark lazy paragraph
    continuation — non-blank, non-structural, and only while a quoted
    paragraph is open (the last quoted line is non-blank; a quoted blank
    ``>`` closes it). The corpus writes this shape (22 cases: change notes
    and the translated-act preambles), and dropping the continuation would
    leak quoted text out of its quote."""
    if line.startswith(">"):
        return True
    paragraph_open = bool(quoted) and bool(quoted[-1].strip())
    return paragraph_open and bool(line.strip()) and not _is_structural(line)


def _render_table(
    lines: list[str],
    index: int,
    resolve: LinkResolver,
) -> tuple[str, int]:
    """The rule stands under the heading; any other row of dashes is a row of the law."""
    end = index
    for line in lines[index:]:
        if not line.startswith("|"):
            break
        end += 1
    rule = next((n for n in (index + 1, index) if n < end and _TABLE_RULE.match(lines[n])), None)
    rows = [_table_cells(lines[n], resolve) for n in range(index, end) if n != rule]
    return _table_html(rows), end


def _table_cells(line: str, resolve: LinkResolver) -> list[str]:
    """Split on unescaped pipes only: ``\\|`` is cell content, not a
    boundary — the escape itself is then unwrapped by ``_inline``. A cell is one
    line of Markdown, so the renderer writes a line break in it as ``<br>``."""
    trimmed = line.strip()
    trimmed = trimmed.removeprefix("|").removesuffix("|")
    cells = _CELL_BOUNDARY.split(trimmed)
    return [_inline(cell.strip(), resolve).replace("&lt;br&gt;", "<br>") for cell in cells]


def _table_html(rows: list[list[str]]) -> str:
    """Markdown wants a heading in every table; where the law has none it is blank."""
    if not rows:
        return "<table></table>"
    cells = "".join(f"<th>{cell}</th>" for cell in rows[0])
    head = f"<thead><tr>{cells}</tr></thead>\n" if any(rows[0]) else ""
    body_rows = ["<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows[1:]]
    body = "\n".join(body_rows)
    return f"<table>\n{head}<tbody>\n{body}\n</tbody>\n</table>"


def _inline(text: str, resolve: LinkResolver) -> str:
    """Escape text, then assemble the closed set of inline elements.

    Renderer escape sequences (``1\\.``, ``\\*``, ``\\(`` — 506 corpus
    documents carry them) are stashed behind NUL placeholders first, so an
    escaped character can never open a link or emphasis; NUL itself cannot
    occur in corpus text, which comes from XML. Links are then cut out of
    the stashed text so their pieces are escaped individually — target
    resolution sees the raw target, readers see only escaped text, and an
    unresolvable link degrades to its visible text. A finished link waits
    behind a placeholder of its own, so that emphasis may run across it.
    """
    stashed, literals = _stash_escapes(text)
    links: list[str] = []

    def stash(match: re.Match[str]) -> str:
        label = _LINK.sub(r"\1", match.group(1))  # HTML has no link in a link
        links.append(_link_html(label, match.group(2), resolve, literals))
        return f"\x01{len(links) - 1}\x01"

    shown = _plain(_LINK.sub(stash, stashed), literals)
    return _LINK_PLACEHOLDER.sub(lambda m: links[int(m.group(1))], shown)


def _stash_escapes(text: str) -> tuple[str, list[str]]:
    """Replace ``\\<punct>`` with a placeholder; return (text, literals)."""
    literals: list[str] = []

    def stash(match: re.Match[str]) -> str:
        literals.append(match.group(1))
        return f"\x00{len(literals) - 1}\x00"

    return _ESCAPE.sub(stash, text), literals


def _plain(text: str, literals: list[str]) -> str:
    escaped = html.escape(text, quote=True)
    # Triple stars first: letting ** and * match independently interleaves
    # their tags (<strong><em>x</strong></em>) — mal-nested HTML.
    escaped = _STRONG_EM.sub(r"<strong><em>\1</em></strong>", escaped)
    escaped = _STRONG.sub(r"<strong>\1</strong>", escaped)
    escaped = _EMPHASIS.sub(r"<em>\1</em>", escaped)
    return _PLACEHOLDER.sub(
        lambda m: html.escape(literals[int(m.group(1))], quote=True),
        escaped,
    )


_SEGMENT = r"[a-z0-9æøåü]+(?:-[a-z0-9æøåü]+)*"
"""One canonical path segment — the same hyphen-joined-groups grammar the
inventory enforces for slugs, so the two layers cannot drift apart."""

_CANONICAL_HREF = re.compile(
    rf"/(?:lov|forskrift)/{_SEGMENT}/(?:paragraf/{_SEGMENT}/)?",
)
"""Every internal href the site can legitimately emit: a document page or
a provision page, exactly as the URL grammar defines them."""


def _is_site_relative(path: str) -> bool:
    """Whitelist, not blacklist: an href is either one of the two
    canonical page shapes or it does not render as a link at all.

    The refused universe needs no enumeration this way — protocol-relative
    ``//host``, backslash spellings, dot segments, schemes, queries and
    every future variant fail the fullmatch together.
    """
    return _CANONICAL_HREF.fullmatch(path) is not None


def _link_html(
    label: str,
    target: str,
    resolve: LinkResolver,
    literals: list[str],
) -> str:
    """An ``<a>`` only for a resolved, site-relative target; text otherwise.

    The path check is a second, independent gate: even a resolver that
    returns an absolute URL or a scheme cannot produce an href — the closed
    policy admits site-relative canonical paths and nothing else.
    """
    resolved = resolve(target)
    if resolved is None or not _is_site_relative(resolved):
        return _plain(label, literals)
    href = html.escape(resolved, quote=True)
    return f'<a href="{href}">{_plain(label, literals)}</a>'
