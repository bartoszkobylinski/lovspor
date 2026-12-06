"""#1134 R2: one owner-approved identity of an act as of one decision, from a pinned intro.

Owner ruling R2 (revised 2026-12-06, recorded on #1134): an explicit evidence allowlist, no
automatic grant. Each ``APPROVED`` entry names the act, the pinned amending-law member with its
sha256 and publication day, the one target decision and the short title. The entry grants that
title for that decision only when every check holds, else it refuses with the reason (fail
closed):

- the member is in the pinned archives with exactly that sha256 and publication day, and its own
  intro still names the act by date, number and that parenthesised short title (``intro_name``);
- the decision is the target decision, and the evidence was published before its day;
- from the evidence's publication through the decision's day no pinned law cites the act by
  date and number with another parenthesised name, wherever it stands (an intro, an
  "Endringer i følgende lover" list, a heading, an inserted provision, a note; an undated one
  may stand there), or cites the act's date in a way that cannot be classified, or uses
  another word of the approved name's stem (``contradictions_in``, #1169: every text the
  member carries is read, fail closed); no pinned law retitles it under rule A
  (``retitle.retitled_acts``, unattributed retitlings included) and no pinned law member that
  could fall in that window is unreadable. Such a finding can only refuse; only the approved
  member's own intro grants.

No -lova/-loven normalisation and no alias: the 2004 nynorsk "(straffeprosesslova)" stays in the
audit, outside the window. Identity only: no effective date, no historical text, no pre-2001
baseline. The static map (``titles``) is unchanged and decision-independent. Every input is the
pinned archives and the reading depends on the act and the decision alone (strict D6).
"""

import hashlib
import re
from collections.abc import Iterable
from datetime import date, datetime

from lxml import etree

from lovspor.legaltime.document import Document, Frozen, Node
from lovspor.legaltime.instructions import interpret
from lovspor.legaltime.text import ACT_CITATION, MONTHS, act_refid, collapse
from lovspor.parsing.xml_normalizer import safe_parser

_MONTH = "|".join(sorted(MONTHS, key=len, reverse=True))
_INTRO = re.compile(
    rf"(?:\d{{1,3}}\.\s*)?I\s+lov\s+\d{{1,2}}\.\s*(?:{_MONTH})\s+\d{{4}}\s+nr\.\s*\d+\s+"
    r"(?:om|for)\s+(?P<long>[^():]+?)\s+\((?P<name>[A-Za-zÆØÅæøå-]+)\)\s+"
    r"(?:gjøres|gjerast|skal|blir|vert)\b(?P<tail>[^():]*):"
)
_NR = re.compile(r"\s*nr\.\s*(?P<number>\d+)", re.I)
_NAMED = re.compile(r"\s*(?:(?:om|for)\s+(?P<span>[^():§]*?))?\((?P<name>[^()]+)\)", re.I)
_SENTENCE_END = re.compile(r"[.;!?]\s+[A-ZÆØÅ«]")
_ACT = re.compile(r"lov/(\d{4})-(\d{2})-(\d{2})-(\d+)")
_TEXT_PARSER = safe_parser(remove_blank_text=False)
_OTHER_LAW = re.compile(r"\blov(?:en|a|ene|ane)?\b", re.I)  # a second act in the same intro
_INTRO_KINDS = frozenset({"paragraph", "ledd"})
_DECISION = re.compile(r"forskrift/(\d{4})-(\d{2})-(\d{2})-\d+")
_MEMBER_DAY = re.compile(r"-(\d{4})(\d{2})(\d{2})-\d+\.xml$")
NOT_PINNED = "the approved member is not in the pinned archives"
WRONG_SHA = "the approved member's sha256 differs: "
UNDATED = "the approved member carries no publication date"
WRONG_DAY = "the approved member's publication day differs: "
NOT_NAMED = "the approved member's intro does not give the act the approved short title"
NOT_TARGET = "not the approved target decision"
NO_DECISION_DATE = "the decision states no date"
NOT_BEFORE = "the evidence is not published before the decision's day"
CONTRADICTED = (
    "a pinned law from the evidence to the decision cites the act by another name, or in a way "
    "that cannot be classified: "
)
UNCLASSIFIED = "unclassified citation of "
BLOCKED = "a pinned law from the evidence to the decision may change the act's title: "
RETITLES = "retitles the act"
UNREADABLE = "unreadable"


class ApprovedIdentity(Frozen):
    """One owner-approved identity: this act, this member and digest, this decision, this name."""

    act: str
    member: str
    member_sha256: str
    published: date
    decision: str
    name: str


APPROVED: tuple[ApprovedIdentity, ...] = (
    ApprovedIdentity(  # owner ruling R2, #1134, 2026-12-06: lti/2020/nl-20200424-033 part I
        act="lov/1981-05-22-25",
        member="lti/2020/nl-20200424-033.xml",
        member_sha256="d01dc248b83d44dd77b2e7bd5b5624114c52a49be84c1bb3835c0e50af4688b3",
        published=date(2020, 4, 24),
        decision="forskrift/2020-12-04-2592",
        name="straffeprosessloven",
    ),
)


class IdentityClause(Frozen):
    """One pinned intro naming the act: its short title, where and when it was published.
    The sentence itself is carried as a digest only. ``published`` None is undated."""

    member: str
    member_sha256: str
    archive: str
    archive_sha256: str
    published: datetime | None
    name: str
    clause_sha256: str


class Blocker(Frozen):
    """A pinned law that retitles the act, or an unreadable law member; ``day`` None is undated.
    A retitling is dated by publication; an unreadable member by its path's day, which is never
    after its publication."""

    member: str
    day: date | None
    reason: str


class Citation(Frozen):
    """A pinned law's text citing the act by date and number with a parenthesised name other
    than the approved one, anywhere: a list, a heading, any intro. It can refuse, never grant."""

    member: str
    member_sha256: str
    published: datetime | None
    name: str
    text_sha256: str


class DatedTitle(Frozen):
    """One approved identity with its verification, and the act's every intro and blocker."""

    act: str
    approval: ApprovedIdentity
    evidence: IdentityClause | None = None
    check: str | None = None  # why the approved evidence does not verify
    clauses: tuple[IdentityClause, ...] = ()
    blockers: tuple[Blocker, ...] = ()
    contradictions: tuple[Citation, ...] = ()


class DatedReading(Frozen):
    """The act's short title as of one decision, or why there is none."""

    act: str
    decision: str
    name: str | None = None
    evidence: IdentityClause | None = None
    refusal: str | None = None


def intro_name(text: str, act: str) -> str | None:
    """The short title an intro naming ``act`` alone gives it; None for any other shape."""
    match = _INTRO.match(collapse(text))
    if match is None or _names_another_act(match):
        return None
    return match.group("name").lower() if act_refid(match.group(0)) == act else None


def _names_another_act(match: re.Match[str]) -> bool:
    long, tail = match.group("long"), match.group("tail")
    return ACT_CITATION.search(long) is not None or _OTHER_LAW.search(f"{long} {tail}") is not None


def intro_names(document: Document, act: str) -> list[tuple[str, str]]:
    """(short title, clause digest) of every qualifying intro of ``act`` in an amending law."""
    if act not in document.header.changes_to_documents:
        return []
    named = [
        (part.label, name, hashlib.sha256(collapse(node.text).encode()).hexdigest())
        for part in document.parts
        for node in part.nodes
        if (name := _node_name(node, act)) is not None
    ]
    if not named:
        return []  # the reader runs only on a law that has a candidate intro
    parts = {op.part for op in interpret(document).operations if op.act == act}
    return [(name, digest) for label, name, digest in named if label in parts]


def _node_name(node: Node, act: str) -> str | None:
    return intro_name(node.text, act) if node.kind in _INTRO_KINDS else None


def member_text(body: bytes) -> str:
    """Every text a member's bytes carry: header, headings at any depth, inserted provisions,
    footnotes and editorial notes. Read only for this scan; the engine's parse is unchanged."""
    root = etree.fromstring(body, parser=_TEXT_PARSER)
    return collapse(" ".join(str(piece) for piece in root.itertext()))


def contradictions_in(text: str, act: str, name: str) -> list[tuple[str, str]]:
    """(claim, digest of the surrounding text) for every place the text may name the act
    otherwise (#1169, fail closed): a citation of the act's date that is not this act by number,
    nor gives the approved name, nor names it by number alone; and every word sharing the
    approved name's stem that is not the approved name. Case is folded, nothing else is."""
    found = [*_date_claims(text, act, name), *_variant_claims(text, name)]
    return [(claim, _digest(text, at)) for claim, at in found]


def _digest(text: str, at: int) -> str:
    return hashlib.sha256(text[max(at - 120, 0) : at + 240].encode()).hexdigest()


def _date_claims(text: str, act: str, name: str) -> list[tuple[str, int]]:
    match = _ACT.fullmatch(act)
    if match is None:
        return []
    year, month, day, number = match.groups()
    spelled = next(word for word, value in MONTHS.items() if value == int(month))
    cited = re.compile(rf"\b{int(day)}\.\s*{spelled}\s+{year}\b", re.I)
    found = []
    for date_match in cited.finditer(text):
        claim = _classify(text, date_match.end(), int(number), name)
        if claim is not None:
            found.append((claim, date_match.start()))
    return found


def _classify(text: str, at: int, number: int, name: str) -> str | None:
    """None when the citation is classified harmless: another act of that day by number, this
    act by number without a name, or the approved name. Else what it claims."""
    numbered = _NR.match(text, at)
    if numbered is not None and int(numbered.group("number")) != number:
        return None
    named = _NAMED.match(text, numbered.end() if numbered else at)
    span = named.group("span") or "" if named else ""
    if named is not None and not ACT_CITATION.search(span) and not _SENTENCE_END.search(span):
        claimed = collapse(named.group("name")).lower()
        return None if claimed == name else claimed
    return None if numbered is not None else UNCLASSIFIED + text[at - 20 : at].strip()


def _variant_claims(text: str, name: str) -> list[tuple[str, int]]:
    stem = name.removesuffix("loven") + "l" if name.endswith("loven") else name
    words = re.finditer(rf"\b{re.escape(stem)}\w*", text, re.I)
    return [(w.group(0).lower(), w.start()) for w in words if w.group(0).lower() != name]


def target_day(approval: ApprovedIdentity) -> date | None:
    """The target decision's refid date: the latest day its window can reach."""
    match = _DECISION.fullmatch(approval.decision)
    return _day(*match.groups()) if match else None


def member_day(member: str) -> date | None:
    """The day a Lovtidend member path carries (``nl-20200424-033.xml``); None when none."""
    match = _MEMBER_DAY.search(member)
    return _day(*match.groups()) if match else None


def _day(year: str, month: str, day: str) -> date | None:
    try:
        return date(int(year), int(month), int(day))
    except ValueError:
        return None


def verified(
    approval: ApprovedIdentity, pinned: tuple[str, str | None] | None, clauses: list[IdentityClause]
) -> tuple[IdentityClause | None, str | None]:
    """The approved member's own intro, checked against the pins; else why it does not verify.

    ``pinned`` is the member's (sha256, publication time) from the archive index, None when no
    pinned archive holds it.
    """
    if pinned is None:
        return None, NOT_PINNED
    sha, stamp = pinned
    if sha != approval.member_sha256:
        return None, WRONG_SHA + sha
    if stamp is None:
        return None, UNDATED
    if datetime.fromisoformat(stamp).date() != approval.published:
        return None, WRONG_DAY + stamp
    own = [c for c in clauses if c.member == approval.member]
    if not own or {c.name for c in own} != {approval.name}:
        return None, NOT_NAMED
    return own[0], None


def decision_day(decision: Document) -> date | None:
    """The decision's date: the earlier of its refid's date and its publication day."""
    match = _DECISION.fullmatch(decision.header.refid)
    days = [_day(*match.groups()) if match else None]
    published = decision.header.published_at
    days.append(published.date() if published else None)
    known = [d for d in days if d is not None]
    return min(known) if known else None


def _precondition(record: DatedTitle, decision: Document) -> str | date:
    """The refusal that needs no window, or the decision's day."""
    if record.check is not None:
        return record.check
    if decision.header.refid != record.approval.decision:
        return NOT_TARGET
    day = decision_day(decision)
    if day is None:
        return NO_DECISION_DATE
    return day if record.approval.published < day else NOT_BEFORE


def reading(record: DatedTitle, decision: Document) -> DatedReading:
    """The approved short title as of the decision, or the refusal (fail closed)."""
    found = DatedReading(act=record.act, decision=decision.member, evidence=record.evidence)
    day = _precondition(record, decision)
    if isinstance(day, str):
        return found.model_copy(update={"refusal": day})
    since = record.approval.published
    contradicted = _in_interval(record.contradictions, since, day)
    if contradicted:
        return found.model_copy(update={"refusal": CONTRADICTED + ", ".join(contradicted)})
    blocking = _blocking(record.blockers, since, day)
    if blocking:
        return found.model_copy(update={"refusal": BLOCKED + ", ".join(blocking)})
    return found.model_copy(update={"name": record.approval.name})


def _in_interval(citations: Iterable[Citation], since: date, day: date) -> list[str]:
    """Every citation by another name from the evidence's day through the decision's, or undated."""
    return sorted(
        {c.member for c in citations if c.published is None or since <= c.published.date() <= day}
    )


def _blocking(blockers: Iterable[Blocker], since: date, day: date) -> list[str]:
    """Every blocker that may fall from the evidence's day through the decision's, both included.

    An unreadable member's path day is a lower bound of its publication, so it blocks from any
    day up to the decision's.
    """
    return sorted({b.member for b in blockers if _in_window(b, since, day)})


def _in_window(blocker: Blocker, since: date, day: date) -> bool:
    if blocker.day is None:
        return True
    low = since if blocker.reason == RETITLES else date.min
    return low <= blocker.day <= day


def titles_at(
    static: dict[str, str], dated: Iterable[DatedTitle], decision: Document
) -> dict[str, str]:
    """The static titles plus each approved identity that holds for the decision."""
    titles = dict(static)
    for record in dated:
        name = reading(record, decision).name
        if record.act not in titles and name is not None:
            titles[record.act] = name
    return titles
