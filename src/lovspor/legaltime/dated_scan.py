"""#1134 R2 (#1169, #1173, #1178, #1179): the scan of a windowed law, second to the manifest.

The window manifest (``dated_window``) is the primary check: the grant stands only if the
window's pinned members are exactly the reviewed ones, byte for byte. This scan is the second
layer, and fails closed by itself. It reads the window's laws only; the window's regulations
are pinned by their bytes in the manifest and not scanned (#1180, see ``dated_window``).
Detection only: a finding can refuse an approved identity, never grant one, and nothing here
normalises a name toward a grant.

``member_text`` reads every text a member's bytes carry (text and tails at any depth, notes,
inserted provisions, every attribute value, comments and processing instructions inside and
outside the root, unresolved entities) in four views: pieces joined by a space, pieces joined
by nothing (a word split by an inline element), the attribute values, and the comments and
processing instructions. Invisible characters are kept: a shape split by one is no shape. A
member that cannot be read is a finding.

``contradictions_in`` finds every candidate that may refer to the act, over-matching on
purpose: the act's year anywhere, its short year with the month just before it, "nr. 25",
"25/1981", any identifier of its date (1981-05-22, 1981/05/22, 1981.05.22, 19810522), any word
of the approved name's stem (hyphenated or invisibly split), and the act's own extra candidates
(its long title's stem, its abbreviations). A candidate is harmless only wholly inside an
exact, closed shape of ``HARMLESS``, read from the 2026-12-01 pins (census of #1178, #1179);
a free slot in a shape never admits a candidate. Every other candidate refuses, with its view
and a digest of its text. An act with no shapes has none harmless.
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
_HYPHEN = "(?:[-\u2010\u2011\u00ad\u200b\u200c\u200d\u2060\ufeff]\\s?|\\s)?"
_MONTHS = "|".join(sorted(MONTHS, key=len, reverse=True))
_N = r"22\. mai 1981 nr\. 25 om rettergangsmåten i straffesaker"
_ORDINAL = (
    r"(?:første|annet|andre|tredje|fjerde|femte|sjette|sjuende|syvende|åttende|niende|tiende)"
)
_SECTION = (
    rf"§ \d+(?: ?[a-z])?(?: (?:{_ORDINAL}|nytt {_ORDINAL}) ledd)?(?: bokstav [a-z])?"
    rf"(?: (?:{_ORDINAL}|nytt) punktum)?"
)
_FREE = r"(?:(?!straffeprosessl|strp?r?l|rett[ae]rgang|\d)[\w-])+"  # a slot no candidate enters
_ISO_ITEM = r"lov/\d{4}-\d{2}-\d{2}-\d+"
# The closed list of harmless shapes, per act, each read from the window's pinned laws: no
# other shape is harmless (the census lists where each occurs).
HARMLESS: dict[str, tuple[str, ...]] = {
    "lov/1981-05-22-25": (
        # "Endringer i følgende lover" entry: 033, 065, 084, 135
        rf"Lov {_N} \(Straffeprosessloven\)\.\s?(?=Lov \d)",
        # part intro, with or without the short title: 033, 065 and 135 part I
        rf"I lov {_N} (?:\(straffeprosessloven\) )?gjøres følgende endringer:",
        # single-section intro: 084 part II
        rf"I lov {_N} skal {_SECTION} lyde:",
        # repeal of an amending law's part: 033 part III
        rf"i del [IVXL]+ om endringer i lov {_N} følgende:",
        # another act of that day, one number that is not 25, its long title next
        r"[Ll]ov 22\. mai 1981 nr\. (?!0*25(?!\d))\d+(?!\d)(?= om )",
        # another act by its full date and number, its long title next: 031, 072, 093, 128
        rf"[Ll]ov (?!22\. mai 1981 )\d{{1,2}}\. (?:{_MONTHS}) \d{{4}} nr\. \d+(?!\d)(?= om )",
        # the header's "Endrer" list with this act: 033, 065, 084, 135
        rf"Endrer\s?(?:{_ISO_ITEM}\s?)*lov/1981-05-22-25(?:\s?{_ISO_ITEM})*\s?Rettsområde",
        # another act's identifier: 031, 072, 093 (headers)
        r"(?:LOV|lov)[-/](?!1981-0?5-0?22(?!\d))\d{4}-\d{2}-\d{2}-\d+(?!\d)",
        # the approved name before a section or a chapter: 033, 042, 047, 077, 082, 097
        r"[Ss]traffeprosessloven (?:§§? \d+|kapittel \d+)",
        # the legal-area path of a header: 033, 065, 082, 084, 047, 135
        r"Straffeprosess/straffeprosessloven",
        # a law's title or short title naming the act: 033, 084
        rf"(?:Lov om endringer i|Endringslov til) (?:{_FREE} og )*straffeprosessloven"
        rf"(?: og {_FREE})?(?: mv\.)?",
        # exact pinned text: 033 (list and part III), 047, 038, 067 (list and part VI)
        r"[Ll]ov 21\. juni 2013 nr\. 86 om endringer i straffeprosessloven mv\.",
        r"i saker etter straffeprosessloven anses undertegnet",
        r"avgjørelsen var tatt under rettergang",
        r"[Ll]ov 17\. juni 2005 nr\. 90 om mekling og rettergang i sivile tvister",
    ),
}
EXTRA_CANDIDATES: dict[str, tuple[tuple[str, str], ...]] = {
    "lov/1981-05-22-25": (
        ("long title", r"rett[ae]rgang\w*"),
        ("abbreviation", r"\bstrp?r?l\b"),
        ("full-width digits", r"[\uff10-\uff19]+"),
    ),
}


def member_text(body: bytes) -> str:
    """Every text the member's bytes carry, in four views, and its unresolved entities."""
    try:
        root = etree.fromstring(body, parser=_PARSER)
    except etree.XMLSyntaxError:
        return _UNREADABLE  # never skipped: the scan reports it
    pieces = [str(piece) for piece in root.itertext()]
    attributes = [str(v) for e in root.iter() if isinstance(e.tag, str) for v in e.attrib.values()]
    views = (" ".join(pieces), "".join(pieces), " ".join(attributes), " ".join(_asides(root)))
    text = _BREAK.join(collapse(view) for view in views)
    return text + "".join(f"{_BREAK}{_ENTITY}{e.text}" for e in root.iter(etree.Entity))


def _asides(root: etree._Element) -> list[str]:
    """Comments and processing instructions, inside the root and around it."""
    around = [*root.itersiblings(preceding=True), *root.itersiblings()]
    inside = root.iter(etree.Comment, etree.ProcessingInstruction)
    return [str(e.text or "") for e in (*around, *inside)]


def contradictions_in(text: str, act: str, name: str) -> list[tuple[str, str]]:
    """(claim, digest of the surrounding text) for every candidate outside a harmless shape,
    and every unresolved entity or unreadable member; deduplicated."""
    found: set[tuple[str, str]] = set()
    for index, view in enumerate(text.split(_BREAK)):
        spans = _harmless_spans(view, act)
        for kind, match in _candidates(view, act, name, index == _JOINED):
            if not any(a <= match.start() and match.end() <= b for a, b in spans):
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


def _candidates(
    view: str, act: str, name: str, joined: bool
) -> Iterator[tuple[str, re.Match[str]]]:
    """Every place that may refer to the act; over-matching is intended."""
    for kind, pattern in _patterns(act, name, joined):
        for match in pattern.finditer(view):
            if kind != "short year" or _month_before(view, match.start(), act):
                yield kind, match


def _patterns(act: str, name: str, joined: bool) -> list[tuple[str, re.Pattern[str]]]:
    match = _ACT.fullmatch(act)
    if match is None:
        return []
    year, month, day, number = match.groups()
    m, d, n = int(month), int(day), int(number)
    sep = r"[-/.]"
    return [
        ("year", re.compile(rf"(?<!\d){year}(?!\d)")),
        ("short year", re.compile(rf"(?<!\d){year[2:]}(?!\d)")),
        ("number", re.compile(rf"\bnr\.?\s?0*{n}(?!\d)", re.I)),
        ("number/year", re.compile(rf"(?<!\d)0*{n}/{year}(?!\d)")),
        ("identifier", re.compile(rf"{year}{sep}0?{m}{sep}0?{d}(?!\d)|{year}{month}{day}")),
        ("name", _name_pattern(name, joined)),
        *((kind, re.compile(p, re.I)) for kind, p in EXTRA_CANDIDATES.get(act, ())),
    ]


def _name_pattern(name: str, joined: bool) -> re.Pattern[str]:
    """The approved name's stem, a hyphen, an invisible character or a space allowed inside
    it. In the joined view the stem may run on from the text before, and the word stops at a
    capital (the next text, run into it)."""
    stem = name.removesuffix("loven") + "l" if name.endswith("loven") else name
    body = _HYPHEN.join(re.escape(c) for c in stem)
    if joined:
        return re.compile(rf"(?i:{body})[a-zæøå]*")
    return re.compile(rf"\b(?i:{body})\w*")


def _month_before(view: str, at: int, act: str) -> bool:
    """The act's month ("mai", "05", "5") within the 25 characters before a short year."""
    month = int(act.split("-")[1])
    spelled = next(word for word, value in MONTHS.items() if value == month)
    before = view[max(at - 25, 0) : at]
    return re.search(rf"(?i:{spelled})|(?<!\d)0?{month}(?!\d)", before) is not None
