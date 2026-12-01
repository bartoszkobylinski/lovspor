"""A global word replacement across a list of acts, read narrowly (#1097, owner ruling 2026-12-01).

``I følgende lover skal «friskolelova» erstattes med «privatskolelova», «X» med «Y» …: <acts>``
yields one ``replace_globally`` operation for the act only when the term list is in the
grammar below and the list after the colon cites the act by date and number, every entry of
it read by the citation grammar. A short title or a date without number never counts. The
replay decides at the operation's step whether the act's text allows it
(``global_apply``); whatever is not read here keeps the #1100 act-level problem.

The term list is pairs (``«X» med «Y», «X2» med «Y2» og …``) or zipped (``ordene «a» og «b»
erstattes med «c» og «d»``). Anything else between the quotes, a restriction before the first
quote (``i § 3``), text after the last one, or a repeated term is outside the grammar.
"""

import re
from hashlib import sha256
from itertools import pairwise

from lovspor.legaltime.document import Document
from lovspor.legaltime.instructions import Address, Operation
from lovspor.legaltime.silence_listing import _after_terms, is_global, refids
from lovspor.legaltime.text import ACT_CITATION

Terms = tuple[tuple[str, str], ...]

_QUOTE = re.compile(r"«([^«»]*)»")
_PREFIX = re.compile(
    r"^I\s+(?:følgende|følgjande)\s+(?:lover|lovar|lovene|lovane)\s+"
    r"(?:(?:skal|vert|blir|endres|endrast)\s+)?"
    r"(?:i\s+alle\s+(?:bestemmelser|bestemmelsene|føresegner|føresegnene)\s+)?"
    r"(?:(?:ordet|ordene|orda|uttrykket|uttrykkene|uttrykka)\s+)?$",
    re.I,
)
_LINK = re.compile(
    r"^\s*(?:(?:skal\s+)?(?:erstatt\w*|endr\w*|bytt\w*\s+ut|bytast\s+ut)\s+)?(?:med|til|av)\s*$",
    re.I,
)
_SEPARATOR = re.compile(r"^\s*(?:,|og|,\s*og)\s*$")
_ATTEMPT = re.compile(r"\blov\s+(?:av\s+)?\d", re.I)


def _gap(text: str) -> str:
    """``L`` for a link (``erstattes med``), ``S`` for a separator (``,``/``og``), else ``?``."""
    if _LINK.match(text):
        return "L"
    return "S" if _SEPARATOR.match(text) else "?"


def _paired(terms: list[str], shape: str) -> Terms | None:
    half = len(terms) // 2
    if len(terms) % 2 or not half:
        return None
    if shape == "L" + "SL" * (half - 1):
        return tuple(zip(terms[0::2], terms[1::2], strict=True))
    if shape == "S" * (half - 1) + "L" + "S" * (half - 1):
        return tuple(zip(terms[:half], terms[half:], strict=True))
    return None


def read_terms(head: str) -> Terms | None:
    """The (old, new) pairs of the text before the list; None outside the grammar."""
    quotes = list(_QUOTE.finditer(head))
    if not quotes or re.search("[«»]", _QUOTE.sub("", head)):
        return None
    if not _PREFIX.match(head[: quotes[0].start()]) or head[quotes[-1].end() :].strip():
        return None
    gaps = (head[a.end() : b.start()] for a, b in pairwise(quotes))
    pairs = _paired([q.group(1) for q in quotes], "".join(_gap(g) for g in gaps))
    if pairs is None or len({old for old, _ in pairs}) != len(pairs):
        return None
    return None if any(not old.strip() for old, _ in pairs) else pairs


def lists_act(listing: str, act: str) -> bool:
    """Every entry of the list is a readable citation, and one cites ``act`` with its number."""
    attempts = len(_ATTEMPT.findall(listing))
    read = len(list(ACT_CITATION.finditer(listing)))
    return 0 < attempts == read and act in refids(listing)


def _operation(document: Document, at: tuple[int, int], act: str) -> Operation | None:
    part = document.parts[at[0]]
    text = part.nodes[at[1]].text
    listing = _after_terms(text)
    if not listing or not lists_act(listing, act):
        return None
    head = text[: len(text) - len(listing) - 1]
    terms = read_terms(head)
    if terms is None:
        return None
    return Operation(
        id=f"{document.header.refid}#{at[0]}:{part.label}:{at[1]}.global",
        kind="replace_globally", act=act, address=Address(), instruction=head, part=part.label,
        terms=terms, quote_sha256=sha256(text.encode("utf-8")).hexdigest(),
    )  # fmt: skip


def global_operations(document: Document, act: str) -> tuple[Operation, ...]:
    """One ``replace_globally`` operation per global replacement read for ``act``."""
    found = (
        _operation(document, (p, i), act)
        for p, part in enumerate(document.parts)
        for i, node in enumerate(part.nodes)
        if is_global(node.text)
    )
    return tuple(op for op in found if op is not None)
