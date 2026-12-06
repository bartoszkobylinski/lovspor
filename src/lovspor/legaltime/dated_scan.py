"""#1134 R2 (#1169, #1173, #1178): the fail-closed scan of a windowed law, as an allow-list.

Detection only: a finding can refuse an approved identity, never grant one, and nothing here
normalises a name toward a grant. ``member_text`` reads every text a member's bytes carry
(text and tails at any depth, notes, inserted provisions, every attribute value, comments and
processing instructions, unresolved entities) in four views: pieces joined by a space, pieces
joined by nothing (a word split by an inline element), the attribute values, and the comments
and processing instructions. Invisible characters are kept: a shape split by one is no shape
(so it refuses), and the name candidates read through them. A member that cannot be read is a
finding.

``contradictions_in`` first finds every candidate that may refer to the act, over-matching on
purpose: any year of the act's date ("1981", "81") with its month ("mai", "05", "5") just
before it, any ISO identifier of the act's date (LOV-/lov/1981-05-22, 19810522), any word of
the approved name's stem (hyphenated or split by an invisible character), and the act's
abbreviations. A candidate is harmless only inside an exact, closed shape from ``HARMLESS``,
the list read from the 2026-12-01 pins (census of #1178): every other candidate refuses, with
its view and a digest of its text. An act with no shapes has none harmless.
"""

import hashlib
import re
from collections.abc import Iterator

from lxml import etree

from lovspor.legaltime.text import MONTHS, collapse

# The shared hardening (no entities resolved, no network, bounded tree), but comments kept:
# this scan reads everything a member carries, an editor's comment included.
_PARSER = etree.XMLParser(
    resolve_entities=False, no_network=True, huge_tree=False, remove_blank_text=False,
    remove_comments=False,
)  # fmt: skip
_BREAK = " \u2029 "  # between views
_JOINED = 1  # the view whose pieces are joined by nothing
_ENTITY = "unresolved entity "
_UNREADABLE = "unreadable member"
_ACT = re.compile(r"lov/(\d{4})-(\d{2})-(\d{2})-(\d+)")
_HYPHEN = "(?:[-\u2010\u2011\u00ad\u200b\u200c\u200d\u2060\ufeff]\\s?)?"
_N = r"22\. mai 1981 nr\. 25 om rettergangsmåten i straffesaker"
_SECTION = (
    r"§ \d+(?: ?[a-z])?(?: (?:første|annet|tredje|fjerde|femte|sjette|sjuende|åttende|niende"
    r"|tiende|nytt \w+) ledd)?(?: bokstav [a-z])?(?: (?:første|annet|tredje|nytt) punktum)?"
)
_ISO_ITEM = r"lov/\d{4}-\d{2}-\d{2}-\d+"
# The closed list of harmless shapes, per act, each read from the window's pinned laws
# (lti/2020/nl-20200424-033, -065, -084, nl-20201204-135): no other shape is harmless.
HARMLESS: dict[str, tuple[str, ...]] = {
    "lov/1981-05-22-25": (
        # "Endringer i følgende lover" entry: 033, 065, 084, 135
        rf"Lov {_N} \(Straffeprosessloven\)\.\s?(?=Lov \d)",
        # part intro, with or without the short title: 033 part I, 065 and 135 part I
        rf"I lov {_N} (?:\(straffeprosessloven\) )?gjøres følgende endringer:",
        # single-section intro: 084 part II
        rf"I lov {_N} skal {_SECTION} lyde:",
        # repeal of an amending law's part: 033 part III
        rf"i del [IVXL]+ om endringer i lov {_N} følgende:",
        # another act of that day, cited with one number that is not 25
        r"[Ll]ov 22\. mai 1981 nr\. (?!25(?!\d))\d+(?!\d)(?![,\u2013-]| og| nr)",
        # the header's "Endrer" list of amended acts
        rf"Endrer\s?(?:{_ISO_ITEM}\s?)*lov/1981-05-22-25(?:\s?{_ISO_ITEM})*\s?Rettsområde",
    ),
}
ABBREVIATIONS: dict[str, tuple[str, ...]] = {"lov/1981-05-22-25": ("strpl",)}


def member_text(body: bytes) -> str:
    """Every text the member's bytes carry, in four views, and its unresolved entities."""
    try:
        root = etree.fromstring(body, parser=_PARSER)
    except etree.XMLSyntaxError:
        return _UNREADABLE  # never skipped: the scan reports it
    pieces = [str(piece) for piece in root.itertext()]
    attributes = [str(v) for e in root.iter() if isinstance(e.tag, str) for v in e.attrib.values()]
    asides = [str(e.text or "") for e in root.iter(etree.Comment, etree.ProcessingInstruction)]
    views = (" ".join(pieces), "".join(pieces), " ".join(attributes), " ".join(asides))
    text = _BREAK.join(collapse(view) for view in views)
    return text + "".join(f"{_BREAK}{_ENTITY}{e.text}" for e in root.iter(etree.Entity))


def contradictions_in(text: str, act: str, name: str) -> list[tuple[str, str]]:
    """(claim, digest of the surrounding text) for every candidate outside a harmless shape,
    and every unresolved entity or unreadable member; deduplicated."""
    found: set[tuple[str, str]] = set()
    for index, view in enumerate(text.split(_BREAK)):
        spans = _harmless_spans(view, act)
        for kind, match in _candidates(view, act, name, index == _JOINED):
            if not _covered(match, spans, name, index == _JOINED):
                found.add((f"{kind}: {match.group(0)}", _digest(view, match.start())))
        found |= {(claim, _digest(view, at)) for claim, at in _markers(view)}
    return sorted(found)


def _digest(text: str, at: int) -> str:
    return hashlib.sha256(text[max(at - 120, 0) : at + 240].encode()).hexdigest()


def _markers(view: str) -> list[tuple[str, int]]:
    found = [(m.group(0).strip(), m.start()) for m in re.finditer(rf"{_ENTITY}\S+", view)]
    return found + ([(_UNREADABLE, 0)] if view == _UNREADABLE else [])


def _harmless_spans(view: str, act: str) -> list[tuple[int, int]]:
    return [m.span() for shape in HARMLESS.get(act, ()) for m in re.finditer(shape, view)]


def _covered(match: re.Match[str], spans: list[tuple[int, int]], name: str, joined: bool) -> bool:
    """Inside a harmless shape; or the approved name itself, a whole word, or in the joined
    view the name run into the next text (the spaced view reads that text apart)."""
    if any(start <= match.start() and match.end() <= end for start, end in spans):
        return True
    word = match.group(0).lower()
    return word == name or (joined and word.startswith(name))


def _candidates(
    view: str, act: str, name: str, joined: bool
) -> Iterator[tuple[str, re.Match[str]]]:
    """Every place that may refer to the act; over-matching is intended."""
    for kind, pattern in _patterns(act, name, joined):
        for match in pattern.finditer(view):
            if kind != "date" or _month_before(view, match.start(), act):
                yield kind, match


def _patterns(act: str, name: str, joined: bool) -> list[tuple[str, re.Pattern[str]]]:
    match = _ACT.fullmatch(act)
    if match is None:
        return []
    year, month, day, _ = match.groups()
    stem = name.removesuffix("loven") + "l" if name.endswith("loven") else name
    start = "" if joined else r"\b"
    words = [rf"\b{re.escape(a)}\b" for a in ABBREVIATIONS.get(act, ())]
    return [
        ("date", re.compile(rf"(?<!\d)(?:{year}|{year[2:]})(?!\d)")),
        ("identifier", re.compile(rf"{year}-0?{int(month)}-0?{int(day)}|{year}{month}{day}")),
        ("name", re.compile(start + _HYPHEN.join(re.escape(c) for c in stem) + r"\w*", re.I)),
        *(("abbreviation", re.compile(w, re.I)) for w in words),
    ]


def _month_before(view: str, at: int, act: str) -> bool:
    """The act's month ("mai", "05", "5") within the 25 characters before a year."""
    month = int(act.split("-")[1])
    spelled = next(word for word, value in MONTHS.items() if value == month)
    before = view[max(at - 25, 0) : at]
    return re.search(rf"(?i:{spelled})|(?<!\d)0?{month}(?!\d)", before) is not None
