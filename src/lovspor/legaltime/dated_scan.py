"""#1134 R2 (#1169, #1173): the fail-closed scan of a windowed law for another name of the act.

Detection only: a finding can refuse an approved identity, never grant one, and nothing here
normalises a name toward a grant. ``member_text`` reads every text a member's bytes carry
(text and tails at any depth, notes, inserted provisions, every attribute value, unresolved
entities), in four views: pieces joined by a space, pieces joined by nothing (a word split by
an inline element), the attribute values, and comments and processing instructions; soft
hyphens and zero-width characters removed (and, in a text given directly, read as a hyphen).
``contradictions_in`` reports:

- every citation of the act's date (spelled "22. mai 1981", numeric "22.05.1981" and close
  variants, ISO "1981-05-22" as in LOV-1981-05-22-25 or lov/1981-05-22-25) that is not
  another act by number and is not harmless. Harmless is: this act by number with no
  name-like token before the clause ends (an instruction's colon, "… gjøres følgende
  endringer:" or "… skal § 67 lyde:", a sentence end, the next dated citation), or a
  clause whose only name-like token is the approved name. A name-like token is a parenthesis
  of any width, «», a quoted text, or a word ending like a law's short title. A date cited
  without a number and without the approved name is unclassified, and refuses;
- every word sharing the approved name's stem, hyphenated or not, that is not the approved
  name;
- every unresolved entity.
"""

import hashlib
import re
from collections.abc import Iterator

from lxml import etree

from lovspor.legaltime.text import ACT_CITATION, MONTHS, collapse

# The shared hardening (no entities resolved, no network, bounded tree), but comments kept:
# this scan reads everything a member carries, an editor's comment included.
_PARSER = etree.XMLParser(
    resolve_entities=False, no_network=True, huge_tree=False, remove_blank_text=False,
    remove_comments=False,
)  # fmt: skip
_INVISIBLE = re.compile("[\u00ad\u200b\u200c\u200d\u2060\ufeff]")
_BREAK = " \u2029 "  # between views: no clause and no citation runs across it
_ENTITY = "unresolved entity "
_ACT = re.compile(r"lov/(\d{4})-(\d{2})-(\d{2})-(\d+)")
_NR = re.compile(r"\s*nr\.?\s*(?P<number>\d+)", re.I)
_CUT = re.compile(
    r"(?i:\b(?:lyde|lyda|endring(?:er|ar|ane|ene)?|følgende|følgjande)\s*:)"
    r"|[.!?]\s+(?=[A-ZÆØÅ«])|\u2029"
)  # an instruction's colon ends the clause; a bare colon does not; a sentence end does
_ANAPHOR = re.compile(r"[.!?]\s+(Lov(?:a|en)\b[^.:;!?\u2029]*)")
_NAME_LIKE = re.compile(
    r"[(\uff08](?P<p>[^()\uff08\uff09]*)[)\uff09]|«(?P<g>[^»]*)»|\u201c(?P<c>[^\u201d]*)\u201d"
    r"|\"(?P<q>[^\"]*)\"|\b(?P<w>\w+(?:loven|lova|lovene|lovens|lovas|lovane))\b",
    re.I,
)
_ADJACENT = re.compile(
    r"\s*(?:[(\uff08][^()\uff08\uff09]*[)\uff09]|«[^»]*»|\u201c[^\u201d]*\u201d|\"[^\"]*\")"
)
_HYPHEN = "(?:[-\u2010\u2011\u00ad\u200b\u200c\u200d\u2060\ufeff]\\s?)?"
UNCLASSIFIED = "unclassified citation of "


def member_text(body: bytes) -> str:
    """Every text the member's bytes carry, in its four views, and its unresolved entities."""
    root = etree.fromstring(body, parser=_PARSER)
    pieces = [str(piece) for piece in root.itertext()]
    attributes = [str(v) for e in root.iter() if isinstance(e.tag, str) for v in e.attrib.values()]
    asides = [str(e.text or "") for e in root.iter(etree.Comment, etree.ProcessingInstruction)]
    views = (" ".join(pieces), "".join(pieces), " ".join(attributes), " ".join(asides))
    text = _BREAK.join(collapse(_INVISIBLE.sub("", view)) for view in views)
    entities = [f"{_BREAK}{_ENTITY}{e.text}" for e in root.iter(etree.Entity)]
    return text + "".join(entities)


def contradictions_in(text: str, act: str, name: str) -> list[tuple[str, str]]:
    """(claim, digest of the surrounding text) for every finding, deduplicated. Citations are
    read in every view but the joined one, which runs adjacent texts together and so only
    serves words split by an inline element; there a word that starts with the whole approved
    name is that name run into the next text, which the spaced view reads apart."""
    found: set[tuple[str, str]] = set()
    for index, view in enumerate(text.split(_BREAK)):
        claims = [*_variant_claims(view, name, index != 1), *_entities(view)]
        if index == 1:  # a word that runs on from the whole name is the next text, joined
            claims = [(claim, at) for claim, at in claims if not claim.startswith(name)]
        else:
            claims += _date_claims(view, act, name)
        found |= {(claim, _digest(view, at)) for claim, at in claims}
    return sorted(found)


def _digest(text: str, at: int) -> str:
    return hashlib.sha256(text[max(at - 120, 0) : at + 240].encode()).hexdigest()


def _entities(text: str) -> list[tuple[str, int]]:
    return [(m.group(0).strip(), m.start()) for m in re.finditer(rf"{_ENTITY}\S+", text)]


def _date_forms(act: str) -> list[re.Pattern[str]]:
    """The act's date spelled, numeric and ISO; the ISO form may carry the number."""
    match = _ACT.fullmatch(act)
    if match is None:
        return []
    year, month, day, _ = match.groups()
    spelled = next(word for word, value in MONTHS.items() if value == int(month))
    d, m = int(day), int(month)
    return [
        re.compile(rf"\b{d}\.\s*{spelled}\s+{year}\b", re.I),
        re.compile(rf"\b0?{d}\s*[./-]\s*0?{m}\s*[./-]\s*{year}\b"),
        re.compile(rf"\b{year}-0?{m}-0?{d}(?:-(?P<number>\d+))?\b"),
    ]


def _citations(text: str, act: str) -> Iterator[tuple[int, int, int | None, bool]]:
    """(start, end, number, identifier) of every citation of the act's date; end is after any
    number; identifier marks the ISO form (LOV-1981-05-22-25, lov/1981-05-22-25)."""
    for form in _date_forms(act):
        identifier = "number" in form.groupindex
        for match in form.finditer(text):
            if match.groupdict().get("number"):
                yield match.start(), match.end(), int(match.group("number")), identifier
                continue
            numbered = _NR.match(text, match.end())
            number = int(numbered.group("number")) if numbered else None
            end = numbered.end() if numbered else match.end()
            yield match.start(), end, number, identifier


def _date_claims(text: str, act: str, name: str) -> list[tuple[str, int]]:
    match = _ACT.fullmatch(act)
    if match is None:
        return []
    own = int(match.group(4))
    found = []
    for start, cited_end, number, identifier in _citations(text, act):
        end = cited_end if number in (None, own) else _own_number_after(text, cited_end, own)
        if end is None:
            continue  # another act of that day, by number, and not this one after it
        clause = _adjacent(text, end) if identifier else _clause(text, end)
        claim = _classify(clause, number is not None, name)
        if claim is not None:
            found.append((claim or UNCLASSIFIED + _label(text, start, end), start))
    return found


def _own_number_after(text: str, at: int, own: int) -> int | None:
    """Where the act's own number is named later in the same clause, the position after it."""
    clause = _clause(text, at)
    found = re.search(rf"\bnr\.?\s*{own}\b", clause, re.I)
    return at + found.end() if found else None


def _label(text: str, start: int, end: int) -> str:
    return text[max(start - 20, 0) : end].strip()


def _adjacent(text: str, at: int) -> str:
    """An identifier (a metadata list, a link) speaks only through a name written right after
    it; the rest of its line is other metadata, not a clause about the act."""
    found = _ADJACENT.match(text, at)
    return found.group(0) if found else ""


def _classify(clause: str, numbered: bool, name: str) -> str | None:
    """None when harmless; a claimed name; or "" for a citation that cannot be classified."""
    tokens = _names(clause)
    others = [token for token in tokens if token != name]
    if others:
        return others[0]
    if tokens or numbered:
        return None
    return ""


def _clause(text: str, at: int) -> str:
    """From the citation to its clause end: an instruction's colon ("… skal § 67 lyde:",
    "… gjøres følgende endringer:"), a sentence end, the next dated citation;
    a following sentence that opens with "Lova"/"Loven" still speaks of the act."""
    rest = text[at : at + 600]
    cut = _CUT.search(rest)
    end = cut.start() if cut else len(rest)
    cited = ACT_CITATION.search(rest)
    if cited is not None and cited.start() < end:
        return rest[: cited.start()]
    anaphor = _ANAPHOR.match(rest, end) if cut else None
    return rest[:end] + (" " + anaphor.group(1) if anaphor else "")


def _names(clause: str) -> list[str]:
    return [
        collapse(next(group for group in m.groups() if group is not None)).lower()
        for m in _NAME_LIKE.finditer(clause)
    ]


def _variant_claims(text: str, name: str, bounded: bool = True) -> list[tuple[str, int]]:
    """Every word of the approved name's stem, hyphens allowed inside it, that is not the name
    written whole: a nynorsk, genitive or abbreviated form, or a split one. In the joined view
    (``bounded`` False) the stem may run on from the text before it."""
    stem = name.removesuffix("loven") + "l" if name.endswith("loven") else name
    start = r"\b" if bounded else ""
    pattern = re.compile(start + _HYPHEN.join(re.escape(c) for c in stem) + r"\w*", re.I)
    return [
        (w.group(0).lower(), w.start())
        for w in pattern.finditer(text)
        if w.group(0).lower() != name
    ]
